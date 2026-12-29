"""Participation and loading sweeps (#60): opt-in curves and the "don't deploy here" case.

``make sweep`` writes four files to ``results/``:

* ``participation_sweep.csv``: one row per cell (group x scenario x controller) with every metric of
  :data:`dtg.experiments.metrics.METRICS` and the paired ``no_control`` deltas of the same scenario.
  Empty cells are NaN. No timestamps, runtimes or hostnames.
* ``participation_sweep.md``: generated from the CSV text only (:func:`render_markdown`) plus the rule
  below, so the table and the text can never disagree.
* ``participation_sweep.png``: two panels, the participation curve and the loading sweep (matplotlib).
* ``participation_sweep_manifest.json``: git state, per-cell spec and resolved-config hashes, seed,
  controller params, per-cell runtime, the metric-metadata hash and output hashes. Runtimes live here
  and nowhere in the committed CSV/Markdown/PNG.

The participation group runs ``participation_20``, ``participation_40`` and ``participation_60`` with
``no_control`` and ``dt_guardian``. A second participation axis derives the same three YAMLs but takes
the ``overloaded_1p5`` days and overrides, so the opt-in share is measured where the thermal constraint
binds rather than on the design-hot case where time-flexible EV/pump shifting already covers the peak.
The loading group runs DT-LIGHT (``lightly_loaded``), the design-hot reference (``hot_evening``) and the
overloaded case (``overloaded_1p5``), again with both controllers. Every cell keeps the scenario's own
forecaster; only the controller changes. The three loading cells are put on the same three hottest
contiguous days (``LOADING_DAYS``) so that loading, not the weather window, is the axis that changes.
The committed ``lightly_loaded`` YAML uses the older design-hot sample; the override is deliberate and
is visible in the per-cell spec hash. Each cell also records how many opt-in circuits existed and how
many were actually curtailed, so the Markdown can say whether the marginal circuits were used.

The loading recommendation is computed, never hand-written, by :func:`recommendation` with constants
that were fixed before the sweep ran:

* ``DEPLOY_MIN_PEAK_REDUCTION_PCT``: peak kVA reduction of at least 5 % against the paired ``no_control``
  run, and
* ``DEPLOY_MIN_HOT_SPOT_REDUCTION_C``: max hot-spot reduction of at least 2 degC, or a normal-criterion
  breach that the controller avoids (baseline minutes over the criterion > 0 and run minutes == 0).

Both conditions are required. If neither principal condition is met the case is "do not deploy"; if
exactly one is met it is "conditional". These are materiality floors, not fitted parameters: they were
chosen from the issue's deploy/don't-deploy language before any result was seen and are not tuned
afterwards. Whether 5 % / 2 degC is the right commercial floor is a team decision (#68).

All loads and forecast errors are SYNTHETIC: these are simulation results, not field measurements.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import multiprocessing as mp
import os
import platform
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dtg.config import repo_root
from dtg.config import value as config_value
from dtg.experiments import headline as H
from dtg.experiments import metrics as M
from dtg.experiments._common import THREAD_ENV, count_fallback_events
from dtg.experiments._common import csv_text as _csv
from dtg.experiments._common import text_sha256 as _text_sha256
from dtg.experiments.version import RESULTS_VERSION
from dtg.simulator.run import run_scenario

GROUPS = ("participation", "participation_stressed", "loading")
PARTICIPATION_SCENARIOS = ("participation_20", "participation_40", "participation_60")
PARTICIPATION_PCT = {"participation_20": 20.0, "participation_40": 40.0, "participation_60": 60.0}
STRESSED_SCENARIOS = tuple(f"{name}_stressed" for name in PARTICIPATION_SCENARIOS)
STRESSED_SOURCE_SCENARIO = "overloaded_1p5"
PARTICIPATION_GROUPS = ("participation", "participation_stressed")
GROUP_LABELS = {"participation": "design-hot", "participation_stressed": "stressed"}
LOADING_SCENARIOS = ("lightly_loaded", "hot_evening", "overloaded_1p5")
LOADING_LABELS = {
    "lightly_loaded": "DT-LIGHT",
    "hot_evening": "DT-REF design-hot",
    "overloaded_1p5": "overloaded (1.5 pu reference)",
}
LOADING_DAYS = {"pick": "hottest_contiguous", "n": 3}
CONTROLLERS = ("no_control", "dt_guardian")

# Materiality floors for the loading recommendation. Fixed before the sweep; see the module docstring.
DEPLOY_MIN_PEAK_REDUCTION_PCT = 5.0
DEPLOY_MIN_HOT_SPOT_REDUCTION_C = 2.0
DEPLOY = "deploy"
CONDITIONAL = "conditional (site-specific)"
NO_DEPLOY = "do not deploy"
UNAVAILABLE = "unavailable"

CSV_NAME = "participation_sweep.csv"
MD_NAME = "participation_sweep.md"
PNG_NAME = "participation_sweep.png"
MANIFEST_NAME = "participation_sweep_manifest.json"
CELL_COLUMNS = (
    "group",
    "scenario",
    "label",
    "participation_pct",
    "controller",
    "forecaster",
    "bess_kwh",
    "bess_topology",
    "recommendation",
    "solver_fallback_greedy_steps",
    "opt_in_circuits_n",
    "opt_in_curtailed_circuits_n",
    "opt_in_curtailed_kwh",
)
DELTA_KEYS = tuple(
    key
    for metric_key, metric in M.METRICS.items()
    if metric.family != "reason"
    for key in (f"{metric_key}_delta", f"{metric_key}_pct")
) + ("peak_import_reduction_kw",)


@dataclass(frozen=True)
class Cell:
    """One sweep cell: its group, scenario, optional opt-in share, controller and full run spec."""

    group: str
    scenario: str
    label: str
    participation_pct: float | None
    controller: str
    spec: dict[str, Any]


# ---------------------------------------------------------------------------- grid


def participation_pct(name: str) -> float | None:
    """Opt-in share for a participation cell, including the ``_stressed`` derived variant."""
    return PARTICIPATION_PCT.get(name.removesuffix("_stressed"))


def scenario_spec(name: str, group: str) -> tuple[str, dict[str, Any]]:
    """Scenario YAML for one cell.

    Loading cells move onto the shared ``LOADING_DAYS`` window. Stressed participation cells derive from
    the same 20/40/60 % YAML but take the overloaded reference's days and overrides, so the only change
    against the design-hot participation axis is the loading stress.
    """
    if group == "participation_stressed":
        source = name.removesuffix("_stressed")
        _, spec = H.scenario_spec(source, fast=False)
        _, stress = H.scenario_spec(STRESSED_SOURCE_SCENARIO, fast=False)
        spec["days"] = dict(stress["days"])
        overrides = dict(spec.get("overrides", {}))
        overrides.update(stress.get("overrides", {}))
        spec["overrides"] = overrides
        spec["name"] = name
        pct = PARTICIPATION_PCT.get(source)
        spec["description"] = f"{pct:.0f}% opt-in on the overloaded reference stress."
        return name, spec
    label, spec = H.scenario_spec(name, fast=False)
    if group == "loading" and name in LOADING_SCENARIOS:
        spec["days"] = dict(LOADING_DAYS)
    return label, spec


def build_cells(
    *,
    participation: tuple[str, ...] = PARTICIPATION_SCENARIOS,
    stressed: tuple[str, ...] = STRESSED_SCENARIOS,
    loading: tuple[str, ...] = LOADING_SCENARIOS,
    controllers: tuple[str, ...] = CONTROLLERS,
) -> list[Cell]:
    """Group-major, scenario-minor, controller-minor cells: the canonical order of every table."""
    cells: list[Cell] = []
    for group, names in (
        ("participation", participation),
        ("participation_stressed", stressed),
        ("loading", loading),
    ):
        for name in names:
            label, scenario = scenario_spec(name, group)
            for controller in controllers:
                cells.append(
                    Cell(
                        group=group,
                        scenario=name,
                        label=label,
                        participation_pct=participation_pct(name),
                        controller=controller,
                        # The sweep keeps each scenario's own forecaster (results-v1 behaviour, #60).
                        spec=H.cell_spec(scenario, controller, "scenario"),
                    )
                )
    return cells


def run_cell(cell: Cell) -> dict[str, Any]:
    """Run one cell in this process and return only metrics and audit fields (no run objects)."""
    started = time.perf_counter()
    result = run_scenario(cell.spec, write=False)
    status = result.timeseries["solver_status"].astype(str).value_counts()
    bess = float(cell.spec.get("bess_kwh", 0))
    circuits = result.load_tables.get("curtailment_by_load")
    if circuits is None or circuits.empty:
        opt_in_circuits, opt_in_curtailed, opt_in_kwh = 0, 0, 0.0
    else:
        opt_in_circuits = int(len(circuits))
        opt_in_curtailed = int((circuits.curtailed_kwh > 0).sum())
        opt_in_kwh = float(circuits.curtailed_kwh.sum())
    return {
        "group": cell.group,
        "scenario": cell.scenario,
        "label": cell.label,
        "participation_pct": cell.participation_pct,
        "controller": cell.controller,
        "forecaster": cell.spec["forecaster"]["name"],
        "bess_kwh": bess,
        "bess_topology": (
            str(config_value(result.manifest["resolved_config"], "bess.topology")) if bess > 0 else "none"
        ),
        "controller_params": dict(cell.spec["controller"].get("params") or {}),
        "opt_in_circuits_n": opt_in_circuits,
        "opt_in_curtailed_circuits_n": opt_in_curtailed,
        "opt_in_curtailed_kwh": opt_in_kwh,
        "metrics": M.compute(result),
        "spec_sha256": H.spec_sha256(cell.spec),
        "seed": int(cell.spec.get("seed", 20261207)),
        "config_sha256": result.manifest["config_sha256"],
        "n_steps": int(result.manifest["n_steps"]),
        "solver_status_counts": {str(k): int(v) for k, v in sorted(status.items())},
        "solver_fallback_greedy_steps": int(status.get("fallback_greedy", 0)),
        "optimiser_fallback_events_n": count_fallback_events(result.events),
        "runtime_s": time.perf_counter() - started,
    }


def execution_order(cells: list[Cell]) -> list[int]:
    """Submit the known-slow ``dt_guardian`` cells first, but return indices for canonical output order.

    The overloaded loading cell is the longest single run; starting it late would leave one worker busy
    long after the rest of the pool is idle. The order is a scheduling hint only: every cell still runs
    in its own process and the results are reordered back to ``cells`` order before anything is written.
    """
    loading_rank = {"overloaded_1p5": 0, "hot_evening": 1, "lightly_loaded": 2}

    def priority(cell: Cell) -> tuple[int, int]:
        if cell.controller != "dt_guardian":
            return (3, 0)
        if cell.group == "loading":
            return (0, loading_rank.get(cell.scenario, len(loading_rank)))
        if cell.group == "participation_stressed":
            return (1, 0)
        if cell.group == "participation":
            return (2, 0)
        return (3, 0)

    return sorted(range(len(cells)), key=lambda index: (priority(cells[index]), index))


def run_grid(cells: list[Cell], workers: int) -> list[dict[str, Any]]:
    """Run every cell in a spawned process pool and return results in ``cells`` order.

    ``ProcessPoolExecutor.map`` keeps the submission order; :func:`execution_order` only changes
    submission, and the results are put back in canonical order. Every worker gets single-threaded
    BLAS/OpenMP and ``PYTHONHASHSEED=0`` so floating-point reduction order and set iteration do not
    depend on which process runs a cell.
    """
    if workers < 1:
        raise ValueError("workers must be at least 1")
    for var in THREAD_ENV:
        os.environ[var] = "1"
    os.environ["PYTHONHASHSEED"] = "0"
    order = execution_order(cells)
    with ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn")) as pool:
        scheduled = list(pool.map(run_cell, [cells[index] for index in order], chunksize=1))
    results: list[dict[str, Any] | None] = [None] * len(cells)
    for index, result in zip(order, scheduled, strict=True):
        results[index] = result
    if any(result is None for result in results):
        raise RuntimeError("process pool returned fewer results than cells")
    return [result for result in results if result is not None]


# ---------------------------------------------------------------------------- recommendation rule


def peak_reduction_pct(metrics: dict[str, Any], baseline: dict[str, Any]) -> float:
    """100 x (baseline peak kVA - run peak kVA) / baseline peak kVA; NaN when undefined."""
    base, run = float(baseline["peak_kva"]), float(metrics["peak_kva"])
    if not (math.isfinite(base) and math.isfinite(run) and base > 0):
        return math.nan
    return 100.0 * (base - run) / base


def hot_spot_reduction_c(metrics: dict[str, Any], baseline: dict[str, Any]) -> float:
    """Baseline max hot-spot minus run max hot-spot in degC; NaN when either is undefined."""
    base, run = float(baseline["max_hot_spot_c"]), float(metrics["max_hot_spot_c"])
    if not (math.isfinite(base) and math.isfinite(run)):
        return math.nan
    return base - run


def criterion_breach_avoided(metrics: dict[str, Any], baseline: dict[str, Any]) -> bool:
    """True when ``no_control`` breached the normal criterion and the controller did not."""
    base = float(baseline["minutes_over_normal_criterion_min"])
    run = float(metrics["minutes_over_normal_criterion_min"])
    if not (math.isfinite(base) and math.isfinite(run)):
        return False
    return base > 0 and run == 0


def recommendation(metrics: dict[str, Any], baseline: dict[str, Any]) -> str:
    """Apply the fixed loading rule: both principal conditions, one, or neither."""
    peak_pct = peak_reduction_pct(metrics, baseline)
    hot_drop = hot_spot_reduction_c(metrics, baseline)
    if not (math.isfinite(peak_pct) and math.isfinite(hot_drop)):
        return UNAVAILABLE
    peak_ok = peak_pct >= DEPLOY_MIN_PEAK_REDUCTION_PCT
    thermal_ok = hot_drop >= DEPLOY_MIN_HOT_SPOT_REDUCTION_C or criterion_breach_avoided(metrics, baseline)
    if peak_ok and thermal_ok:
        return DEPLOY
    if not peak_ok and not thermal_ok:
        return NO_DEPLOY
    return CONDITIONAL


def recommendation_detail(metrics: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    """Rule inputs and outcome for one loading cell, all JSON-native."""
    return {
        "recommendation": recommendation(metrics, baseline),
        "peak_reduction_pct": peak_reduction_pct(metrics, baseline),
        "hot_spot_reduction_c": hot_spot_reduction_c(metrics, baseline),
        "criterion_breach_avoided": criterion_breach_avoided(metrics, baseline),
        "baseline_minutes_over_criterion": float(baseline["minutes_over_normal_criterion_min"]),
        "run_minutes_over_criterion": float(metrics["minutes_over_normal_criterion_min"]),
    }


def annotate_results(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add paired ``no_control`` deltas and the loading recommendation to every result row."""
    baselines = {r["scenario"]: r["metrics"] for r in results if r["controller"] == "no_control"}
    missing = sorted({r["scenario"] for r in results} - set(baselines))
    if missing:
        raise ValueError(f"no no_control baseline for scenarios {missing}")
    for result in results:
        baseline = baselines[result["scenario"]]
        detail = recommendation_detail(result["metrics"], baseline)
        result["delta"] = M.compare_values(result["metrics"], baseline)
        result["recommendation"] = (
            detail["recommendation"]
            if result["group"] == "loading" and result["controller"] == "dt_guardian"
            else ""
        )
        result["recommendation_detail"] = detail
    return results


