"""Fast causal 1-day representative 4-DT 11 kV feeder-stress evaluation (SYNTHETIC).

Runs four existing scenarios as a representative 4-DT 11 kV feeder (each forced in-memory to
``days.n = 1`` without editing scenario YAML files), with ``hide_future_outages=True``:
- ``DT-1``: ``lightly_loaded`` (below watchlist, <0.80 pu)
- ``DT-2``: ``approaching_0p85`` (approaching band, 0.80–0.90 pu)
- ``DT-3``: ``hot_evening`` (bridge band, >0.90 pu)
- ``DT-4``: ``overloaded_1p5`` (severe bridge band, >0.90 pu)

Compares ``no_control`` vs ``reserve_flex`` (and optionally ``dt_guardian`` via ``--controllers``).
Writes ``feeder_stress.csv``, ``feeder_stress.md`` (with explicit SYNTHETIC + lumped radial proxy
banner), and ``manifest.json`` (git SHA, dirty flag, SHA-256 of CSV/MD) to ``--out``
(default: ``outputs/feeder_stress``, gitignored).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
from pathlib import Path
from typing import Any

import yaml

from dtg.config import repo_root
from dtg.experiments._common import csv_text, package_version, text_sha256
from dtg.network.feeder_analytics import (
    CO2_MISSING_REASON,
    HOSTING_METHOD,
    LV_LOSS_METHOD,
    DTFeederRow,
    FeederSummary,
    aggregate_feeder,
    compute_dt_row_from_run,
    lookup_grid_co2_factor,
)
from dtg.simulator.run import ScenarioRun, git_metadata

FEEDER_DTS: tuple[tuple[str, str], ...] = (
    ("DT-1", "lightly_loaded"),
    ("DT-2", "approaching_0p85"),
    ("DT-3", "hot_evening"),
    ("DT-4", "overloaded_1p5"),
)
DEFAULT_CONTROLLERS: tuple[str, ...] = ("no_control", "reserve_flex")

CSV_COLUMNS: tuple[str, ...] = (
    "dt_id",
    "scenario",
    "controller",
    "synthetic",
    "hide_future_outages",
    "n_steps",
    "duration_h",
    "segment",
    "recommended_tier",
    "rating_kva",
    "peak_kva",
    "peak_pu",
    "max_hot_spot_c",
    "dt_copper_loss_kwh",
    "lv_line_loss_proxy_kwh",
    "total_loss_proxy_kwh",
    "lv_loss_method",
    "voltage_violation_min",
    "v_min_pu",
    "v_max_pu",
    "static_hosting_headroom_kw",
    "managed_hosting_headroom_kw",
    "hosting_headroom_uplift_kw",
    "hosting_method",
    "reverse_flow_steps",
    "insufficient_flex_count",
    "event_frames",
    "co2_avoided_kg",
    "co2_reason",
    "runtime_s",
)


def _scenario_path(name: str) -> Path:
    candidate = Path(name)
    if candidate.exists():
        return candidate
    return repo_root() / "scenarios" / f"{name}.yaml"


def run_dt_cell(
    dt_id: str,
    scenario_name: str,
    controller: str,
    *,
    days_n: int = 1,
    baseline_peak_kva: float | None = None,
) -> tuple[DTFeederRow, float]:
    """Run one causal DT scenario cell and return ``(DTFeederRow, runtime_s)``."""
    spec = yaml.safe_load(_scenario_path(scenario_name).read_text(encoding="utf-8"))
    spec["days"] = {**spec["days"], "n": int(days_n)}
    spec["controller"] = {"name": controller, "params": {}}

    run = ScenarioRun(spec, hide_future_outages=True)
    for i in range(run.n_steps):
        ctx = run.begin_step(i)
        plan = run.plan_with(run.controller, ctx)
        run.apply(ctx, plan)
    result = run.finish(write=False)

    row = compute_dt_row_from_run(
        result,
        dt_id=dt_id,
        scenario=spec.get("name", scenario_name),
        controller=controller,
        baseline_peak_kva=baseline_peak_kva,
    )
    return row, float(result.manifest["runtime_s"])


def _row_to_csv_dict(row: DTFeederRow, runtime_s: float) -> dict[str, Any]:
    return {
        "dt_id": row.dt_id,
        "scenario": row.scenario,
        "controller": row.controller,
        "synthetic": row.synthetic,
        "hide_future_outages": True,
        "n_steps": row.n_steps,
        "duration_h": row.duration_h,
        "segment": row.segment,
        "recommended_tier": row.recommended_tier,
        "rating_kva": round(row.rating_kva, 3),
        "peak_kva": round(row.peak_kva, 3),
        "peak_pu": round(row.peak_pu, 4),
        "max_hot_spot_c": round(row.max_hot_spot_c, 2),
        "dt_copper_loss_kwh": round(row.dt_copper_loss_kwh, 4),
        "lv_line_loss_proxy_kwh": round(row.lv_line_loss_proxy_kwh, 4),
        "total_loss_proxy_kwh": round(row.total_loss_proxy_kwh, 4),
        "lv_loss_method": row.lv_loss_method,
        "voltage_violation_min": round(row.voltage_violation_min, 1),
        "v_min_pu": round(row.v_min_pu, 4) if math.isfinite(row.v_min_pu) else "",
        "v_max_pu": round(row.v_max_pu, 4) if math.isfinite(row.v_max_pu) else "",
        "static_hosting_headroom_kw": round(row.static_hosting_headroom_kw, 3),
        "managed_hosting_headroom_kw": round(row.managed_hosting_headroom_kw, 3),
        "hosting_headroom_uplift_kw": round(row.hosting_headroom_uplift_kw, 3),
        "hosting_method": row.hosting_method,
        "reverse_flow_steps": row.reverse_flow_steps,
        "insufficient_flex_count": row.insufficient_flex_count,
        "event_frames": "|".join(row.event_frame_codes),
        "co2_avoided_kg": "" if row.co2_avoided_kg is None else round(row.co2_avoided_kg, 4),
        "co2_reason": row.co2_reason,
        "runtime_s": round(runtime_s, 3),
    }


def _fmt(val: float | None, digits: int = 2) -> str:
    if val is None:
        return "None"
    if not math.isfinite(val):
        return "NaN"
    return f"{val:.{digits}f}"


def render_markdown(
    rows: list[DTFeederRow],
    summaries: dict[str, FeederSummary],
    meta: dict[str, Any],
) -> str:
    """Render the feeder-stress report with explicit SYNTHETIC + proxy disclaimers."""
    lines = [
        "# 4-DT 11 kV Feeder Stress Evaluation",
        "",
        "> **SYNTHETIC · lumped radial proxy (not OpenDSS).**",
        "> All neighbourhood loads and equipment profiles are synthetic simulations on real Open-Meteo",
        "> ERA5 Lucknow weather (`days.n=1` per DT, `hide_future_outages=True`).",
        f"> LV feeder losses use `{LV_LOSS_METHOD}` and hosting headroom uses `{HOSTING_METHOD}`.",
        "> Segment bands (`<0.80`, `0.80–0.90`, `>0.90 pu`) are scenario labels aligned to",
        "> `results/economics.md` (press-reported CEA advisory, not verified regulation).",
        "",
        "## Provenance & Config Checks",
        "",
        f"- **Git SHA:** `{meta['git_sha']}` (`git_dirty={meta['git_dirty']}`)",
        f"- **Causality:** `hide_future_outages=True` on all cells ({meta['n_runs']} runs, 1 day each)",
        f"- **CO2 factor in `config/assumptions.yaml`:** `{meta['co2_status']}`",
        "",
        "## Per-DT Results",
        "",
        "| DT | scenario | controller | segment | peak_pu | max_hs_c | dt_copper_kwh | lv_proxy_kwh | "
        "total_loss_kwh | v_viol_min | v_min_pu | v_max_pu | static_hc_kw | managed_hc_kw | "
        "hc_uplift_kw | event_frames | recommended_tier |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for r in rows:
        frames = ", ".join(r.event_frame_codes) if r.event_frame_codes else "none"
        lines.append(
            f"| {r.dt_id} | {r.scenario} | {r.controller} | {r.segment} | "
            f"{_fmt(r.peak_pu, 3)} | {_fmt(r.max_hot_spot_c, 1)} | "
            f"{_fmt(r.dt_copper_loss_kwh, 2)} | {_fmt(r.lv_line_loss_proxy_kwh, 2)} | "
            f"{_fmt(r.total_loss_proxy_kwh, 2)} | {_fmt(r.voltage_violation_min, 0)} | "
            f"{_fmt(r.v_min_pu, 4)} | {_fmt(r.v_max_pu, 4)} | "
            f"{_fmt(r.static_hosting_headroom_kw, 1)} | {_fmt(r.managed_hosting_headroom_kw, 1)} | "
            f"{_fmt(r.hosting_headroom_uplift_kw, 1)} | {frames} | {r.recommended_tier} |"
        )

    lines.extend(
        [
            "",
            "## Feeder-Wide Summary (vs `no_control` baseline)",
            "",
            "| controller | dt_copper_kwh | lv_proxy_kwh | total_loss_kwh | loss_saving_kwh | "
            "v_viol_min | v_viol_delta_min | static_hc_kw | managed_hc_kw | hc_uplift_kw | "
            "triage_order (worst first) | co2_avoided_kg |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|",
        ]
    )
    for ctrl, s in summaries.items():
        lines.append(
            f"| {ctrl} | {_fmt(s.total_dt_copper_loss_kwh, 2)} | {_fmt(s.total_lv_line_loss_proxy_kwh, 2)} | "
            f"{_fmt(s.total_loss_proxy_kwh, 2)} | {_fmt(s.total_loss_saving_kwh, 2)} | "
            f"{_fmt(s.total_voltage_violation_min, 0)} | {_fmt(s.voltage_violation_delta_min, 0)} | "
            f"{_fmt(s.total_static_hosting_headroom_kw, 1)} | "
            f"{_fmt(s.total_managed_hosting_headroom_kw, 1)} | "
            f"{_fmt(s.hosting_headroom_uplift_kw, 1)} | {' > '.join(s.triage_order)} | "
            f"{_fmt(s.co2_avoided_kg, 2)} |"
        )

    lines.extend(
        [
            "",
            "## Caveats",
            "",
            f"- **LV losses:** `{LV_LOSS_METHOD}` using `network.voltage` from `config/assumptions.yaml`.",
            "  Not an OpenDSS unbalanced 4-wire power-flow solution.",
            f"- **Hosting headroom:** `{HOSTING_METHOD}` computed as "
            "`max(0, rating_kva * 0.90 - peak_kva) * pf`.",
            "  Not OpenDSS thermal/voltage hosting capacity.",
            f"- **CO2 avoided:** `{CO2_MISSING_REASON}`.",
            "- **Thermal loss metric:** `dt_copper_loss_kwh` comes verbatim from "
            "`dtg.experiments.metrics.losses()`.",
            "",
        ]
    )
    return "\n".join(lines)


def run_feeder_evaluation(
    *,
    controllers: tuple[str, ...] = DEFAULT_CONTROLLERS,
    out_dir: Path,
    days_n: int = 1,
) -> dict[str, Any]:
    """Run the 4-DT feeder stress evaluation and write CSV, Markdown, and manifest."""
    from dtg.config import load_assumptions

    cfg = load_assumptions()
    co2_factor, co2_status = lookup_grid_co2_factor(cfg)

    all_rows: list[DTFeederRow] = []
    csv_dicts: list[dict[str, Any]] = []
    by_controller: dict[str, list[DTFeederRow]] = {}
    baseline_peaks: dict[str, float] = {}

    ordered_controllers = list(controllers)
    if "no_control" in ordered_controllers:
        ordered_controllers.remove("no_control")
        ordered_controllers.insert(0, "no_control")

    for ctrl in ordered_controllers:
        ctrl_rows: list[DTFeederRow] = []
        for dt_id, scen in FEEDER_DTS:
            base_peak = None if ctrl == "no_control" else baseline_peaks.get(dt_id)
            print(f"[eval_feeder_stress] {dt_id} ({scen}) / {ctrl} (days={days_n}, causal) ...")
            row, runtime_s = run_dt_cell(
                dt_id,
                scen,
                ctrl,
                days_n=days_n,
                baseline_peak_kva=base_peak,
            )
            if ctrl == "no_control":
                baseline_peaks[dt_id] = row.peak_kva
            ctrl_rows.append(row)
            all_rows.append(row)
            csv_dicts.append(_row_to_csv_dict(row, runtime_s))
        by_controller[ctrl] = ctrl_rows

    baseline_rows = by_controller.get("no_control")
    summaries: dict[str, FeederSummary] = {}
    for ctrl in ordered_controllers:
        summaries[ctrl] = aggregate_feeder(
            by_controller[ctrl],
            baseline_rows=None if ctrl == "no_control" else baseline_rows,
            co2_factor_kg_per_kwh=co2_factor,
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    csv_str = csv_text(CSV_COLUMNS, [[d[c] for c in CSV_COLUMNS] for d in csv_dicts])
    csv_sha = text_sha256(csv_str)
    meta: dict[str, Any] = {
        **git_metadata(),
        "synthetic": True,
        "hide_future_outages": True,
        "days_n": int(days_n),
        "feeder": [{"dt_id": dt_id, "scenario": scen} for dt_id, scen in FEEDER_DTS],
        "controllers": ordered_controllers,
        "n_runs": len(all_rows),
        "lv_loss_method": LV_LOSS_METHOD,
        "hosting_method": HOSTING_METHOD,
        "co2_factor_kg_per_kwh": co2_factor,
        "co2_status": co2_status,
        "python": platform.python_version(),
        "platform": platform.system(),
        "packages": {pkg: package_version(pkg) for pkg in ("numpy", "pandas", "pyyaml", "scipy", "highspy")},
        "csv_sha256": csv_sha,
    }
    md_str = render_markdown(all_rows, summaries, meta)
    md_sha = text_sha256(md_str)
    meta["sha256"] = {"feeder_stress.csv": csv_sha, "feeder_stress.md": md_sha}

    csv_path = out_dir / "feeder_stress.csv"
    md_path = out_dir / "feeder_stress.md"
    manifest_path = out_dir / "manifest.json"
    csv_path.write_text(csv_str, encoding="utf-8")
    md_path.write_text(md_str, encoding="utf-8")
    manifest_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    assert hashlib.sha256(csv_path.read_bytes()).hexdigest() == csv_sha
    assert hashlib.sha256(md_path.read_bytes()).hexdigest() == md_sha
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--controllers",
        nargs="+",
        default=list(DEFAULT_CONTROLLERS),
        help="Controllers to evaluate (default: no_control reserve_flex).",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=1,
        help="Number of simulation days per DT (default: 1).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=repo_root() / "outputs" / "feeder_stress",
        help="Output directory (default: gitignored outputs/feeder_stress).",
    )
    args = parser.parse_args()
    meta = run_feeder_evaluation(controllers=tuple(args.controllers), out_dir=args.out, days_n=args.days)
    print(f"[eval_feeder_stress] wrote {args.out} (csv_sha256={meta['csv_sha256'][:12]}...)")


if __name__ == "__main__":
    main()
