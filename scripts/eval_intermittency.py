"""Causal evaluation of renewable-intermittency scenarios (SYNTHETIC).

Runs ``re_cloud_ramp`` and ``re_monsoon_low_solar`` (or ``--scenarios`` overrides) across
``no_control``, ``battery_only``, ``reserve_only``, ``reserve_tariff``, ``reserve_flex``, and
``dt_guardian`` with ``hide_future_outages=True`` on every non-oracle arm.

Writes ``intermittency.csv``, ``intermittency.md``, and ``manifest.json`` into ``--out``
(default: ``outputs/intermittency_check``; never mutates committed ``results/`` unless passed).
All loads, outage windows, and BESS sizing are SYNTHETIC.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import pandas as pd

from dtg.config import repo_root
from dtg.dispatch.reserve import ReserveOnly
from dtg.experiments._common import csv_text, package_version, text_sha256
from dtg.experiments.metrics import compute, losses
from dtg.simulator.run import ScenarioRun, git_metadata

DEFAULT_SCENARIOS = ("re_cloud_ramp", "re_monsoon_low_solar")
CONTROLLERS = (
    "no_control",
    "battery_only",
    "reserve_only",
    "reserve_tariff",
    "reserve_flex",
    "dt_guardian",
)
STEP_H = 0.25

CSV_COLUMNS = (
    "scenario",
    "controller",
    "synthetic",
    "hide_future_outages",
    "n_steps",
    "outage_min",
    "pv_total_kwh",
    "essential_eens_kwh",
    "critical_bus_availability_pct",
    "total_unserved_kwh",
    "peak_pu",
    "max_hot_spot_c",
    "losses_kwh",
    "losses_reason",
    "pv_self_consumption_kwh",
    "renewable_aligned_kwh",
    "pump_shortfall_h",
    "tod_energy_cost_inr",
    "curtailed_kwh",
    "ev_unmet_kwh",
    "final_bess_soc",
    "solver_status_counts",
    "runtime_s",
)


def resolve_scenario_path(name_or_path: str) -> Path:
    """Resolve a scenario bare name under ``scenarios/`` or an explicit YAML path."""
    candidate = Path(name_or_path)
    if candidate.exists():
        return candidate
    if candidate.suffix in (".yaml", ".yml"):
        return repo_root() / "scenarios" / candidate.name
    return repo_root() / "scenarios" / f"{name_or_path}.yaml"


def run_cell(scenario_path: Path, controller: str, *, hide_future_outages: bool = True) -> dict[str, Any]:
    """Run one causal ``(scenario, controller)`` cell and collect metrics verbatim from ``metrics.py``."""
    import yaml

    spec = yaml.safe_load(scenario_path.read_text(encoding="utf-8"))
    scenario_name = spec.get("name", scenario_path.stem)
    is_causal = hide_future_outages and controller != "oracle"

    # Match src/dtg/experiments/reserve_study.py for the composite reserve_tariff policy.
    runner_controller = "tariff_dr" if controller == "reserve_tariff" else controller
    run_spec = {**spec, "controller": {"name": runner_controller, "params": {}}}
    run = ScenarioRun(run_spec, hide_future_outages=is_causal)
    reserve = (
        ReserveOnly(run.cfg, run.plant, run.loads, run.params, run.criterion, None)
        if controller == "reserve_tariff"
        else None
    )

    for i in range(run.n_steps):
        ctx = run.begin_step(i)
        plan = run.plan_with(run.controller, ctx)
        if reserve is not None:
            charge = run.plan_with(reserve, ctx)
            plan = replace(plan, actions=plan.actions + charge.actions)
        run.apply(ctx, plan)

    result = run.finish(write=False)
    m = compute(result)
    loss_info = losses(result)
    status_counts = dict(sorted(Counter(result.timeseries["solver_status"].astype(str)).items()))
    bess_soc = result.timeseries["bess_soc"].dropna()
    final_soc = float(bess_soc.iloc[-1]) if not bess_soc.empty else float("nan")
    pv_total_kwh = float(result.timeseries["pv_kw"].sum() * STEP_H)

    return {
        "scenario": scenario_name,
        "controller": controller,
        "synthetic": True,
        "hide_future_outages": is_causal,
        "n_steps": int(len(result.timeseries)),
        "outage_min": float(m["outage_min"]),
        "pv_total_kwh": pv_total_kwh,
        "essential_eens_kwh": float(m["essential_eens_kwh"]),
        "critical_bus_availability_pct": float(m["critical_bus_availability_pct"]),
        "total_unserved_kwh": float(m["total_unserved_kwh"]),
        "peak_pu": float(m["peak_pu"]),
        "max_hot_spot_c": float(m["max_hot_spot_c"]),
        "losses_kwh": float(loss_info["losses_kwh"]),
        "losses_reason": str(loss_info["losses_reason"]),
        "pv_self_consumption_kwh": float(m["pv_self_consumption_kwh"]),
        "renewable_aligned_kwh": float(m["renewable_aligned_kwh"]),
        "pump_shortfall_h": float(m["pump_shortfall_h"]),
        "tod_energy_cost_inr": float(m["tod_energy_cost_inr"]),
        "curtailed_kwh": float(m["curtailed_kwh"]),
        "ev_unmet_kwh": float(m["ev_unmet_kwh"]),
        "final_bess_soc": final_soc,
        "solver_status_counts": json.dumps(status_counts, sort_keys=True),
        "runtime_s": float(result.manifest["runtime_s"]),
    }


def _fmt(val: Any, digits: int = 2) -> str:
    if isinstance(val, float):
        return "NaN" if math.isnan(val) else f"{val:.{digits}f}"
    return str(val)


def render_markdown(rows: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    """Render a concise Markdown report with explicit SYNTHETIC banner and causal caveats."""
    lines = [
        "# Renewable Intermittency Evaluation (SYNTHETIC)",
        "",
        "> **SYNTHETIC SCENARIOS.** Neighbourhood loads, outage windows, BESS sizing, and the monsoon",
        "> `pv.derate=0.4` attenuation proxy are synthetic. Weather/irradiance traces are real Open-Meteo",
        "> ERA5 reanalysis for Lucknow (`data/weather/lucknow_summer.csv`): `2024-05-07` (sharp afternoon",
        "> cloud ramp) and `2024-06-29` (lowest-solar overcast day in archive).",
        "",
        "## Causal & Simulator Notes",
        "",
        f"- **Outage causality:** `hide_future_outages={meta['hide_future_outages']}` for all controllers",
        "  in this sweep (no future outage foresight).",
        "- **Residual lookahead caveat:** `ScenarioRun` passes `horizon(self.pv, fi)` as `signals.pv_fc_kw`",
        "  and `ambient_fc` as `ambient_fc_c`; `persistence` forecaster reads the extended BAU series with",
        "  cold-start convention. Rule-based `reserve_only`, `reserve_flex`, and `tariff_dr` ignore future",
        "  PV forecasts and thermal headroom; `dt_guardian` consumes them.",
        "- **Composite policy:** `reserve_tariff` combines `tariff_dr` with `ReserveOnly` BESS charging,",
        "  matching `src/dtg/experiments/reserve_study.py`.",
        "- **Losses metric:** `losses_kwh` is DT copper load loss verbatim from `metrics.losses()`",
        "  (`P_LL,rated * sum(K^2) * 0.25 h`); no-load core loss cancels across controllers and LV feeder",
        "  line losses are excluded.",
        "- **Simulator limitations:** `config/assumptions.yaml` has no synthetic cloud-ramp or monsoon",
        "  irradiance override (`days.synthetic` tiles a clear-sky reference), so real ERA5 dates are used.",
        "  Baseline `DT-REF` EV yard (20 vehicles) is retained unchanged for schema parity.",
        "",
        f"- **Git SHA:** `{meta['git_sha']}` (`git_dirty={meta['git_dirty']}`)",
        "",
        "## Results",
        "",
        "| scenario | controller | outage_min | pv_total_kwh | essential_eens_kwh | peak_pu | "
        "max_hot_spot_c | losses_kwh | pv_self_consumption_kwh | renewable_aligned_kwh | "
        "pump_shortfall_h | tod_energy_cost_inr | solver_status_counts | hide_future_outages |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['scenario']} | {r['controller']} | {_fmt(r['outage_min'], 0)} | "
            f"{_fmt(r['pv_total_kwh'], 1)} | {_fmt(r['essential_eens_kwh'], 2)} | "
            f"{_fmt(r['peak_pu'], 3)} | {_fmt(r['max_hot_spot_c'], 1)} | "
            f"{_fmt(r['losses_kwh'], 2)} | {_fmt(r['pv_self_consumption_kwh'], 1)} | "
            f"{_fmt(r['renewable_aligned_kwh'], 1)} | {_fmt(r['pump_shortfall_h'], 2)} | "
            f"{_fmt(r['tod_energy_cost_inr'], 1)} | `{r['solver_status_counts']}` | "
            f"{r['hide_future_outages']} |"
        )
    lines.append("")
    return "\n".join(lines)


def write_bundle(out_dir: Path, rows: list[dict[str, Any]], scenarios: tuple[str, ...]) -> dict[str, Any]:
    """Write ``intermittency.csv``, ``intermittency.md``, and ``manifest.json`` with SHA-256 checksums."""
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_str = csv_text(CSV_COLUMNS, [[r[col] for col in CSV_COLUMNS] for r in rows])
    csv_sha = text_sha256(csv_str)
    meta = {
        **git_metadata(),
        "synthetic": True,
        "hide_future_outages": True,
        "scenarios": list(scenarios),
        "controllers": sorted({str(r["controller"]) for r in rows}),
        "n_runs": len(rows),
        "python": platform.python_version(),
        "platform": platform.system(),
        "packages": {pkg: package_version(pkg) for pkg in ("numpy", "pandas", "pyyaml", "scipy", "highspy")},
        "csv_sha256": csv_sha,
    }
    md_str = render_markdown(rows, meta)
    md_sha = text_sha256(md_str)
    meta["sha256"] = {"intermittency.csv": csv_sha, "intermittency.md": md_sha}

    csv_path = out_dir / "intermittency.csv"
    md_path = out_dir / "intermittency.md"
    manifest_path = out_dir / "manifest.json"
    csv_path.write_text(csv_str, encoding="utf-8", newline="\n")
    md_path.write_text(md_str, encoding="utf-8", newline="\n")
    manifest_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")

    # Sanity-check written file hash matches manifest.
    assert hashlib.sha256(csv_path.read_bytes()).hexdigest() == csv_sha
    assert hashlib.sha256(md_path.read_bytes()).hexdigest() == md_sha
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenarios",
        nargs="+",
        default=list(DEFAULT_SCENARIOS),
        help="Scenario names under scenarios/ or explicit YAML paths.",
    )
    parser.add_argument(
        "--controllers",
        nargs="+",
        default=list(CONTROLLERS),
        choices=list(CONTROLLERS),
        help="Controllers to evaluate causally (hide_future_outages=True).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=repo_root() / "outputs" / "intermittency_check",
        help="Output directory (defaults to gitignored outputs/intermittency_check).",
    )
    args = parser.parse_args()

    rows: list[dict[str, Any]] = []
    scenario_names: list[str] = []
    for name in args.scenarios:
        path = resolve_scenario_path(name)
        scenario_names.append(path.stem)
        for ctrl in args.controllers:
            print(f"[eval_intermittency] running {path.stem} / {ctrl} (hide_future_outages=True) ...")
            row = run_cell(path, ctrl, hide_future_outages=True)
            rows.append(row)
            print(
                f"  -> eens={row['essential_eens_kwh']:.2f} kWh, peak={row['peak_pu']:.3f} pu, "
                f"hs={row['max_hot_spot_c']:.1f} C, loss={row['losses_kwh']:.2f} kWh, "
                f"status={row['solver_status_counts']}"
            )

    meta = write_bundle(args.out, rows, tuple(scenario_names))
    # Verify CSV round-trip shape.
    df = pd.read_csv(args.out / "intermittency.csv")
    print(f"\nWrote {len(df)} rows to {args.out} (csv_sha256={meta['csv_sha256'][:12]}...)")


if __name__ == "__main__":
    main()