# ---------------------------------------------------------------------------- CSV and Markdown


def sweep_csv(results: list[dict[str, Any]]) -> str:
    """``participation_sweep.csv``: cell metadata, every metric and every paired no-control delta."""
    header = [*CELL_COLUMNS, *M.METRICS, *DELTA_KEYS]
    rows = [
        [
            result["group"],
            result["scenario"],
            result["label"],
            result["participation_pct"],
            result["controller"],
            result["forecaster"],
            result["bess_kwh"],
            result["bess_topology"],
            result["recommendation"],
            result["solver_fallback_greedy_steps"],
            result["opt_in_circuits_n"],
            result["opt_in_curtailed_circuits_n"],
            result["opt_in_curtailed_kwh"],
            *(result["metrics"][key] for key in M.METRICS),
            *(result["delta"][key] for key in DELTA_KEYS),
        ]
        for result in results
    ]
    return _csv(header, rows)


def _number(text: str | None) -> float:
    return math.nan if text in ("", None) else float(text)


def _format(value: str | float, fmt: str) -> str:
    number = _number(value) if isinstance(value, str) else float(value)
    return "n/a" if not math.isfinite(number) else format(number, fmt)


def _reduction(row: dict[str, str], key: str) -> float:
    value = _number(row[key])
    return -value if math.isfinite(value) else math.nan


