"""Build an end-to-end offline demo replay bundle from one committed scenario (#74, #84, #171)."""

from __future__ import annotations

import argparse
import copy
import json
import math
from pathlib import Path
from typing import Any

import pandas as pd

from dtg.dashboard.build import build_dashboard
from dtg.experiments import metrics as M
from dtg.interface.constraint import build_message, exporter_git_sha
from dtg.schema import STEP
from dtg.simulator.run import resolve, run_scenario


def _json_safe(value: Any) -> Any:
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


def _outage_windows(supply: pd.Series) -> list[dict[str, Any]]:
    windows: list[dict[str, Any]] = []
    in_outage = False
    start_ts: pd.Timestamp | None = None
    steps = 0
    step_min = int(STEP / pd.Timedelta(minutes=1))
    for ts, avail in supply.astype(bool).items():
        if not avail and not in_outage:
            in_outage = True
            start_ts = pd.Timestamp(ts)
            steps = 1
        elif not avail and in_outage:
            steps += 1
        elif avail and in_outage and start_ts is not None:
            end_ts = pd.Timestamp(ts)
            windows.append(
                {
                    "start": start_ts.isoformat(),
                    "end": end_ts.isoformat(),
                    "duration_min": steps * step_min,
                }
            )
            in_outage = False
            start_ts = None
            steps = 0
    if in_outage and start_ts is not None:
        end_ts = pd.Timestamp(supply.index[-1]) + STEP
        windows.append(
            {
                "start": start_ts.isoformat(),
                "end": end_ts.isoformat(),
                "duration_min": steps * step_min,
            }
        )
    return windows


def _kpi_block(run_dir: Path) -> tuple[M.RunResult, dict[str, Any]]:
    run = M.load_run(run_dir)
    computed = M.compute(run)
    actions_n = sum(1 for event in run.events if event.type == "ACTION")
    block = {
        "peak_kva": _json_safe(float(computed["peak_kva"])),
        "max_hot_spot_c": _json_safe(float(computed["max_hot_spot_c"])),
        "essential_eens_kwh": _json_safe(float(computed["essential_eens_kwh"])),
        "critical_bus_availability_pct": _json_safe(float(computed["critical_bus_availability_pct"])),
        "verified_flex_kwh": _json_safe(float(computed["verified_flex_kwh"])),
        "actions_n": actions_n,
    }
    return run, block


def extract_replay_timeline(controlled_dir: Path, baseline_dir: Path) -> dict[str, Any]:
    """Extract replay clock milestones and side-by-side KPIs from two run directories."""
    ctrl_run, ctrl_kpis = _kpi_block(Path(controlled_dir))
    base_run, base_kpis = _kpi_block(Path(baseline_dir))

    ts_ctrl = ctrl_run.timeseries
    ts_base = base_run.timeseries
    solar_idx = ts_base["pv_kw"].idxmax()
    bau_idx = ts_base["dt_kva"].idxmax()
    first_action_event = next((e for e in ctrl_run.events if e.type == "ACTION"), None)
    first_action = (
        {
            "timestamp": first_action_event.t.isoformat(),
            "load_id": first_action_event.payload.get("load_id"),
            "kind": first_action_event.payload.get("kind"),
        }
        if first_action_event is not None
        else None
    )
    scenario_meta = ctrl_run.manifest.get("scenario", {})
    scenario_name = (
        scenario_meta.get("name")
        if isinstance(scenario_meta, dict)
        else str(scenario_meta or Path(controlled_dir).name)
    )
    return {
        "scenario": scenario_name,
        "controlled_controller": ctrl_run.manifest.get("controller"),
        "baseline_controller": base_run.manifest.get("controller"),
        "date_range_ist": {
            "start": ts_ctrl.index[0].isoformat(),
            "end": (ts_ctrl.index[-1] + STEP).isoformat(),
            "n_steps": int(len(ts_ctrl)),
        },
        "synthetic": bool(ctrl_run.summary.get("synthetic_loads", True)),
        "solar_peak": {
            "timestamp": pd.Timestamp(solar_idx).isoformat(),
            "pv_kw": round(float(ts_base.loc[solar_idx, "pv_kw"]), 3),
        },
        "bau_peak": {
            "timestamp": pd.Timestamp(bau_idx).isoformat(),
            "kva": round(float(ts_base.loc[bau_idx, "dt_kva"]), 3),
        },
        "first_action": first_action,
        "outage_windows": _outage_windows(ts_ctrl["supply_available"]),
        "kpis": {
            str(ctrl_run.manifest.get("controller", "controlled")): ctrl_kpis,
            str(base_run.manifest.get("controller", "baseline")): base_kpis,
        },
    }


def _fmt_num(val: float | None, decimals: int = 2) -> str:
    return "n/a" if val is None else f"{val:.{decimals}f}"


