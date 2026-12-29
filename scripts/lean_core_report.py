"""Generate results/lean_core.{md,csv} + manifest: Lean Peri-Urban Core tier cost and benefit (#181).

Run from the repository root:

    make lean-core
    # or: PYTHONPATH=src .venv/bin/python scripts/lean_core_report.py

The model is in ``dtg.experiments.lean_core``; this file loads the register, the DT-REF opt-in circuit
count and, when committed, the paired runs in results/lean_core_runs.csv, then writes the outputs. No
network, no simulation.

The DT-REF opt-in count comes from results/lean_core_runs.csv (``full_core`` / ``dt_guardian`` row) when
that file exists, else from results/participation_sweep.csv (``loading`` / ``hot_evening`` /
``dt_guardian``). The benefit columns stay n/a until results/lean_core_runs.csv is committed by
``scripts/lean_core_runs.py`` on Kaggle.

SYNTHETIC: costs are public list or tender prices and project assumptions, not quotations; benefits, when
present, are simulated paired runs, not field data.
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

import pandas as pd

from dtg.config import load_assumptions, repo_root
from dtg.experiments import economics as E
from dtg.experiments import lean_core as L

RUNS_NAME = "lean_core_runs.csv"
SWEEP_NAME = "participation_sweep.csv"
CSV_NAME = "lean_core.csv"
MD_NAME = "lean_core.md"
MANIFEST_NAME = "lean_core_manifest.json"
LEAF_KEYS = (
    "economics.capex.edge_gateway_inr",
    "economics.capex.smart_relay_inr",
    "economics.capex.evse_controller_inr",
    "economics.capex.comms_modem_inr",
    "economics.opex.sim_inr_month",
    "economics.opex.operator_inr_month",
    "economics.opex.operator_fte_per_dt",
    "economics.opex.maintenance_inr_month_per_dt",
    "tariff.grid_base_inr_kwh",
    "pumps.count",
    "ev_yard.vehicles",
    *L.HOUSEHOLD_COUNT_KEYS,
    *L.OPT_IN_SHARE_KEYS,
)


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


def _full_relays(results_dir: Path) -> tuple[int, str, dict[str, str]]:
    """The DT-REF opt-in count, its source label, and the hashes of the results file it was read from."""
    runs_path = results_dir / RUNS_NAME
    if runs_path.is_file():
        runs = pd.read_csv(runs_path)
        match = runs[(runs["tier"] == "full_core") & (runs["controller"] == "dt_guardian")]
        if len(match) != 1:
            raise SystemExit(f"{runs_path} needs one full_core/dt_guardian row, found {len(match)}")
        label = f"results/{RUNS_NAME}, full_core / dt_guardian"
        return int(match["opt_in_circuits_n"].iloc[0]), label, {f"results/{RUNS_NAME}": _sha256(runs_path)}
    sweep_path = results_dir / SWEEP_NAME
    if not sweep_path.is_file():
        raise SystemExit(
            f"missing both {RUNS_NAME} and {SWEEP_NAME} under {results_dir}; cannot size the Core"
        )
    sweep = pd.read_csv(sweep_path)
    match = sweep[
        (sweep["group"] == "loading")
        & (sweep["scenario"] == "hot_evening")
        & (sweep["controller"] == "dt_guardian")
    ]
    if len(match) != 1:
        raise SystemExit(f"{sweep_path} needs one loading/hot_evening/dt_guardian row, found {len(match)}")
    label = f"results/{SWEEP_NAME}, loading / hot_evening / dt_guardian"
    return int(match["opt_in_circuits_n"].iloc[0]), label, {f"results/{SWEEP_NAME}": _sha256(sweep_path)}


def _positive(text: str) -> float:
    number = float(text)
    if not number > 0:
        raise argparse.ArgumentTypeError("--core-life-years must be > 0")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--results-dir", default=str(repo_root() / "results"))
    parser.add_argument("--out", help="output directory (default: the results directory)")
    parser.add_argument("--core-life-years", type=_positive, default=10.0)
    args = parser.parse_args(argv)
    started = time.perf_counter()
    results_dir = Path(args.results_dir)
    out_dir = Path(args.out) if args.out else results_dir

    cfg = load_assumptions()
    assumptions = E.assumptions_from_config(cfg)
    grid_base = E.assumption(cfg, "tariff.grid_base_inr_kwh").point
    full_relays, relays_source, inputs = _full_relays(results_dir)

    runs_path = results_dir / RUNS_NAME
    runs = pd.read_csv(runs_path) if runs_path.is_file() else None
    rows = []
    tiers_meta: dict[str, dict[str, int]] = {}
    for tier in L.TIERS:
        benefits = L.tier_benefits(runs, tier.key, grid_base) if runs is not None else None
        rows.append(L.tier_row(tier, cfg, assumptions, full_relays, benefits, args.core_life_years))
        tiers_meta[tier.key] = L.tier_counts(tier, cfg, full_relays)

    measured_days = [row["run_days"] for row in rows if row["benefits_status"].startswith("measured")]
    if measured_days:
        days_note = f"{int(measured_days[0])} run day(s) of the hottest-day pick, measured"
    else:
        days_note = f"{L.DEFAULT_DAYS} run day planned by the runner; no runs committed"

    leaves = [E.assumption(cfg, key) for key in LEAF_KEYS]
    excludes = E.core_cost(assumptions, E.CoreCostParams(n_opt_in_relays=0)).excludes
    markdown = L.render_markdown(
        rows,
        life_years=args.core_life_years,
        base_scenario=L.BASE_SCENARIO,
        days_note=days_note,
        sources={
            "leaves": leaves,
            "files": inputs,
            "excludes": excludes,
            "full_relays_source": relays_source,
        },
    )
    frame = pd.DataFrame(rows, columns=list(L.ROW_COLUMNS))
    csv_text = frame.to_csv(index=False, float_format="%.6f")

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / MD_NAME).write_text(markdown, encoding="utf-8")
    (out_dir / CSV_NAME).write_text(csv_text, encoding="utf-8")
    config_path = repo_root() / "config" / "assumptions.yaml"
    manifest = {
        "banner": L.SYNTHETIC,
        "command": "make lean-core",
        "core_life_years": args.core_life_years,
        "full_relays_source": relays_source,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "generator": "scripts/lean_core_report.py",
        "git_dirty": bool(_git("status", "--porcelain", "--", ".", ":!results").strip()),
        "git_sha": _git("rev-parse", "HEAD"),
        "inputs": {"config/assumptions.yaml": _sha256(config_path), **inputs},
        "issue": "#181",
        "outputs": {MD_NAME: _text_sha256(markdown), CSV_NAME: _text_sha256(csv_text)},
        "packages": {"pandas": _version("pandas"), "PyYAML": _version("PyYAML")},
        "python": platform.python_version(),
        "runtime_s": round(time.perf_counter() - started, 3),
        "synthetic": L.SYNTHETIC,
        "tiers": tiers_meta,
    }
    (out_dir / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"wrote {out_dir}/{MD_NAME}, {out_dir}/{CSV_NAME}, {out_dir}/{MANIFEST_NAME} "
        f"({manifest['runtime_s']} s; benefits: {'measured' if runs is not None else 'n/a'})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