def load_results(out_dir: Path) -> list[dict[str, Any]]:
    """Rebuild result rows from an existing CSV + manifest (the ``--rerender`` path, no simulation).

    The CSV carries the metrics and deltas; the manifest carries the audit fields (hashes, seed,
    controller params, solver statuses, runtime) that do not belong in the tables.
    """
    out_dir = Path(out_dir)
    rows = list(csv.DictReader((out_dir / CSV_NAME).open(encoding="utf-8")))
    manifest = json.loads((out_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
    cells = {(c["group"], c["scenario"], c["controller"]): c for c in manifest.get("cells", [])}
    results: list[dict[str, Any]] = []
    for row in rows:
        key = (row["group"], row["scenario"], row["controller"])
        cell = cells.get(key)
        if cell is None:
            raise ValueError(f"manifest has no cell for {key}")
        metrics = {
            metric_key: (row[metric_key] if metric.family == "reason" else _number(row[metric_key]))
            for metric_key, metric in M.METRICS.items()
        }
        fallback = row.get("solver_fallback_greedy_steps", "")
        results.append(
            {
                "group": row["group"],
                "scenario": row["scenario"],
                "label": row["label"],
                "participation_pct": (
                    _number(row["participation_pct"]) if row["participation_pct"] else None
                ),
                "controller": row["controller"],
                "forecaster": row["forecaster"],
                "bess_kwh": _number(row["bess_kwh"]),
                "bess_topology": row["bess_topology"],
                "controller_params": dict(cell.get("controller_params", {})),
                "solver_fallback_greedy_steps": (
                    int(float(fallback))
                    if fallback not in ("", None)
                    else int(
                        cell.get(
                            "solver_fallback_greedy_steps",
                            cell.get("solver_status_counts", {}).get("fallback_greedy", 0),
                        )
                    )
                ),
                "opt_in_circuits_n": int(float(row["opt_in_circuits_n"])),
                "opt_in_curtailed_circuits_n": int(float(row["opt_in_curtailed_circuits_n"])),
                "opt_in_curtailed_kwh": _number(row["opt_in_curtailed_kwh"]),
                "metrics": metrics,
                "delta": {delta_key: _number(row[delta_key]) for delta_key in DELTA_KEYS},
                "spec_sha256": cell["spec_sha256"],
                "seed": int(cell["seed"]),
                "config_sha256": cell["config_sha256"],
                "n_steps": int(cell["n_steps"]),
                "solver_status_counts": dict(cell.get("solver_status_counts", {})),
                "optimiser_fallback_events_n": int(cell.get("optimiser_fallback_events_n", 0)),
                "runtime_s": float(cell.get("runtime_s", 0.0)),
                "recommendation": row["recommendation"],
            }
        )
    return annotate_results(results)


RULE_TEXT = (
    f"Deploy if the controller reduces peak kVA by at least {DEPLOY_MIN_PEAK_REDUCTION_PCT:.1f} % "
    f"**and** either reduces max hot-spot by at least {DEPLOY_MIN_HOT_SPOT_REDUCTION_C:.1f} degC or "
    "avoids a normal-criterion breach (no_control minutes over the criterion > 0 and DT Guardian 0). "
    f"Do not deploy when both principal benefits are below those floors. Anything else is "
    f"**{CONDITIONAL}**."
)


def _curve_lines(rows: list[dict[str, str]]) -> list[str]:
    """Generated reading of the participation tables: flat/saturating vs binding, from CSV fields only."""
    lines: list[str] = []
    for group in PARTICIPATION_GROUPS:
        group_rows = [row for row in rows if row["group"] == group]
        controlled = sorted(
            (row for row in group_rows if row["controller"] == "dt_guardian"),
            key=lambda row: _number(row["participation_pct"]),
        )
        if not controlled:
            continue
        label = GROUP_LABELS[group]
        pcts = [_number(row["participation_pct"]) for row in controlled]
        peaks = [_number(row["peak_kva"]) for row in controlled]
        hots = [_number(row["max_hot_spot_c"]) for row in controlled]
        curt = [_number(row["opt_in_curtailed_kwh"]) for row in controlled]
        circuits = [_number(row["opt_in_circuits_n"]) for row in controlled]
        baselines = sorted(
            (row for row in group_rows if row["controller"] == "no_control"),
            key=lambda row: _number(row["participation_pct"]),
        )
        base_peaks = [_number(row["peak_kva"]) for row in baselines]
        base_peak_by_pct = {_number(row["participation_pct"]): _number(row["peak_kva"]) for row in baselines}
        pcts_text = "/".join(f"{pct:.0f}" for pct in pcts)
        flat = len(controlled) > 1 and all(
            math.isclose(peaks[0], peak, rel_tol=1e-6, abs_tol=1e-9)
            and math.isclose(hots[0], hot, rel_tol=1e-6, abs_tol=1e-9)
            for peak, hot in zip(peaks[1:], hots[1:], strict=True)
        )
        if len(controlled) == 1:
            text = f"- **{label}**: only one participation level is present; no curve inference."
        elif flat:
            text = (
                f"- **{label} is flat across {pcts_text} % opt-in**: peak {peaks[0]:.2f} kVA and "
                f"max hot-spot {hots[0]:.2f} degC in every row; opt-in AC curtailment {curt[0]:.2f} kWh "
                f"across {circuits[0]:.0f} circuits."
            )
            if all(value <= 1e-9 for value in curt):
                text += (
                    " The controller never calls on the marginal opt-in AC circuits, so adding them does "
                    "not change the dispatch."
                )
                if group == "participation":
                    text += " The design-hot case saturates at 20 %."
            else:
                text += (
                    " The marginal circuits are curtailed, but the thermal and peak results are unchanged."
                )
        else:
            text = (
                f"- **{label} changes with opt-in share**: peak {peaks[0]:.2f} kVA at {pcts[0]:.0f} % vs "
                f"{peaks[-1]:.2f} kVA at {pcts[-1]:.0f} %; max hot-spot {hots[0]:.2f} vs {hots[-1]:.2f} "
                f"degC; opt-in AC curtailment {curt[0]:.2f} vs {curt[-1]:.2f} kWh "
                f"({circuits[0]:.0f} vs {circuits[-1]:.0f} circuits)."
            )
            reductions = []
            for row in controlled:
                pct = _number(row["participation_pct"])
                base = base_peak_by_pct.get(pct)
                peak = _number(row["peak_kva"])
                reductions.append(
                    100.0 * (base - peak) / base
                    if base is not None and math.isfinite(base) and base > 0 and math.isfinite(peak)
                    else math.nan
                )
            if all(math.isfinite(value) for value in reductions):
                best = max(range(len(reductions)), key=reductions.__getitem__)
                if best != len(reductions) - 1 and reductions[best] > reductions[-1] + 1e-9:
                    text += (
                        f" **Non-monotonic**: the best peak reduction is at {pcts[best]:.0f} % "
                        f"({reductions[best]:.2f} %), not at {pcts[-1]:.0f} % "
                        f"({reductions[-1]:.2f} %). Adding opt-in circuits changes which dispatch the "
                        "objective chooses "
                        f"(curtailed opt-in energy {curt[0]:.2f} -> {curt[-1]:.2f} kWh) and does not "
                        "improve the peak. The objective has no explicit peak-shaving term; this is a "
                        "finding for the objective review (#99/#68), not a sweep artefact."
                    )
            fallback = [_number(row.get("solver_fallback_greedy_steps", "")) for row in controlled]
            if any(value > 0 for value in fallback):
                fallback_text = "/".join(f"{value:.0f}" for value in fallback)
                text += (
                    f" Solver fallback-greedy steps: {fallback_text}; the rows fall back at different "
                    "rates, so this is not a clean participation effect."
                )
        if len(base_peaks) > 1 and all(
            math.isclose(base_peaks[0], peak, rel_tol=1e-6, abs_tol=1e-9) for peak in base_peaks[1:]
        ):
            text += (
                f" No-control peak is identical across the levels ({base_peaks[0]:.2f} kVA), because "
                "opt-in changes controllability, not BAU demand."
            )
        lines.append(text)
    return lines


def render_markdown(csv_text: str) -> str:
    """``participation_sweep.md`` from the text of the CSV only, so the page always matches the data."""
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    by_group: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        by_group.setdefault(row["group"], []).append(row)
    lines = [
        "# Participation and loading sweep",
        "",
        "<!-- Generated by `make sweep` from results/participation_sweep.csv "
        "(src/dtg/experiments/sweep.py). Do not edit by hand. -->",
        "",
        "**SYNTHETIC loads and forecast errors: simulation results, not field measurements.**",
        "Each controller runs with the scenario's own forecaster; only the controller changes. "
        "Peak/hot-spot changes are against the paired `no_control` run of the same scenario.",
        "Runtimes are in `results/participation_sweep_manifest.json` and are deliberately not written "
        "into this page, the CSV or the figure.",
        "",
        "## Recommendation rule (declared before the run)",
        "",
        "Let `dPeak% = 100 x (no_control peak kVA - dt_guardian peak kVA) / no_control peak kVA` and "
        "`dT = no_control max hot-spot - dt_guardian max hot-spot` (degC).",
        "",
        f"- **deploy** when `dPeak% >= {DEPLOY_MIN_PEAK_REDUCTION_PCT:.1f}` and "
        f"(`dT >= {DEPLOY_MIN_HOT_SPOT_REDUCTION_C:.1f}` or a criterion breach is avoided).",
        "- **do not deploy** when both principal benefits are below those thresholds.",
        f"- **{CONDITIONAL}** otherwise.",
        "",
        RULE_TEXT,
        "",
        "The thresholds are constants in `src/dtg/experiments/sweep.py`; they were fixed before the "
        "sweep ran and were not tuned to these results. The recommendation is computed from the CSV, "
        "not hand-written.",
        "",
    ]

    participation = [row for group in PARTICIPATION_GROUPS for row in by_group.get(group, [])]
    lines += [
        "## Participation curve",
        "",
        "20/40/60 % opt-in on two windows: the design-hot sample and the overloaded reference stress "
        f"(`{STRESSED_SOURCE_SCENARIO}` days and overrides). The design-hot axis is the flat, saturated "
        "case; the stressed axis is where the marginal opt-in circuits can bind. The no-control rows do "
        "not change with opt-in share because opt-in adds controllable endpoints, not BAU demand.",
        "",
        "| Window | Opt-in | Controller | Forecaster | Peak kVA | Peak pu | Peak reduction % | Max "
        "hot-spot degC | Hot-spot reduction degC | Fallback-greedy steps | Opt-in circuits "
        "(curtailed/total) | Opt-in curtailed kWh | Curtailed kWh | EV completion % | EV completion pp | "
        "ToD cost INR | ToD cost delta INR | Verified flex kWh |",
        "|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in participation:
        cells = [
            GROUP_LABELS.get(row["group"], row["group"]),
            f"{_number(row['participation_pct']):.0f} %",
            row["controller"],
            row["forecaster"],
            _format(row["peak_kva"], ".1f"),
            _format(row["peak_pu"], ".3f"),
            _format(_reduction(row, "peak_kva_pct"), ".2f"),
            _format(row["max_hot_spot_c"], ".1f"),
            _format(_reduction(row, "max_hot_spot_c_delta"), ".2f"),
            _format(row.get("solver_fallback_greedy_steps", ""), ".0f"),
            f"{_format(row['opt_in_curtailed_circuits_n'], '.0f')}/"
            f"{_format(row['opt_in_circuits_n'], '.0f')}",
            _format(row["opt_in_curtailed_kwh"], ".2f"),
            _format(row["curtailed_kwh"], ".2f"),
            _format(row["ev_completion_pct"], ".1f"),
            _format(row["ev_completion_pct_delta"], ".1f"),
            _format(row["tod_energy_cost_inr"], ".0f"),
            _format(row["tod_energy_cost_inr_delta"], ".0f"),
            _format(row["verified_flex_kwh"], ".1f"),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")

    curve = _curve_lines(participation)
    if curve:
        lines += ["### What the curve shows", "", *curve, ""]
    ev_missing = [row for row in participation if not math.isfinite(_number(row["ev_completion_pct"]))]
    if ev_missing:
        reasons = sorted({row["ev_reason"] for row in ev_missing if row["ev_reason"]})
        reason_text = "; ".join(f"`{reason}`" for reason in reasons)
        lines += [
            "EV completion is `n/a` where the metric is undefined; the CSV's `ev_reason` says why"
            + (f" (here: {reason_text})" if reason_text else "")
            + ". This is the committed eligibility convention, not a missing measurement.",
            "",
        ]

    loading = by_group.get("loading", [])
    lines += [
        "## Loading sweep",
        "",
        "DT-LIGHT, the design-hot DT-REF and the overloaded case on the same three hottest contiguous "
        'days. This is the "don\'t deploy here" axis.',
        "",
        "| Loading case | Scenario | Controller | Peak kVA | Peak pu | Peak reduction % | Max hot-spot "
        "degC | Hot-spot reduction degC | Over criterion min | Loss of life h | Curtailed kWh | EV "
        "completion % | ToD cost INR | Verified flex kWh | Recommendation |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in loading:
        cells = [
            LOADING_LABELS.get(row["scenario"], row["scenario"]),
            row["scenario"],
            row["controller"],
            _format(row["peak_kva"], ".1f"),
            _format(row["peak_pu"], ".3f"),
            _format(_reduction(row, "peak_kva_pct"), ".2f"),
            _format(row["max_hot_spot_c"], ".1f"),
            _format(_reduction(row, "max_hot_spot_c_delta"), ".2f"),
            _format(row["minutes_over_normal_criterion_min"], ".0f"),
            _format(row["loss_of_life_h"], ".4f"),
            _format(row["curtailed_kwh"], ".1f"),
            _format(row["ev_completion_pct"], ".1f"),
            _format(row["tod_energy_cost_inr"], ".0f"),
            _format(row["verified_flex_kwh"], ".1f"),
            row["recommendation"] or "baseline",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")

    dt_rows = {row["scenario"]: row for row in loading if row["controller"] == "dt_guardian"}
    base_rows = {row["scenario"]: row for row in loading if row["controller"] == "no_control"}
    lines += [
        "## Recommendation by loading case",
        "",
        "Generated from the same CSV columns (no hand-written conclusion).",
        "",
    ]
    for scenario in LOADING_SCENARIOS:
        dt_row, base_row = dt_rows.get(scenario), base_rows.get(scenario)
        if dt_row is None or base_row is None:
            continue
        peak_pct = _reduction(dt_row, "peak_kva_pct")
        hot_drop = _reduction(dt_row, "max_hot_spot_c_delta")
        avoided = (
            _number(dt_row["minutes_over_normal_criterion_min"]) == 0
            and _number(base_row["minutes_over_normal_criterion_min"]) > 0
        )
        lines.append(
            f"- **{LOADING_LABELS.get(scenario, scenario)}** (`{scenario}`, no-control peak "
            f"{_format(base_row['peak_pu'], '.3f')} pu): **{dt_row['recommendation']}** - peak reduction "
            f"{_format(peak_pct, '.2f')} % (floor {DEPLOY_MIN_PEAK_REDUCTION_PCT:.1f} %), hot-spot "
            f"reduction {_format(hot_drop, '.2f')} degC (floor "
            f"{DEPLOY_MIN_HOT_SPOT_REDUCTION_C:.1f} degC), criterion breach avoided: "
            f"{'yes' if avoided else 'no'} "
            f"({_format(base_row['minutes_over_normal_criterion_min'], '.0f')} -> "
            f"{_format(dt_row['minutes_over_normal_criterion_min'], '.0f')} min)."
        )
    lines += [
        "",
        "## Paired deltas vs no control",
        "",
        "Negative ToD cost is a saving; negative EV completion or positive curtailment is a loss. "
        "`n/a` means the baseline was zero or the metric is undefined for that run.",
        "",
        "| Loading case | Peak kVA % | Hot-spot degC | ToD cost INR | ToD cost % | EV completion pp | "
        "Curtailed kWh | Verified flex kWh |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in loading:
        if row["controller"] != "dt_guardian":
            continue
        cells = [
            LOADING_LABELS.get(row["scenario"], row["scenario"]),
            _format(_reduction(row, "peak_kva_pct"), ".2f"),
            _format(_reduction(row, "max_hot_spot_c_delta"), ".2f"),
            _format(row["tod_energy_cost_inr_delta"], ".0f"),
            _format(row["tod_energy_cost_inr_pct"], ".2f"),
            _format(row["ev_completion_pct_delta"], ".1f"),
            _format(row["curtailed_kwh_delta"], ".1f"),
            _format(row["verified_flex_kwh_delta"], ".1f"),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------- figure


def plot_sweep(results: list[dict[str, Any]], path: Path) -> None:
    """Two panels: the participation curve and the loading sweep. Synthetic banner included."""
    cache = Path(tempfile.gettempdir()) / "dtg-matplotlib"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (ax_p, ax_l) = plt.subplots(1, 2, figsize=(12.0, 4.8))
    series = (
        ("participation", "no_control", "#7f7f7f", "Design-hot no control", "--"),
        ("participation", "dt_guardian", "#1f6fb2", "Design-hot DT Guardian", "-"),
        ("participation_stressed", "no_control", "#b07a7a", "Stressed no control", ":"),
        ("participation_stressed", "dt_guardian", "#b23a1f", "Stressed DT Guardian", "-"),
    )
    for group, controller, color, label, linestyle in series:
        points = sorted(
            (r for r in results if r["group"] == group and r["controller"] == controller),
            key=lambda r: float(r["participation_pct"] or 0.0),
        )
        if not points:
            continue
        ax_p.plot(
            [float(r["participation_pct"]) for r in points],
            [float(r["metrics"]["peak_kva"]) for r in points],
            marker="o",
            markersize=4,
            color=color,
            linestyle=linestyle,
            label=label,
        )
    ax_p.set_xlabel("Opt-in share of each load class (%)")
    ax_p.set_ylabel("Peak DT apparent power (kVA)")
    ax_p.set_title("Participation sweep - design-hot and stressed")
    ax_p.set_xticks([20, 40, 60])
    ax_p.grid(alpha=0.3)
    if ax_p.get_legend_handles_labels()[0]:
        ymin, ymax = ax_p.get_ylim()
        span = max(ymax - ymin, 1.0)
        ax_p.set_ylim(ymin, ymax + 0.24 * span)
        ax_p.legend(loc="upper center", ncol=2, frameon=False, fontsize=8)

    scenarios = list(dict.fromkeys(r["scenario"] for r in results if r["group"] == "loading"))
    ordered = [s for s in LOADING_SCENARIOS if s in scenarios] + [
        s for s in scenarios if s not in LOADING_SCENARIOS
    ]
    by_key = {(r["scenario"], r["controller"]): r for r in results if r["group"] == "loading"}
    width = 0.36
    positions = list(range(len(ordered)))
    baseline = [float(by_key[(s, "no_control")]["metrics"]["peak_kva"]) for s in ordered]
    controlled = [float(by_key[(s, "dt_guardian")]["metrics"]["peak_kva"]) for s in ordered]
    ax_l.bar([p - width / 2 for p in positions], baseline, width, color="#7f7f7f", label="No control")
    ax_l.bar([p + width / 2 for p in positions], controlled, width, color="#1f6fb2", label="DT Guardian")
    for position, scenario in zip(positions, ordered, strict=True):
        reduction = peak_reduction_pct(
            by_key[(scenario, "dt_guardian")]["metrics"], by_key[(scenario, "no_control")]["metrics"]
        )
        ax_l.text(
            position + width / 2,
            controlled[position],
            "n/a" if not math.isfinite(reduction) else f"-{reduction:.1f}%",
            ha="center",
            va="bottom",
            fontsize=8,
        )
    short = {
        "lightly_loaded": "DT-LIGHT\n(lightly loaded)",
        "hot_evening": "DT-REF\n(design-hot)",
        "overloaded_1p5": "Overloaded\n(1.5 pu ref.)",
    }
    ax_l.set_xticks(positions, [short.get(s, s) for s in ordered])
    ax_l.set_ylabel("Peak DT apparent power (kVA)")
    ax_l.set_title("Loading sweep - same 3 hottest contiguous days")
    ax_l.grid(axis="y", alpha=0.3)
    if ax_l.get_legend_handles_labels()[0]:
        ymin_l, ymax_l = ax_l.get_ylim()
        span_l = max(ymax_l - ymin_l, 1.0)
        ax_l.set_ylim(ymin_l, ymax_l + 0.16 * span_l)
        ax_l.legend(loc="upper left", ncol=2, frameon=False, fontsize=8)
    fig.text(
        0.5,
        0.01,
        "SYNTHETIC simulation results - not field measurements",
        ha="center",
        fontsize=8,
        style="italic",
    )
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(path, dpi=150, metadata={"Software": None})
    plt.close(fig)


# ---------------------------------------------------------------------------- manifest and CLI


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metric_metadata_sha256() -> str:
    """Hash of the metric registry definitions (key, family, unit, definition, source)."""
    payload = {
        key: {
            "family": metric.family,
            "unit": metric.unit,
            "definition": metric.definition,
            "source": metric.source,
        }
        for key, metric in M.METRICS.items()
    }
    return _text_sha256(json.dumps(payload, sort_keys=True))


def build_manifest(
    results: list[dict[str, Any]],
    *,
    workers: int,
    git_sha: str,
    git_dirty: bool,
    total_runtime_s: float,
) -> dict[str, Any]:
    """Manifest with git state, per-cell hashes/seed/runtime/controller params and metric metadata."""
    seeds = sorted({int(r["seed"]) for r in results})
    scenarios = {
        group: list(dict.fromkeys(r["scenario"] for r in results if r["group"] == group)) for group in GROUPS
    }
    return {
        "generator": "dtg.experiments.sweep",
        "results_version": RESULTS_VERSION,
        "issue": 60,
        "synthetic": True,
        "git_sha": git_sha,
        "git_dirty": git_dirty,
        "workers": workers,
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "packages": {name: H._version(name) for name in H.PACKAGES},
        "dtg": H._version("dtg"),
        "seed": seeds[0] if len(seeds) == 1 else seeds,
        "seeds": seeds,
        "groups": scenarios,
        "controllers": list(CONTROLLERS),
        "participation_pct": dict(PARTICIPATION_PCT),
        "stressed_source": STRESSED_SOURCE_SCENARIO,
        "loading_days": dict(LOADING_DAYS),
        "rule": {
            "applies_to": "loading group, dt_guardian vs the paired no_control run of the same scenario",
            "peak_reduction_pct_min": DEPLOY_MIN_PEAK_REDUCTION_PCT,
            "hot_spot_reduction_c_min": DEPLOY_MIN_HOT_SPOT_REDUCTION_C,
            "breach_avoided": "no_control minutes over the normal criterion > 0 and run minutes == 0",
            "deploy": "peak condition and (hot-spot condition or breach avoided)",
            "do_not_deploy": "both principal benefits below their thresholds",
            "conditional": "exactly one principal condition met",
            "fixed_before_run": True,
        },
        "metric_metadata_sha256": metric_metadata_sha256(),
        "metric_keys": list(M.METRICS),
        "cells": [
            {
                "group": r["group"],
                "scenario": r["scenario"],
                "label": r["label"],
                "participation_pct": r["participation_pct"],
                "controller": r["controller"],
                "forecaster": r["forecaster"],
                "controller_params": r["controller_params"],
                "bess_kwh": r["bess_kwh"],
                "bess_topology": r["bess_topology"],
                "opt_in_circuits_n": int(r["opt_in_circuits_n"]),
                "opt_in_curtailed_circuits_n": int(r["opt_in_curtailed_circuits_n"]),
                "opt_in_curtailed_kwh": float(r["opt_in_curtailed_kwh"]),
                "spec_sha256": r["spec_sha256"],
                "config_sha256": r["config_sha256"],
                "seed": int(r["seed"]),
                "n_steps": int(r["n_steps"]),
                "solver_status_counts": r["solver_status_counts"],
                "solver_fallback_greedy_steps": int(r["solver_fallback_greedy_steps"]),
                "optimiser_fallback_events_n": int(r["optimiser_fallback_events_n"]),
                "runtime_s": round(float(r["runtime_s"]), 3),
            }
            for r in results
        ],
        "loading_recommendations": [
            {
                "scenario": r["scenario"],
                "label": r["label"],
                **r["recommendation_detail"],
            }
            for r in results
            if r["group"] == "loading" and r["controller"] == "dt_guardian"
        ],
        "total_runtime_s": round(float(total_runtime_s), 3),
    }


def write_outputs(results: list[dict[str, Any]], out_dir: Path, manifest: dict[str, Any]) -> dict[str, str]:
    """Write the CSV, Markdown, PNG and manifest; return the SHA-256 of each output file."""
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_text = sweep_csv(results)
    md_text = render_markdown(csv_text)
    (out_dir / CSV_NAME).write_text(csv_text, encoding="utf-8")
    (out_dir / MD_NAME).write_text(md_text, encoding="utf-8")
    plot_sweep(results, out_dir / PNG_NAME)
    hashes = {
        CSV_NAME: _text_sha256(csv_text),
        MD_NAME: _text_sha256(md_text),
        PNG_NAME: _file_sha256(out_dir / PNG_NAME),
    }
    payload = {**manifest, "outputs": hashes}
    (out_dir / MANIFEST_NAME).write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8"
    )
    return hashes


def _allow_dirty() -> bool:
    return os.environ.get("RESULTS_ALLOW_DIRTY", "").strip().lower() in {"1", "true", "yes"}


def default_workers() -> int:
    """Default process count: ``min(8, cpu_count)``, never below one."""
    return max(1, min(8, os.cpu_count() or 1))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="directory for the four outputs (default: results/)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=default_workers(),
        help="process count (default: min(8, cpu_count); the output does not depend on it)",
    )
    parser.add_argument(
        "--rerender",
        action="store_true",
        help="re-render the Markdown/CSV/PNG/manifest from the CSV+manifest in --out; no simulation",
    )
    args = parser.parse_args(argv)
    started = time.perf_counter()
    root = repo_root()
    sha, dirty = H.git_state(root)
    if dirty and not _allow_dirty():
        raise SystemExit(
            "refusing to write the sweep from a dirty git tree; commit first, or set "
            "RESULTS_ALLOW_DIRTY=1 (the dirty flag is recorded in the manifest)"
        )
    if dirty:
        print("warning: git tree is dirty; the manifest records git_dirty=true")
    out_dir = args.out if args.out is not None else root / "results"
    if args.rerender:
        results = load_results(out_dir)
        manifest = json.loads((out_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
        manifest["rerendered"] = True
        manifest["render_git_sha"] = sha
        manifest["render_git_dirty"] = dirty
        manifest["groups"] = {
            group: list(dict.fromkeys(r["scenario"] for r in results if r["group"] == group))
            for group in GROUPS
        }
        manifest["cells"] = [
            {
                **cell,
                "solver_fallback_greedy_steps": int(
                    cell.get("solver_status_counts", {}).get("fallback_greedy", 0)
                ),
            }
            for cell in manifest.get("cells", [])
        ]
        manifest["loading_recommendations"] = [
            {"scenario": r["scenario"], "label": r["label"], **r["recommendation_detail"]}
            for r in results
            if r["group"] == "loading" and r["controller"] == "dt_guardian"
        ]
        hashes = write_outputs(results, out_dir, manifest)
        print(f"re-rendered {out_dir} ({len(results)} rows, no simulation; {len(hashes)} outputs)")
        return 0
    cells = build_cells()
    results = annotate_results(run_grid(cells, args.workers))
    manifest = build_manifest(
        results,
        workers=args.workers,
        git_sha=sha,
        git_dirty=dirty,
        total_runtime_s=time.perf_counter() - started,
    )
    hashes = write_outputs(results, out_dir, manifest)
    print(
        f"wrote {out_dir} ({len(cells)} cells, {args.workers} workers, "
        f"{manifest['total_runtime_s']} s; {len(hashes)} outputs)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