def render_timeline_markdown(timeline: dict[str, Any]) -> str:
    """Render deterministic Markdown replay milestones and KPI table for demo narration."""
    ctrl_name = str(timeline["controlled_controller"])
    base_name = str(timeline["baseline_controller"])
    ctrl_kpis = timeline["kpis"][ctrl_name]
    base_kpis = timeline["kpis"][base_name]
    window = timeline["date_range_ist"]
    solar = timeline["solar_peak"]
    bau = timeline["bau_peak"]
    lines = [
        f"# Demo replay timeline — {timeline['scenario']}",
        "",
        "**SYNTHETIC loads**, driven by committed Lucknow reanalysis weather. "
        "Simulated only, not field data.",
        "",
        f"- **Window (IST):** `{window['start']}` to `{window['end']}` ({window['n_steps']} steps)",
        f"- **Solar peak:** `{solar['timestamp']}` ({solar['pv_kw']:.2f} kW)",
        f"- **BAU net peak ({base_name}):** `{bau['timestamp']}` ({bau['kva']:.2f} kVA)",
    ]
    if timeline["first_action"] is not None:
        fa = timeline["first_action"]
        lines.append(
            f"- **First control action ({ctrl_name}):** `{fa['timestamp']}` "
            f"(`{fa['load_id']}`, `{fa['kind']}`)"
        )
    else:
        lines.append(f"- **First control action ({ctrl_name}):** none")
    if timeline["outage_windows"]:
        spans = ", ".join(
            f"`{w['start']}`–`{w['end']}` ({w['duration_min']} min)" for w in timeline["outage_windows"]
        )
        lines.append(f"- **Outage windows:** {spans}")
    else:
        lines.append("- **Outage windows:** none")

    kpi_rows = [
        ("Peak DT loading (kVA)", _fmt_num(base_kpis["peak_kva"]), _fmt_num(ctrl_kpis["peak_kva"])),
        (
            "Max hot-spot estimate (°C)",
            _fmt_num(base_kpis["max_hot_spot_c"]),
            _fmt_num(ctrl_kpis["max_hot_spot_c"]),
        ),
        (
            "Essential EENS (kWh)",
            _fmt_num(base_kpis["essential_eens_kwh"]),
            _fmt_num(ctrl_kpis["essential_eens_kwh"]),
        ),
        (
            "Critical-bus availability (%)",
            _fmt_num(base_kpis["critical_bus_availability_pct"]),
            _fmt_num(ctrl_kpis["critical_bus_availability_pct"]),
        ),
        (
            "Verified flexibility (kWh)",
            _fmt_num(base_kpis["verified_flex_kwh"]),
            _fmt_num(ctrl_kpis["verified_flex_kwh"]),
        ),
        ("Control actions (count)", str(base_kpis["actions_n"]), str(ctrl_kpis["actions_n"])),
    ]
    lines += [
        "",
        "## Side-by-side KPIs",
        "",
        f"| Metric | {base_name} | {ctrl_name} |",
        "|---|---:|---:|",
        *(f"| {label} | {b_val} | {c_val} |" for label, b_val, c_val in kpi_rows),
    ]
    return "\n".join(lines) + "\n"


def build_bundle(
    scenario_path: Path,
    out_dir: Path,
    *,
    controller: str = "dt_guardian",
    baseline: str = "no_control",
    forecaster: str | None = None,
) -> dict[str, Path]:
    """Run controlled + baseline replays and emit dashboard HTML, constraint JSON and timeline."""
    base_spec, _, _ = resolve(Path(scenario_path))
    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    def _run_one(ctrl_name: str) -> Path:
        spec = copy.deepcopy(base_spec)
        spec["controller"] = {"name": ctrl_name, "params": {}}
        if forecaster is not None:
            spec["forecaster"] = {"name": forecaster}
        if ctrl_name == "oracle":
            spec["forecaster"] = {"name": "oracle"}
        run_dir = out_root / ctrl_name
        run_scenario(spec, out_dir=run_dir, write=True)
        return run_dir

    ctrl_dir = _run_one(controller)
    base_dir = _run_one(baseline)

    dashboard_path = out_root / "dashboard.html"
    dashboard_path.write_text(build_dashboard(ctrl_dir, base_dir), encoding="utf-8")

    constraint_path = out_root / "dt_constraint.json"
    message = build_message(ctrl_dir, generator_git_sha=exporter_git_sha())
    constraint_path.write_text(json.dumps(message, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    timeline = extract_replay_timeline(ctrl_dir, base_dir)
    timeline_json_path = out_root / "replay_timeline.json"
    timeline_md_path = out_root / "replay_timeline.md"
    timeline_json_path.write_text(
        json.dumps(_json_safe(timeline), indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    timeline_md_path.write_text(render_timeline_markdown(timeline), encoding="utf-8")

    return {
        "controlled_dir": ctrl_dir,
        "baseline_dir": base_dir,
        "dashboard": dashboard_path,
        "dt_constraint": constraint_path,
        "timeline_json": timeline_json_path,
        "timeline_md": timeline_md_path,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a scenario replay bundle (dashboard HTML, constraint JSON, replay timeline)."
    )
    parser.add_argument(
        "--scenario",
        type=Path,
        default=Path("scenarios/demo_hot_day_replay.yaml"),
        help="Scenario YAML path (default: scenarios/demo_hot_day_replay.yaml).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("outputs/demo_replay"),
        help="Bundle output directory (default: outputs/demo_replay).",
    )
    parser.add_argument(
        "--controller",
        default="dt_guardian",
        help="Controlled strategy name (default: dt_guardian).",
    )
    parser.add_argument(
        "--baseline",
        default="no_control",
        help="Comparison baseline name (default: no_control).",
    )
    parser.add_argument(
        "--forecaster",
        default=None,
        help="Optional forecaster override for both runs (default: scenario forecaster).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    written = build_bundle(
        args.scenario,
        args.out,
        controller=args.controller,
        baseline=args.baseline,
        forecaster=args.forecaster,
    )
    print(
        f"wrote demo bundle in {args.out}: "
        + ", ".join(str(p.name) for k, p in written.items() if not k.endswith("_dir"))
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
