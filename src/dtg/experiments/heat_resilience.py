"""Generated heat-resilience evidence (#97): the alert scenario against its no-alert twin.

``make heat-resilience`` runs ``scenarios/heatwave_alert_2024.yaml`` and
``scenarios/heatwave_alert_2024_noalert.yaml`` in memory and writes exactly three files to
``results/``: ``heat_resilience.md``, ``heat_resilience.csv`` and
``heat_resilience_manifest.json``. The pair uses the same days, seed, controller, forecaster, battery
and event schedule; the only intended difference is the manual heat-alert input (and the cooling
centre that exists only on alert days, which is part of the mode).

SYNTHETIC: the loads, forecast errors and the alert dates are scenario inputs. The committed weather
is Open-Meteo/ERA5 reanalysis, not a field measurement, and the alert dates are manual dates derived
from the Lucknow City Heat Action Plan thresholds applied to that reanalysis. They are not an archived
IMD bulletin. The report makes no mortality, morbidity or health-outcome claim; the simulator does not
model health.

Every value in the tables is computed from the two runs' own outputs. No number is typed by hand.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import platform
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from dtg.config import repo_root
from dtg.experiments.version import RESULTS_VERSION
from dtg.simulator.events import ACTION
from dtg.simulator.run import RunResult, run_scenario

PAIR = ("heatwave_alert_2024", "heatwave_alert_2024_noalert")
OUTPUTS = ("heat_resilience.md", "heat_resilience.csv", "heat_resilience_manifest.json")
STEP_H = 0.25
NAN = float("nan")
EPS = 1e-9
BANNER = "SYNTHETIC — simulated output, not field data. No mortality or health claim is made."
# Scenario keys the twin is allowed to differ in (the mode and its name/description).
PAIR_KEYS = frozenset({"name", "description", "heat_alert", "heat_alert_file", "overrides"})
TWIN_OVERRIDE_KEYS = frozenset({"heat_resilience.cooling_centre_kw", "heat_resilience.cooling_centre_pf"})


@dataclass(frozen=True)
class MetricRow:
    key: str
    label: str
    unit: str
    fmt: str


METRIC_ROWS = (
    MetricRow("heat_alert_steps", "Heat-alert steps", "count", ".0f"),
    MetricRow("heat_alert_hours", "Heat-alert hours", "h", ".2f"),
    MetricRow("critical_unserved_kwh", "Critical-bus unserved energy", "kWh", ".3f"),
    MetricRow("critical_bus_availability_pct", "Critical-bus availability", "%", ".3f"),
    MetricRow("critical_protected_alert_h", "Alert hours with critical bus fully protected", "h", ".2f"),
    MetricRow("vulnerable_cooling_curtailed_kwh", "Vulnerable cooling curtailed", "kWh", ".3f"),
    MetricRow("vulnerable_cooling_curtailed_min", "Vulnerable cooling curtailed", "min", ".0f"),
    MetricRow("vulnerable_cooling_circuits_n", "Vulnerable cooling circuits", "count", ".0f"),
    MetricRow("bess_soc_floor", "BESS SoC floor (run)", "SoC", ".4f"),
    MetricRow("bess_soc_floor_alert", "BESS SoC floor (alert steps)", "SoC", ".4f"),
    MetricRow("headroom_mean_alert_kva", "Thermal headroom on alert steps (mean)", "kVA", ".2f"),
    MetricRow("headroom_applied_mean_alert_kva", "Applied headroom on alert steps (mean)", "kVA", ".2f"),
    MetricRow("headroom_factor_used", "Applied / thermal headroom on alert steps", "-", ".4f"),
    MetricRow("actions_n", "Applied action records", "count", ".0f"),
    MetricRow("why_records_heat_alert_n", "Why-records naming the heat alert", "count", ".0f"),
    MetricRow("insufficient_flex_events_n", "INSUFFICIENT_FLEX escalations", "count", ".0f"),
    MetricRow("curtailed_kwh_total", "All curtailed energy", "kWh", ".3f"),
    MetricRow("peak_kva", "Peak DT apparent power", "kVA", ".2f"),
)


def _step_hours(series: pd.Series) -> float:
    return float(series.sum() * STEP_H)


def _bool_column(frame: pd.DataFrame, name: str) -> pd.Series:
    if name not in frame.columns:
        raise ValueError(f"run timeseries lacks {name!r}; re-run the scenario with the current runner")
    return frame[name].astype(bool)


def _vulnerable_ids(run: RunResult) -> set[str]:
    meta = run.load_tables.get("loads_meta")
    if meta is None or "vulnerable" not in meta.columns:
        return set()
    return {str(load_id) for load_id in meta.loc[meta["vulnerable"].astype(bool), "id"]}


def summarise(run: RunResult) -> dict[str, float]:
    """The heat-resilience metrics of one run, computed only from its timeseries, events and tables."""
    ts = run.timeseries
    alert = _bool_column(ts, "heat_alert")
    alert_steps = int(alert.sum())
    critical_served = ts.critical_served_kw.astype(float)
    critical_unserved = ts.critical_unserved_kw.astype(float)
    demand = float(critical_served.sum() + critical_unserved.sum())
    protected_alert_h = float(((critical_unserved <= EPS) & alert).sum() * STEP_H)
    soc = ts.bess_soc.astype(float)
    soc_alert = soc[alert]
    headroom = ts.headroom_kva.astype(float)
    applied = (
        ts.headroom_kva_applied.astype(float)
        if "headroom_kva_applied" in ts.columns
        else pd.Series(NAN, index=ts.index)
    )
    headroom_alert = headroom[alert]
    applied_alert = applied[alert]
    raw_mean = float(headroom_alert.mean()) if headroom_alert.notna().any() else NAN
    applied_mean = float(applied_alert.mean()) if applied_alert.notna().any() else NAN
    factor = applied_mean / raw_mean if raw_mean and np.isfinite(raw_mean) else NAN

    vulnerable = _vulnerable_ids(run)
    circuits = run.load_tables.get("curtailment_by_load")
    if circuits is None or circuits.empty:
        vulnerable_kwh = vulnerable_min = 0.0
    else:
        selected = circuits[circuits["load_id"].astype(str).isin(vulnerable)]
        vulnerable_kwh = float(selected["curtailed_kwh"].sum())
        vulnerable_min = float(selected["curtailed_min"].sum())

    actions = [e for e in run.events if e.type == ACTION]
    return {
        "heat_alert_steps": float(alert_steps),
        "heat_alert_hours": alert_steps * STEP_H,
        "critical_unserved_kwh": _step_hours(critical_unserved),
        "critical_bus_availability_pct": (
            100.0 * float(critical_served.sum()) / demand if demand > EPS else NAN
        ),
        "critical_protected_alert_h": protected_alert_h,
        "vulnerable_cooling_curtailed_kwh": vulnerable_kwh,
        "vulnerable_cooling_curtailed_min": vulnerable_min,
        "vulnerable_cooling_circuits_n": float(len(vulnerable)),
        "bess_soc_floor": float(soc.min()) if soc.notna().any() else NAN,
        "bess_soc_floor_alert": (
            float(soc_alert.min()) if soc_alert.notna().any() and len(soc_alert) else NAN
        ),
        "headroom_mean_alert_kva": raw_mean,
        "headroom_applied_mean_alert_kva": applied_mean,
        "headroom_factor_used": factor,
        "actions_n": float(len(actions)),
        "why_records_heat_alert_n": float(
            sum(1 for e in actions if "heat alert:" in str(e.payload.get("why", "")))
        ),
        "insufficient_flex_events_n": float(
            sum(
                1
                for e in run.events
                if e.type == "ESCALATION" and e.payload.get("code") == "INSUFFICIENT_FLEX"
            )
        ),
        "curtailed_kwh_total": _step_hours(ts.curtailed_kw.astype(float)),
        "peak_kva": float(ts.dt_kva.max()) if "dt_kva" in ts.columns else NAN,
    }


def rows(alert_run: RunResult, no_alert_run: RunResult) -> list[dict[str, Any]]:
    """One row per metric: alert value, no-alert value and alert minus no-alert."""
    a, b = summarise(alert_run), summarise(no_alert_run)
    out = []
    for spec in METRIC_ROWS:
        left, right = a[spec.key], b[spec.key]
        delta = left - right
        out.append(
            {
                "metric": spec.key,
                "label": spec.label,
                "unit": spec.unit,
                "alert": left,
                "no_alert": right,
                "delta": delta,
            }
        )
    return out


def _number(value: float, fmt: str) -> str:
    return "n/a" if value is None or (isinstance(value, float) and math.isnan(value)) else format(value, fmt)


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return "" if math.isnan(value) else f"{value:.6g}"
    return str(value)


def render_csv(table: list[dict[str, Any]]) -> str:
    """Deterministic CSV text: metric, label, unit, alert, no_alert and delta."""
    lines = ["metric,label,unit,alert,no_alert,delta"]
    for row in table:
        cells = [row["metric"], row["label"], row["unit"], row["alert"], row["no_alert"], row["delta"]]
        lines.append(",".join(_csv_cell(cell).replace(",", ";") for cell in cells))
    return "\n".join(lines) + "\n"


def _alert_metadata(run: RunResult) -> dict[str, Any]:
    block = run.manifest.get("heat_alert")
    if not isinstance(block, dict) or not block.get("configured"):
        raise ValueError("the alert run has no heat_alert manifest block; run the alert scenario")
    return block


def render_markdown(table: list[dict[str, Any]], alert_run: RunResult, no_alert_run: RunResult) -> str:
    """The generated results page. Prose is fixed template text around computed values."""
    meta = _alert_metadata(alert_run)
    alert_name = str(alert_run.manifest.get("scenario", {}).get("name", PAIR[0]))
    twin_name = str(no_alert_run.manifest.get("scenario", {}).get("name", PAIR[1]))
    dates = ", ".join(str(day) for day in meta.get("dates", []))
    levels = ", ".join(sorted(set(str(v) for v in meta.get("levels", {}).values())))
    values = {row["metric"]: row for row in table}

    def cell(metric: str, column: str, fmt: str) -> str:
        return _number(values[metric][column], fmt)

    lines = [
        "# Heat-resilience mode — generated evidence",
        "",
        "<!-- Generated by `make heat-resilience` from src/dtg/experiments/heat_resilience.py. "
        "Do not edit by hand. -->",
        "",
        f"**{BANNER}**",
        "",
        f"Pair: `{alert_name}` (heat alert configured) against `{twin_name}` (same scenario with the "
        "heat-alert input omitted).",
        f"Manual alert dates: **{dates}**; level(s): **{levels}**.",
        f"Source text recorded in the manifest: *{meta.get('source')}*",
        "",
        "The only intended difference between the pair is the manual heat-alert input and the "
        "cooling-centre load that exists only on alert steps. Days, seed, controller, forecaster, "
        "battery and the event schedule are identical.",
        "",
        "| Metric | Unit | Heat alert | No alert | Δ (alert − no alert) |",
        "|---|---|---:|---:|---:|",
    ]
    for row in table:
        spec = next(s for s in METRIC_ROWS if s.key == row["metric"])
        lines.append(
            f"| {row['label']} | {row['unit']} | {_number(row['alert'], spec.fmt)} | "
            f"{_number(row['no_alert'], spec.fmt)} | {_number(row['delta'], spec.fmt)} |"
        )

    lines += [
        "",
        "## What the mode did",
        "",
        f"- Thermal margin: the applied headroom on alert steps was "
        f"{cell('headroom_applied_mean_alert_kva', 'alert', '.2f')} kVA against a thermal headroom of "
        f"{cell('headroom_mean_alert_kva', 'alert', '.2f')} kVA "
        f"(factor {_number(meta.get('headroom_factor', NAN), '.2f')}).",
        f"- BESS reserve: `heat_resilience.bess_reserve_extra` = "
        f"{_number(meta.get('bess_reserve_extra', NAN), '.2f')} SoC; the run SoC floor was "
        f"{cell('bess_soc_floor', 'alert', '.4f')} with alerts against "
        f"{cell('bess_soc_floor', 'no_alert', '.4f')} without.",
        f"- Vulnerable cooling: {cell('vulnerable_cooling_circuits_n', 'alert', '.0f')} opt-in "
        f"low-income cooling circuits were protected; their curtailed energy was "
        f"{cell('vulnerable_cooling_curtailed_kwh', 'alert', '.3f')} kWh with alerts against "
        f"{cell('vulnerable_cooling_curtailed_kwh', 'no_alert', '.3f')} kWh without.",
        f"- Critical bus: {cell('critical_unserved_kwh', 'alert', '.3f')} kWh unserved with alerts "
        f"against {cell('critical_unserved_kwh', 'no_alert', '.3f')} kWh without; alert hours with the "
        f"critical bus fully protected: {cell('critical_protected_alert_h', 'alert', '.2f')} of "
        f"{cell('heat_alert_hours', 'alert', '.2f')}.",
        f"- Cooling centre: {_number(meta.get('cooling_centre_kw', NAN), '.1f')} kW of extra T0 "
        f"critical-bus load existed on alert days only; peak DT apparent power was "
        f"{cell('peak_kva', 'alert', '.2f')} kVA with alerts against "
        f"{cell('peak_kva', 'no_alert', '.2f')} kVA without.",
        f"- Explainability: {cell('why_records_heat_alert_n', 'alert', '.0f')} why-records name the "
        f"heat alert; {cell('insufficient_flex_events_n', 'alert', '.0f')} INSUFFICIENT_FLEX "
        "escalations were raised with alerts.",
        "",
        "## Interpretation limits",
        "",
        "- This is a synthetic simulator result. The cooling centre ("
        f"{_number(meta.get('cooling_centre_kw', NAN), '.1f')} kW) is a scenario assumption, not a "
        "metered cooling-centre load.",
        "- **No mortality, morbidity or health benefit is claimed or modelled.** The simulator has no "
        "health model; the heat alert is a dispatch input, not an epidemiological intervention.",
        "- Alert dates are a manual input derived from the plan thresholds below, applied to the "
        "committed Lucknow reanalysis; they are not an archived IMD alert bulletin.",
        "- A zero or small difference is a valid result and is not tuned away. Dispatch changes only "
        "where the reduced headroom, the reserve floor or the protected circuits actually bind.",
        "",
        "## Sources for the input design",
        "",
        "- Lucknow City Heat Action Plan 2025 (UPSDMA / Lucknow Municipal Corporation), Table 6 May "
        "thresholds: Yellow 42.00 °C, Orange 43.00 °C, Red 43.90 °C, Extreme Red 44.40 °C. "
        "https://lmc.up.nic.in/pdf/LucknowCityHeatActionPlan_New.pdf (accessed 2026-10-22).",
        "- NDMA, *Guidelines for Cooling Centers*: cooling centres should have continuous electricity "
        "supply and provisions for backups. "
        "https://ndma.gov.in/sites/default/files/PDF/Guidelines/Cooling_Centre_Guidelines.pdf "
        "(accessed 2026-10-22).",
        "",
        "See `docs/heat-resilience.md` for the input schema, the mode and its safety rationale.",
        "",
    ]
    return "\n".join(lines)


def build(alert_run: RunResult, no_alert_run: RunResult) -> tuple[str, str, dict[str, Any]]:
    """Return ``(markdown, csv, manifest)`` for the pair. No files are written."""
    table = rows(alert_run, no_alert_run)
    markdown, csv_text = render_markdown(table, alert_run, no_alert_run), render_csv(table)
    alert_meta = _alert_metadata(alert_run)
    outputs = {
        "heat_resilience.md": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
        "heat_resilience.csv": hashlib.sha256(csv_text.encode("utf-8")).hexdigest(),
    }
    manifest = {
        "generator": "dtg.experiments.heat_resilience",
        "synthetic": True,
        "no_mortality_claim": True,
        "pair": {"alert": PAIR[0], "no_alert": PAIR[1]},
        "alert_input": alert_meta,
        "seed": alert_run.manifest.get("seed"),
        "config_sha256": alert_run.manifest.get("config_sha256"),
        "twin_config_sha256": no_alert_run.manifest.get("config_sha256"),
        "git_sha": alert_run.manifest.get("git_sha"),
        "git_dirty": alert_run.manifest.get("git_dirty"),
        "n_steps": {
            "alert": int(alert_run.manifest.get("n_steps", len(alert_run.timeseries))),
            "no_alert": int(no_alert_run.manifest.get("n_steps", len(no_alert_run.timeseries))),
        },
        "python": platform.python_version(),
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "outputs": outputs,
    }
    return markdown, csv_text, manifest


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo_root(), text=True).strip()


def _load_scenario(name: str) -> dict[str, Any]:
    return yaml.safe_load((repo_root() / "scenarios" / f"{name}.yaml").read_text(encoding="utf-8"))


def _strip_pair_keys(spec: dict[str, Any]) -> dict[str, Any]:
    """The comparable part of a scenario: mode input removed so the twin must only differ there."""
    stripped = copy.deepcopy(spec)
    for key in ("name", "description", "heat_alert", "heat_alert_file"):
        stripped.pop(key, None)
    overrides = dict(stripped.get("overrides", {}))
    for key in list(overrides):
        if key in TWIN_OVERRIDE_KEYS:
            overrides.pop(key)
    if overrides:
        stripped["overrides"] = overrides
    else:
        stripped.pop("overrides", None)
    return stripped


def validate_pair(alert_spec: dict[str, Any], no_alert_spec: dict[str, Any]) -> None:
    """Raise ValueError unless the twin differs only in the heat-alert input and its name/description."""
    left, right = _strip_pair_keys(alert_spec), _strip_pair_keys(no_alert_spec)
    if left != right:
        raise ValueError(
            "the heat-resilience pair differs outside the heat-alert input/name/description; "
            "the comparison would not be a twin"
        )


def run_pair() -> tuple[RunResult, RunResult, dict[str, Any], dict[str, Any]]:
    alert_spec, no_alert_spec = _load_scenario(PAIR[0]), _load_scenario(PAIR[1])
    validate_pair(alert_spec, no_alert_spec)
    alert_run = run_scenario(copy.deepcopy(alert_spec), write=False)
    no_alert_run = run_scenario(copy.deepcopy(no_alert_spec), write=False)
    return alert_run, no_alert_run, alert_spec, no_alert_spec


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", help="output directory (default: results/)")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    alert_run, no_alert_run, _, _ = run_pair()
    markdown, csv_text, manifest = build(alert_run, no_alert_run)
    out = Path(args.out) if args.out else repo_root() / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / "heat_resilience.md").write_text(markdown, encoding="utf-8")
    (out / "heat_resilience.csv").write_text(csv_text, encoding="utf-8")
    manifest = {
        **manifest,
        # This CLI has just simulated the pair; build()/old run objects are never relabelled.
        "results_version": RESULTS_VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_sha": _git("rev-parse", "HEAD"),
        "git_dirty": bool(_git("status", "--porcelain", "--", ".", ":!results").strip()),
        "runtime_s": {
            name: round(run.manifest.get("runtime_s", 0.0), 3)
            for name, run in (
                ("alert", alert_run),
                ("no_alert", no_alert_run),
            )
        },
        "total_runtime_s": round(time.perf_counter() - started, 3),
    }
    manifest_text = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    (out / "heat_resilience_manifest.json").write_text(manifest_text, encoding="utf-8")
    print(f"wrote {out} ({manifest['total_runtime_s']} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
