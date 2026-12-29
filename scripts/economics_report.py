"""Generate results/economics.{md,csv} + manifest from the committed results (#68).

Run from the repository root:

    make economics
    # or: PYTHONPATH=src .venv/bin/python scripts/economics_report.py

The model is in ``dtg.experiments.economics``; this file only loads the committed CSV/manifest
pairs, verifies their hashes, wires the segment anchors to the CLI and writes the three outputs.
No network, no simulation and no hand-entered number. SYNTHETIC: the committed loads, outages and
forecast errors are scenario inputs, not field measurements.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
import subprocess
import time
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from dtg.config import load_assumptions, repo_root, value
from dtg.experiments import economics as E

OUTPUTS = ("economics.md", "economics.csv", "economics_manifest.json")
CSV_NAME = "economics.csv"
MD_NAME = "economics.md"
MANIFEST_NAME = "economics_manifest.json"
SOURCE_MANIFESTS = {
    "participation_sweep.csv": "participation_sweep_manifest.json",
    "headline.csv": "manifest.json",
    "heat_resilience.csv": "heat_resilience_manifest.json",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo_root(), text=True).strip()


def _version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


def _relative(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(repo_root().resolve()))
    except ValueError:
        return str(path)


def _source_meta(results_dir: Path, csv_name: str, used_for: str) -> dict[str, Any]:
    csv_path = results_dir / csv_name
    manifest_name = SOURCE_MANIFESTS[csv_name]
    manifest_path = results_dir / manifest_name
    if not csv_path.is_file():
        raise SystemExit(f"missing committed source {csv_path}")
    if not manifest_path.is_file():
        raise SystemExit(f"missing manifest {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = manifest.get("outputs", {}).get(csv_name)
    actual = _sha256(csv_path)
    if expected is not None and expected != actual:
        raise SystemExit(
            f"{csv_path}: sha256 {actual} does not match {manifest_path.name} {expected}; "
            "regenerate the source table before running the economics report"
        )
    return {
        "sha256": actual,
        "manifest": _relative(manifest_path),
        "manifest_sha256": _sha256(manifest_path),
        "manifest_git_sha": manifest.get("git_sha", manifest.get("render_git_sha", "")),
        "manifest_results_version": manifest.get("results_version"),
        "outputs_match": expected == actual if expected is not None else None,
        "hash_checked": expected is not None,
        "used_for": used_for,
    }


def _add_n_steps(frame: pd.DataFrame, manifest: dict[str, Any], keys: tuple[str, ...]) -> None:
    steps = {tuple(cell[key] for key in keys): int(cell["n_steps"]) for cell in manifest["cells"]}
    values: list[int] = []
    for _, row in frame.iterrows():
        key = tuple(row[key] for key in keys)
        if key not in steps:
            raise SystemExit(f"manifest has no n_steps for {key!r}")
        values.append(steps[key])
    frame["n_steps"] = values


def _read_frame(results_dir: Path, name: str) -> pd.DataFrame:
    path = results_dir / name
    if not path.is_file():
        raise SystemExit(f"missing committed source {path}")
    return pd.read_csv(path).reset_index(drop=True).copy()


def _select(pairs: list[E.PairedRun], source: str, group: str, scenario: str) -> E.PairedRun:
    matches = [
        pair for pair in pairs if pair.source == source and pair.group == group and pair.scenario == scenario
    ]
    if len(matches) != 1:
        raise SystemExit(f"expected one pair for {source} {group} {scenario}, found {len(matches)}")
    return matches[0]


def _find_rows(frame: pd.DataFrame, group: str, scenario: str) -> pd.DataFrame:
    mask = frame["scenario"] == scenario
    if group:
        mask &= frame["group"] == group
    return frame[mask]


def _csv_lines(rows: pd.DataFrame) -> str:
    return ", ".join(str(int(index) + 2) for index in rows.index)


def _g(value: float, digits: int = 3) -> str:
    if abs(value) < 1e-9:
        value = 0.0
    return f"{value:,.{digits}g}"


def _describe_pair(rows: pd.DataFrame) -> str:
    by_controller = {str(row["controller"]): row for _, row in rows.iterrows()}
    baseline = by_controller["no_control"]
    run = by_controller["dt_guardian"]
    return (
        f"peak {_g(baseline['peak_pu'])} / {_g(run['peak_pu'])} pu; "
        f"verified flex {_g(baseline['verified_flex_kwh'], 4)} / {_g(run['verified_flex_kwh'], 4)} kWh; "
        f"ToD INR {baseline['tod_energy_cost_inr']:,.0f} / {run['tod_energy_cost_inr']:,.0f}; "
        f"essential EENS {_g(baseline['essential_eens_kwh'], 4)} / "
        f"{_g(run['essential_eens_kwh'], 4)} kWh; "
        f"total unserved {_g(baseline['total_unserved_kwh'], 4)} / "
        f"{_g(run['total_unserved_kwh'], 4)} kWh"
    )


def _scenario_pmax(scenario: str, cfg: dict[str, Any]) -> float:
    path = repo_root() / "scenarios" / f"{scenario}.yaml"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    overrides = spec.get("overrides", {})
    if "bess.p_max_kw" in overrides:
        return float(overrides["bess.p_max_kw"])
    return float(value(cfg, "bess.p_max_kw"))


def _finance(
    *,
    args: argparse.Namespace,
    cfg: dict[str, Any],
    premium: float,
    bess_kwh: float,
    bess_pmax_kw: float,
    light: dict[str, Any],
    dtr: dict[str, Any],
) -> list[dict[str, str]]:
    return [
        {
            "item": "Core asset life",
            "value": f"{args.core_life_years:g} years",
            "source": "scenario parameter; no finance leaf in config/assumptions.yaml",
        },
        {
            "item": "BESS asset life",
            "value": f"{args.bess_life_years:g} years",
            "source": "scenario parameter; no finance leaf in config/assumptions.yaml",
        },
        {
            "item": "Annualisation method",
            "value": "straight-line, no discount rate",
            "source": "scenario convention, not a sourced cost",
        },
        {
            "item": "Committed BESS size",
            "value": f"{bess_kwh:g} kWh / {bess_pmax_kw:g} kW",
            "source": ("scenarios/outage_6h_30kwh_busbar.yaml: bess_kwh and overrides.bess.p_max_kw"),
        },
        {
            "item": "Core endpoints (below watchlist / DT-REF)",
            "value": (
                f"{light['n_opt_in_relays']} opt-in + {light['n_pump_starters']} pump starters + "
                f"{light['n_evse']} EVSE / "
                f"{dtr['n_opt_in_relays']} opt-in + {dtr['n_pump_starters']} pump starters + "
                f"{dtr['n_evse']} EVSE"
            ),
            "source": (
                "sweep loading rows for opt-in circuits; neighbourhood.dt_light_pumps_count, "
                "pumps.count and ev_yard.vehicles for the endpoint counts"
            ),
        },
        {
            "item": "Verified-flex valuation",
            "value": f"{premium:.0%} of the grid base price",
            "source": (
                "largest positive band in tariff.grid_tod_summer_bands; energy-only memo, "
                "not additive with the ToD delta"
            ),
        },
        {
            "item": "Essential / non-essential VoLL",
            "value": (
                f"INR {value(cfg, 'dispatch.weights.unmet'):g} / "
                f"INR {value(cfg, 'dispatch.weights.discomfort'):g} per kWh"
            ),
            "source": (
                "dispatch.weights.unmet (CEA illustrative VoLL) and dispatch.weights.discomfort "
                "(UPERC SoP shortfall compensation); the two-tier reading is a team decision"
            ),
        },
        {
            "item": "Failure value",
            "value": (
                "not supplied (n/a)" if args.failure_value is None else f"INR {args.failure_value:,.0f}/yr"
            ),
            "source": "user-supplied only; tier none; no default claim",
        },
        {
            "item": "Deferral value",
            "value": (
                "0 above the augmentation threshold; below it: "
                + (
                    "not supplied (n/a)"
                    if args.deferral_value is None
                    else f"INR {args.deferral_value:,.0f}/yr"
                )
            ),
            "source": "user-supplied only below 0.90 pu; tier none; no default claim",
        },
    ]


def _counts(cfg: dict[str, Any], light_relays: int, dtref_relays: int) -> dict[str, dict[str, Any]]:
    light = {
        "n_opt_in_relays": light_relays,
        "n_pump_starters": int(value(cfg, "neighbourhood.dt_light_pumps_count")),
        "n_evse": 0,
        "include_modem": False,
    }
    dtr = {
        "n_opt_in_relays": dtref_relays,
        "n_pump_starters": int(value(cfg, "pumps.count")),
        "n_evse": int(value(cfg, "ev_yard.vehicles")),
        "include_modem": False,
    }
    return {
        "below_watchlist": light,
        "approaching": dtr,
        "bridge": dtr,
        "post_reinforcement": dtr,
    }


def _source_rows(
    sweep: pd.DataFrame,
    headline: pd.DataFrame,
    below: E.PairedRun,
    bridge: E.PairedRun,
    resilience: E.PairedRun,
) -> list[dict[str, str]]:
    below_rows = _find_rows(sweep, "loading", "lightly_loaded")
    bridge_rows = _find_rows(sweep, "loading", "overloaded_1p5")
    outage_rows = _find_rows(headline, "", "outage_6h_30kwh_busbar")
    outage_rows = outage_rows[outage_rows["controller"].isin(("no_control", "dt_guardian"))]
    return [
        {
            "segment": E.SEGMENT_BY_KEY[below.segment].label,
            "benefit": "Core: verified flexibility + ToD delta",
            "file": "results/participation_sweep.csv",
            "csv_lines": _csv_lines(below_rows),
            "scenario": below.scenario,
            "controllers": "no_control, dt_guardian",
            "values": _describe_pair(below_rows),
        },
        {
            "segment": E.SEGMENT_BY_KEY[bridge.segment].label,
            "benefit": "Core: verified flexibility + ToD delta",
            "file": "results/participation_sweep.csv",
            "csv_lines": _csv_lines(bridge_rows),
            "scenario": bridge.scenario,
            "controllers": "no_control, dt_guardian",
            "values": _describe_pair(bridge_rows),
        },
        {
            "segment": E.SEGMENT_BY_KEY[resilience.segment].label,
            "benefit": "Resilience: essential/non-essential EENS difference",
            "file": "results/headline.csv",
            "csv_lines": _csv_lines(outage_rows),
            "scenario": resilience.scenario,
            "controllers": "no_control, dt_guardian",
            "values": _describe_pair(outage_rows),
        },
        {
            "segment": "Approaching",
            "benefit": "none",
            "file": "—",
            "csv_lines": "—",
            "scenario": "—",
            "controllers": "—",
            "values": "no committed scenario in 0.80-0.90 pu; benefits are n/a",
        },
        {
            "segment": "Post-reinforcement",
            "benefit": "none",
            "file": "—",
            "csv_lines": "—",
            "scenario": "—",
            "controllers": "—",
            "values": "no committed reinforced scenario; benefits are n/a",
        },
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--results-dir", default=str(repo_root() / "results"))
    parser.add_argument("--out", help="output directory (default: the results directory)")
    parser.add_argument("--core-life-years", type=float, default=10.0)
    parser.add_argument("--bess-life-years", type=float, default=10.0)
    parser.add_argument(
        "--failure-value",
        type=float,
        default=None,
        help="user-supplied avoided-failure value, INR per DT-year; tier none, no default claim",
    )
    parser.add_argument(
        "--deferral-value",
        type=float,
        default=None,
        help="user-supplied deferral value below 0.90 pu, INR per DT-year; tier none",
    )
    args = parser.parse_args(argv)
    if args.core_life_years <= 0 or args.bess_life_years <= 0:
        raise SystemExit("asset lives must be positive")
    started = time.perf_counter()
    results_dir = Path(args.results_dir)
    out_dir = Path(args.out) if args.out else results_dir

    cfg = load_assumptions()
    assumptions = E.assumptions_from_config(cfg)
    premium = E.tod_peak_premium_fraction(cfg)

    sweep = _read_frame(results_dir, "participation_sweep.csv")
    headline = _read_frame(results_dir, "headline.csv")
    sweep_manifest = json.loads(
        (results_dir / "participation_sweep_manifest.json").read_text(encoding="utf-8")
    )
    headline_manifest = json.loads((results_dir / "manifest.json").read_text(encoding="utf-8"))
    _add_n_steps(sweep, sweep_manifest, ("group", "scenario", "controller"))
    _add_n_steps(headline, headline_manifest, ("scenario", "controller"))
    headline["group"] = "headline"
    headline["label"] = headline["scenario"]
    if "opt_in_circuits_n" not in headline:
        headline["opt_in_circuits_n"] = 0

    sweep_pairs = E.pairs_from_frame(
        sweep,
        source="results/participation_sweep.csv",
        key_columns=("group", "scenario"),
    )
    headline_pairs = E.pairs_from_frame(
        headline,
        source="results/headline.csv",
        key_columns=("scenario",),
    )
    below = _select(sweep_pairs, "results/participation_sweep.csv", "loading", "lightly_loaded")
    bridge = _select(sweep_pairs, "results/participation_sweep.csv", "loading", "overloaded_1p5")
    hot = _select(sweep_pairs, "results/participation_sweep.csv", "loading", "hot_evening")
    resilience = _select(headline_pairs, "results/headline.csv", "headline", "outage_6h_30kwh_busbar")

    counts = _counts(cfg, below.opt_in_circuits_n, hot.opt_in_circuits_n)
    if counts["below_watchlist"]["n_opt_in_relays"] <= 0:
        raise SystemExit("below-watchlist opt-in circuit count is not positive")
    if counts["bridge"]["n_opt_in_relays"] <= 0:
        raise SystemExit("DT-REF opt-in circuit count is not positive")

    bess_kwh = resilience.bess_kwh
    bess_pmax_kw = _scenario_pmax(resilience.scenario, cfg)
    params = {
        key: E.CoreCostParams(**count, life_years=args.core_life_years) for key, count in counts.items()
    }
    resilience_params = E.ResilienceCostParams(
        bess_kwh=bess_kwh,
        pcs_kw=bess_pmax_kw,
        life_years=args.bess_life_years,
    )
    segment_results = []
    for segment in E.SEGMENTS:
        core_pair = {"below_watchlist": below, "bridge": bridge}.get(segment.key)
        segment_results.append(
            E.segment_result(
                segment,
                core_pair=core_pair,
                resilience_pair=resilience,
                assumptions=assumptions,
                core_params=params[segment.key],
                resilience_params=resilience_params,
                premium_fraction=premium,
                failure_value_inr_year=args.failure_value,
                deferral_value_inr_year=args.deferral_value,
            )
        )

    source_rows = _source_rows(sweep, headline, below, bridge, resilience)
    source_results = {
        "results/participation_sweep.csv": _source_meta(
            results_dir,
            "participation_sweep.csv",
            "Core anchors: loading group, lightly_loaded and overloaded_1p5",
        ),
        "results/headline.csv": _source_meta(
            results_dir,
            "headline.csv",
            "Resilience anchor: outage_6h_30kwh_busbar",
        ),
        "results/heat_resilience.csv": _source_meta(
            results_dir,
            "heat_resilience.csv",
            "Reviewed, not used: both arms have 0 critical unserved kWh",
        ),
    }
    finance = _finance(
        args=args,
        cfg=cfg,
        premium=premium,
        bess_kwh=bess_kwh,
        bess_pmax_kw=bess_pmax_kw,
        light=counts["below_watchlist"],
        dtr=counts["bridge"],
    )
    context = {
        "finance": finance,
        "counts": counts,
        "source_results": source_results,
        "source_rows": source_rows,
        "team_decisions": list(E.TEAM_DECISIONS),
        "premium": {
            "fraction": premium,
            "leaf": "tariff.grid_tod_summer_bands",
            "value": cfg["tariff"]["grid_tod_summer_bands"]["value"],
            "tier": cfg["tariff"]["grid_tod_summer_bands"].get("tier", "A"),
            "source": cfg["tariff"]["grid_tod_summer_bands"].get("source", ""),
        },
    }
    results_version = E.release_version_from_sources((sweep_manifest, headline_manifest))
    markdown, csv_text, manifest = E.build(
        segment_results,
        assumptions=assumptions,
        context=context,
        results_version=results_version,
    )
    manifest = {
        **manifest,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_sha": _git("rev-parse", "HEAD"),
        "git_dirty": bool(_git("status", "--porcelain", "--", ".", ":!results").strip()),
        "python": platform.python_version(),
        "packages": {
            "numpy": _version("numpy"),
            "pandas": _version("pandas"),
            "PyYAML": _version("PyYAML"),
            "dtg": _version("dtg"),
        },
        "command": "make economics",
        "runtime_s": round(time.perf_counter() - started, 3),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / MD_NAME).write_text(markdown, encoding="utf-8")
    (out_dir / CSV_NAME).write_text(csv_text, encoding="utf-8")
    manifest["outputs"] = {
        MD_NAME: _text_sha256(markdown),
        CSV_NAME: _text_sha256(csv_text),
    }
    (out_dir / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"wrote {out_dir}/{MD_NAME}, {out_dir}/{CSV_NAME}, {out_dir}/{MANIFEST_NAME} "
        f"({manifest['runtime_s']} s)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
