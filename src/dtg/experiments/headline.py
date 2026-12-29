"""Headline results grid (#56): every controller on every headline scenario, as generated tables.

``make results`` writes four files to ``results/``:

* ``headline.csv``: one row per cell (scenario x controller) with every metric of
  :data:`dtg.experiments.metrics.METRICS`. No timestamps, runtimes or hostnames.
* ``headline_vs_no_control.csv``: :func:`dtg.experiments.metrics.compare_values` deltas and percentage
  changes against ``no_control`` of the same scenario, one row per cell.
* ``headline.md``: generated from ``headline.csv`` text only (:func:`render_markdown`).
* ``manifest.json``: git state, per-cell spec hash, seed, config hash, runtime, package versions, output
  hashes and total runtime. Runtimes live here and nowhere in the CSV files.

A cell is its scenario YAML with the controller overridden. ``oracle`` forces the oracle forecaster (perfect
foresight, which the registry requires). ``dt_guardian`` and its two ablations use the headline forecaster:
``forecasting.headline_forecaster`` in ``config/assumptions.yaml`` (default ``quantile_gbm``, the production
quantile-LightGBM + conformal forecaster), or ``--forecaster scenario`` for each scenario's own forecaster as
in results-v1. The baselines keep the scenario's forecaster, because they read only the forecast horizon and
never its values. Every controller in a scenario uses that scenario's battery (``bess_kwh``), so the battery
is never a confound between rows. The choice is recorded in ``manifest.json`` and in each row's
``forecaster``.

Environment:

* ``RESULTS_FAST=1``: the one-day ``smoke`` scenario and one-day trims of the battery scenarios; written to
  ``results/fast/`` so the real tables are never overwritten.
* ``RESULTS_P0=1``: the P0 extension (heat-onset lag, forecast-value and repeated-curtailment scenarios,
  and the ``rotation`` roster baseline) on the full grid, written to ``results/p0/``. Off by default, so the
  default grid and its committed tables are unchanged.
* ``RESULTS_WORKERS``: process count (default ``os.cpu_count()``). The output does not depend on it.
* ``--out DIR``: write the four outputs to DIR instead of ``results/`` (for example a Kaggle
  working directory).
* ``RESULTS_ALLOW_DIRTY=1``: allow a full run from a dirty tree; the dirty flag is recorded either way.
  Changes under ``results/`` do not count as dirty, because they are the outputs being generated.

Every worker runs with BLAS/OpenMP threads set to 1 and ``PYTHONHASHSEED=0`` so that set iteration order
and floating-point reduction order do not depend on the process a cell happens to run in.

Sharding (``RESULTS_SHARD=i/N`` or ``--shard i/N``, 0-based ``i`` < ``N``): the run executes only the
cells whose canonical index ``k`` satisfies ``k % N == i``. It writes one JSON file per cell under ``cells/``
and a ``shard_manifest.json`` (grid definition, snapshot sha, environment, per-cell spec hashes), and no
final tables. The default shard directory is ``results/[fast/]shard-<i>of<N>/``.

``python -m dtg.experiments.headline merge DIR1 DIR2 ... [--out DIR]`` checks that every cell of the grid
is present exactly once, that every spec hash matches this checkout's grid, and that all shards share one
snapshot sha, grid and environment. It then writes the same four outputs an unsharded run writes.

Byte-identity: the three tables of a merged run are byte-identical to an unsharded run. ``manifest.json``
matches apart from the volatile fields in :data:`VOLATILE_MANIFEST_KEYS` (timings, worker and CPU counts,
``merged_from``), which no two runs share.

All loads and forecast errors are SYNTHETIC: these are simulation results, not field measurements.
"""

from __future__ import annotations

import argparse
import copy
import csv
import gzip
import hashlib
import importlib.metadata
import io
import json
import math
import multiprocessing as mp
import os
import platform
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from dtg.config import load_assumptions, repo_root
from dtg.config import value as config_value
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.registry import resolve_controller
from dtg.experiments import metrics as M
from dtg.experiments._common import THREAD_ENV, count_fallback_events
from dtg.experiments._common import csv_text as _csv
from dtg.experiments._common import package_version as _version
from dtg.experiments._common import text_sha256 as _text_sha256
from dtg.experiments.version import RESULTS_VERSION
from dtg.simulator.run import run_scenario

CONTROLLERS = (
    "no_control",
    "fixed_threshold",
    "tariff_dr",
    "battery_only",
    "dt_guardian",
    "oracle",
    "dtg_no_uncertainty",
    "dtg_no_fairness",
    "stochastic_mpc",
)
HEADLINE_SCENARIOS = (
    "hot_evening",
    "heatwave_2024",
    "outage_2h",
    "legacy_dt",
    "overloaded_1p5",
    "forecast_miss_4C",
    "outage_4h",
    "outage_2h_busbar",
    "hot_evening_bess_busbar",
    "outage_6h_30kwh_busbar",
)
# P0 extension (#113 SOTA, results-v3 / MC). Behind RESULTS_P0=1 on the full grid only, written to
# results/p0/. The default headline grid and results-v2 are unchanged without the flag.
P0_SCENARIOS = (
    "heatwave_onset_lag_2024",
    "heatwave_onset_nolag_2024",
    "heatwave_onset_lag_2024_gbm",
    "heatwave_onset_lag_2024_oracle",
    "repeated_curtail_5d",
)
P0_CONTROLLERS = ("rotation", "max_min")
FLEET_SCENARIOS = tuple(
    f"fleet_dt{member}_{template}"
    for member in range(3)
    for template in ("hot_evening", "outage_6h_30kwh_busbar")
)
# Separate opt-in shape-transfer protocol, never part of the default release grid.
# Fast grid: the smoke day plus one-day trims of every battery-bearing scenario, so the fast run exercises
# battery reserve management (outage and peak shaving) as well as the no-battery path.
FAST_SCENARIOS = (
    "smoke",
    "outage_2h",
    "outage_4h",
    "outage_2h_busbar",
    "hot_evening_bess_busbar",
    "outage_6h_30kwh_busbar",
)
FAST_TRIMMED = (
    "outage_2h",
    "outage_4h",
    "outage_2h_busbar",
    "hot_evening_bess_busbar",
    "outage_6h_30kwh_busbar",
)
FAST_TRIM_DAYS = 1
PRIMARY_METRIC = "essential_eens_kwh"
PACKAGES = ("numpy", "pandas", "PuLP", "highspy", "PyYAML")
RESULTS_DIR = Path("results")
# Forecaster for the DT Guardian rows: the production quantile model, or "scenario" (each scenario's own
# forecaster, as in results-v1). Oracle is always perfect foresight; baselines never take this choice.
HEADLINE_FORECASTERS = ("quantile_gbm", "scenario")


@dataclass(frozen=True)
class Column:
    """One column of the markdown table: a metric key, its heading, a format and the better direction."""

    key: str
    label: str
    fmt: str
    better: str  # "lower" or "higher"


TABLE_COLUMNS = (
    Column(PRIMARY_METRIC, "Essential EENS kWh (**primary**)", ".2f", "lower"),
    Column("essential_customer_min_lost", "Essential cust-min lost", ".0f", "lower"),
    Column("critical_bus_availability_pct", "Critical-bus avail. %", ".2f", "higher"),
    Column("peak_pu", "Peak pu", ".3f", "lower"),
    Column("max_hot_spot_c", "Max hot-spot °C", ".1f", "lower"),
    Column("loss_of_life_h", "Loss of life h", ".4f", "lower"),
    Column("ageing_cost_inr", "Economic ageing ₹", ".0f", "lower"),
    Column("curtailed_kwh", "Curtailed kWh", ".1f", "lower"),
    Column("ev_completion_pct", "EV completion %", ".1f", "higher"),
    Column("renewable_aligned_kwh", "Renewable-aligned kWh", ".1f", "higher"),
    Column("tod_energy_cost_inr", "ToD cost ₹", ".0f", "lower"),
    Column("fairness_jain_index", "Fairness (Jain)", ".3f", "higher"),
)


@dataclass(frozen=True)
class Cell:
    """One grid cell: a scenario label, a controller name and the full run spec for it."""

    scenario: str
    controller: str
    spec: dict[str, Any]


# ---------------------------------------------------------------------------- grid


def scenario_spec(name: str, *, fast: bool) -> tuple[str, dict[str, Any]]:
    """Return ``(label, spec)`` for a scenario YAML. Fast mode trims each FAST_TRIMMED scenario to one day."""
    spec = yaml.safe_load((repo_root() / "scenarios" / f"{name}.yaml").read_text(encoding="utf-8"))
    label = name
    if fast and name in FAST_TRIMMED:
        spec["days"] = {"pick": "hottest_contiguous", "n": FAST_TRIM_DAYS}
        label = f"{name}_1day"
    spec["name"] = label
    return label, spec


def default_headline_forecaster() -> str:
    """The ``forecasting.headline_forecaster`` config leaf (default: the production forecaster)."""
    choice = str(config_value(load_assumptions(), "forecasting.headline_forecaster"))
    if choice not in HEADLINE_FORECASTERS:
        raise ValueError(
            f"forecasting.headline_forecaster must be one of {HEADLINE_FORECASTERS}, got {choice!r}"
        )
    return choice


def headline_forecaster_for(controller: str, headline_forecaster: str = "scenario") -> str | None:
    """The forecaster name the headline grid gives ``controller``, or None to keep the scenario's own.

    The single source of this choice: :func:`cell_spec` (headline cells) and the tuning trials
    (:func:`dtg.experiments.tuning.trial_spec`) both call it, so a tuned controller is searched and
    evaluated under the same forecaster. Oracle keeps its forced forecaster. DT Guardian, its
    ablations and stochastic MPC (all :class:`DTGuardian` subclasses) get ``headline_forecaster``
    unless it is ``"scenario"``. Baselines keep the scenario's forecaster.
    """
    if headline_forecaster not in HEADLINE_FORECASTERS:
        raise ValueError(
            f"headline_forecaster must be one of {HEADLINE_FORECASTERS}, got {headline_forecaster!r}"
        )
    entry = resolve_controller(controller)
    if entry.forecaster is not None:
        return entry.forecaster
    if issubclass(entry.factory, DTGuardian) and headline_forecaster != "scenario":
        return headline_forecaster
    return None


def cell_spec(
    scenario: dict[str, Any],
    controller: str,
    headline_forecaster: str = "scenario",
    *,
    tuned: Any = None,
) -> dict[str, Any]:
    """The scenario with its controller overridden. Effective registry params are written into the spec.

    The forecaster is :func:`headline_forecaster_for`. Baselines keep the scenario's forecaster.

    ``tuned`` (a :class:`dtg.experiments.tuning.Tuned`, or None for the default grid) adds the tuned
    constructor options and config overrides of this controller. Registry-forced options still win.
    """
    forecaster = headline_forecaster_for(controller, headline_forecaster)
    spec = copy.deepcopy(scenario)
    entry = resolve_controller(controller)
    params = copy.deepcopy(entry.params)
    if tuned is not None:
        from dtg.experiments.tuning import tuned_for_controller  # local: tuning imports this module

        options, overrides = tuned_for_controller(controller, tuned)
        params = {**options, **params}
        if overrides:
            spec["overrides"] = {**spec.get("overrides", {}), **overrides}
    spec["controller"] = {"name": entry.name, "params": params}
    if forecaster is not None:
        spec["forecaster"] = {"name": forecaster, "params": {}}
    return spec


def resolve_names(fast: bool, scenarios: tuple[str, ...] | None = None) -> tuple[str, ...]:
    """The scenario names of a grid: the given ones, else the fast or the full headline set."""
    if _flag("RESULTS_FLEET"):
        if fast:
            raise ValueError("RESULTS_FLEET requires its full declared protocol, not RESULTS_FAST")
        return tuple(scenarios) if scenarios else FLEET_SCENARIOS
    return tuple(scenarios) if scenarios else (FAST_SCENARIOS if fast else HEADLINE_SCENARIOS)


def build_cells(
    *,
    fast: bool,
    controllers: tuple[str, ...] = CONTROLLERS,
    scenarios: tuple[str, ...] | None = None,
    headline_forecaster: str | None = None,
    tuned: Any = None,
) -> list[Cell]:
    """Scenario-major, controller-minor cell list. The order is the canonical row order of every table.

    ``headline_forecaster=None`` reads ``forecasting.headline_forecaster`` from the config.
    """
    names = resolve_names(fast, scenarios)
    forecaster = headline_forecaster or default_headline_forecaster()
    cells: list[Cell] = []
    for name in names:
        label, scenario = scenario_spec(name, fast=fast)
        for controller in controllers:
            cells.append(Cell(label, controller, cell_spec(scenario, controller, forecaster, tuned=tuned)))
    return cells


def spec_sha256(spec: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def run_cell(cell: Cell) -> dict[str, Any]:
    """Run one cell in this process and return only its metrics and audit fields (no run objects)."""
    started = time.perf_counter()
    result = run_scenario(cell.spec, write=False)
    status = result.timeseries["solver_status"].astype(str).value_counts()
    row = {
        "scenario": cell.scenario,
        "controller": cell.controller,
        "forecaster": cell.spec["forecaster"]["name"],
        "bess_kwh": float(cell.spec.get("bess_kwh", 0)),
        "bess_topology": (
            str(config_value(result.manifest["resolved_config"], "bess.topology"))
            if float(cell.spec.get("bess_kwh", 0)) > 0
            else "none"
        ),
        "metrics": M.compute(result),
        "spec_sha256": spec_sha256(cell.spec),
        "seed": int(cell.spec.get("seed", 20261207)),
        "config_sha256": result.manifest["config_sha256"],
        "n_steps": int(result.manifest["n_steps"]),
        "solver_status_counts": {str(k): int(v) for k, v in sorted(status.items())},
        "optimiser_fallback_events_n": count_fallback_events(result.events),
        "runtime_s": time.perf_counter() - started,
        **(
            {"load_provenance": result.manifest["load_provenance"]}
            if "load_provenance" in result.manifest
            else {}
        ),
    }

    _write_grid_trace(cell, result, row)
    return row


def _write_grid_trace(cell, result, row):
    """Opt-in post-cell evidence; no changes to simulation, solver options or returned metrics."""
    target = os.environ.get("DTG_GRID_TRACE_DIR")
    if not target:
        return
    label = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{cell.scenario}__{cell.controller}")
    out = Path(target) / f"{label}__{spec_sha256(cell.spec)[:12]}"
    out.mkdir(parents=True, exist_ok=True)
    text = result.timeseries.to_csv(index_label="timestamp", float_format="%.17g")
    (out / "timeseries.csv.gz").write_bytes(gzip.compress(text.encode(), mtime=0))
    events = "".join(event.to_json() + "\n" for event in result.events)
    (out / "events.jsonl.gz").write_bytes(gzip.compress(events.encode(), mtime=0))
    (out / "cell.json").write_text(
        json.dumps(
            {"cell": row, "spec": cell.spec, "manifest": result.manifest},
            indent=2,
            sort_keys=True,
            default=_json_default,
        )
        + "\n"
    )


def run_grid(cells: list[Cell], workers: int) -> list[dict[str, Any]]:
    """Run every cell in a spawned pool and return the results in ``cells`` order.

    The pool is used even for one worker, so every cell runs under the same process settings whatever the
    worker count. ``pool.map`` keeps the input order, so completion order never reaches the output.
    """
    if workers < 1:
        raise ValueError("workers must be at least 1")
    for var in THREAD_ENV:
        os.environ[var] = "1"
    os.environ["PYTHONHASHSEED"] = "0"
    context = mp.get_context("spawn")
    with context.Pool(processes=workers) as pool:
        return pool.map(run_cell, cells, chunksize=1)


# ---------------------------------------------------------------------------- tables


def headline_csv(results: list[dict[str, Any]]) -> str:
    """``headline.csv``: scenario, controller, forecaster, battery size and topology, then every metric."""
    header = ["scenario", "controller", "forecaster", "bess_kwh", "bess_topology", *M.METRICS]
    rows = [
        [
            r["scenario"],
            r["controller"],
            r["forecaster"],
            r["bess_kwh"],
            r["bess_topology"],
            *(r["metrics"][k] for k in M.METRICS),
        ]
        for r in results
    ]
    return _csv(header, rows)


def vs_no_control_csv(results: list[dict[str, Any]]) -> str:
    """``headline_vs_no_control.csv``: each cell minus the ``no_control`` row of its scenario."""
    baselines = {r["scenario"]: r["metrics"] for r in results if r["controller"] == "no_control"}
    missing = sorted({r["scenario"] for r in results} - set(baselines))
    if missing:
        raise ValueError(f"no no_control baseline for scenarios {missing}")
    deltas = [M.compare_values(r["metrics"], baselines[r["scenario"]]) for r in results]
    keys = list(deltas[0]) if deltas else []
    if any(list(d) != keys for d in deltas):
        raise ValueError("comparison keys differ between cells")
    header = ["scenario", "controller", *keys]
    rows = [
        [r["scenario"], r["controller"], *(d[k] for k in keys)] for r, d in zip(results, deltas, strict=True)
    ]
    return _csv(header, rows)


def _number(text: str) -> float:
    return float(text) if text != "" else math.nan


def _format(value: float, fmt: str) -> str:
    return "n/a" if math.isnan(value) else format(value, fmt)


def _best_line(group: list[dict[str, str]]) -> str:
    parts = []
    for column in TABLE_COLUMNS:
        values = [(row["controller"], _number(row[column.key])) for row in group]
        values = [(name, v) for name, v in values if not math.isnan(v)]
        if not values:
            parts.append(f"{column.label}: n/a")
            continue
        best = min(v for _, v in values) if column.better == "lower" else max(v for _, v in values)
        winners = [name for name, v in values if math.isclose(v, best, rel_tol=1e-9, abs_tol=1e-12)]
        who = "all tied" if len(winners) == len(values) and len(values) > 1 else " = ".join(winners)
        parts.append(f"{column.label}: {who} ({_format(best, column.fmt)})")
    return "; ".join(parts)


def render_markdown(csv_text: str) -> str:
    """``headline.md`` from the text of ``headline.csv`` only, so the same CSV always gives the same page."""
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    groups: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        groups.setdefault(row["scenario"], []).append(row)
    lines = [
        "# Headline results",
        "",
        "<!-- Generated by `make results` from results/headline.csv (src/dtg/experiments/headline.py). "
        "Do not edit by hand. -->",
        "",
        "SYNTHETIC loads and forecast errors: simulation results, not field measurements.",
        "Every controller in a scenario runs with that scenario's battery (`bess_kwh`), "
        "so the battery is not a confound.",
        f"**Primary metric: essential EENS kWh** (`{PRIMARY_METRIC}`: energy not supplied on the "
        "critical bus; lower is better).",
        "`n/a` means undefined for that run; the matching `*_reason` column in `headline.csv` says why.",
        "",
    ]
    for scenario, group in groups.items():
        battery = _number(group[0]["bess_kwh"])
        battery_text = "none" if battery == 0 else f"{battery:g} kWh, topology {group[0]['bess_topology']}"
        users: dict[str, list[str]] = {}
        for row in group:
            if row["controller"] != "oracle":
                users.setdefault(row["forecaster"], []).append(row["controller"])
        forecaster_text = "; ".join(f"{name} ({', '.join(names)})" for name, names in users.items()) or "n/a"
        if any(row["controller"] == "oracle" for row in group):
            forecaster_text += "; oracle row: perfect foresight"
        lines += [
            f"## {scenario}",
            "",
            f"Battery: {battery_text}. Forecaster: {forecaster_text}.",
            "",
            "| Controller | " + " | ".join(c.label for c in TABLE_COLUMNS) + " |",
            "|---|" + "|".join("---:" for _ in TABLE_COLUMNS) + "|",
        ]
        for row in group:
            cells = [_format(_number(row[c.key]), c.fmt) for c in TABLE_COLUMNS]
            lines.append("| " + " | ".join([row["controller"], *cells]) + " |")
        by_controller = {row["controller"]: row for row in group}
        notes = []
        if battery == 0 and "battery_only" in by_controller:
            notes.append(
                "Note: this scenario has no battery, so battery_only is a no-op and its row equals "
                "no_control by construction."
            )
        dt_guardian = by_controller.get("dt_guardian")
        if dt_guardian is not None and "dtg_no_fairness" in by_controller:
            if _number(dt_guardian["curtailed_kwh"]) == 0.0:
                notes.append(
                    "Note: DT Guardian curtails 0 kWh here, so the fairness term has no curtailment to "
                    "act on; dtg_no_fairness should match dt_guardian."
                )
        lines += [""]
        lines += [f"{note}" for note in notes]
        lines += ["", f"Best per metric (ties joined with `=`): {_best_line(group)}.", ""]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------- manifest and CLI


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


def _workers() -> int:
    raw = os.environ.get("RESULTS_WORKERS", "").strip()
    if not raw:
        return os.cpu_count() or 1
    workers = int(raw)
    if workers < 1:
        raise ValueError("RESULTS_WORKERS must be at least 1")
    return workers


def git_state(root: Path | None = None) -> tuple[str, bool]:
    """HEAD SHA and whether the tree is dirty outside ``results/`` (the generated outputs)."""
    root = root or repo_root()

    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

    sha = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain", "--", ".", ":!results").strip())
    return sha, dirty


def pip_freeze() -> list[str]:
    """``name==version`` for every installed distribution, sorted (what ``pip freeze`` would list)."""
    pins = set()
    for dist in importlib.metadata.distributions():
        name = dist.metadata["Name"]
        if name:
            pins.add(f"{name}=={dist.version}")
    return sorted(pins, key=str.lower)


def write_outputs(results: list[dict[str, Any]], out_dir: Path, manifest: dict[str, Any]) -> dict[str, str]:
    """Write the three tables and the manifest. Returns the SHA-256 of each table as written."""
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_text = headline_csv(results)
    vs_text = vs_no_control_csv(results)
    md_text = render_markdown(csv_text)
    tables = {"headline.csv": csv_text, "headline_vs_no_control.csv": vs_text, "headline.md": md_text}
    for name, text in tables.items():
        (out_dir / name).write_text(text, encoding="utf-8")
    hashes = {name: _text_sha256(text) for name, text in tables.items()}
    manifest = {**manifest, "outputs": hashes}
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return hashes


def environment_info() -> dict[str, Any]:
    """Interpreter and package facts of one run; merge requires every shard to report the same ones."""
    return {
        "python": platform.python_version(),
        "packages": {name: _version(name) for name in PACKAGES},
        "pip_freeze": pip_freeze(),
        "dtg": _version("dtg"),
    }


ENVIRONMENT_KEYS = ("python", "packages", "pip_freeze", "dtg")


def make_manifest(
    *,
    fast: bool,
    results: list[dict[str, Any]],
    git: tuple[str, bool],
    dirty_allowed: bool,
    workers: int,
    cpu_count: int | None,
    total_runtime_s: float,
    env: dict[str, Any],
    headline_forecaster: str,
    forecaster_source: str | None,
    params_mode: str = "default",
    tuned: dict[str, Any] | None = None,
    merged_from: list[dict[str, Any]] | None = None,
    results_version: str | None = None,
    p0: bool = False,
) -> dict[str, Any]:
    """The manifest of a full grid, unsharded or merged. Scenarios and controllers come from the cells."""
    sha, dirty = git
    manifest: dict[str, Any] = {
        "generator": "dtg.experiments.headline",
        "mode": "fast" if fast else "p0" if p0 else "full",
        "primary_metric": PRIMARY_METRIC,
        "scenarios": list(dict.fromkeys(r["scenario"] for r in results)),
        "controllers": list(dict.fromkeys(r["controller"] for r in results)),
        "headline_forecaster": headline_forecaster,
        "headline_forecaster_source": forecaster_source,
        "git_sha": sha,
        "git_dirty": dirty,
        "git_dirty_allowed": bool(dirty and dirty_allowed),
        "workers": workers,
        "cpu_count": cpu_count,
        **{key: env[key] for key in ENVIRONMENT_KEYS},
        "cells": [
            {
                "scenario": r["scenario"],
                "controller": r["controller"],
                "forecaster": r["forecaster"],
                "bess_kwh": r["bess_kwh"],
                "bess_topology": r["bess_topology"],
                "spec_sha256": r["spec_sha256"],
                "seed": r["seed"],
                "config_sha256": r["config_sha256"],
                "n_steps": r["n_steps"],
                "solver_status_counts": r["solver_status_counts"],
                "optimiser_fallback_events_n": r["optimiser_fallback_events_n"],
                "runtime_s": round(r["runtime_s"], 3),
                **({"load_provenance": r["load_provenance"]} if "load_provenance" in r else {}),
            }
            for r in results
        ],
        "total_runtime_s": round(total_runtime_s, 3),
    }
    manifest["params_mode"] = params_mode
    if results_version is not None:
        manifest["results_version"] = results_version
    if tuned is not None:
        manifest["tuned"] = tuned
    if merged_from is not None:
        manifest["merged_from"] = merged_from
    return manifest


def default_out(
    root: Path, fast: bool, shard: tuple[int, int] | None = None, *, tuned: bool = False, p0: bool = False
) -> Path:
    """results/[tuned/][fast/][shard-iofN/]: tuned tables never overwrite the default ones."""
    base = (
        root
        / RESULTS_DIR
        / ("fleet" if _flag("RESULTS_FLEET") else "")
        / ("tuned" if tuned else "")
        / ("fast" if fast else "p0" if p0 else "")
    )
    return base if shard is None else base / shard_name(shard)


def run_and_write(
    grid: dict[str, Any],
    out_dir: Path,
    *,
    git: tuple[str, bool],
    allow_dirty: bool,
    workers: int,
    forecaster_source: str = "config",
) -> dict[str, Any]:
    """Run an unsharded grid and write the four outputs. Returns the manifest that was written."""
    started = time.perf_counter()
    cells = grid_cells(grid)
    results = run_grid(cells, workers)
    manifest = make_manifest(
        fast=grid["fast"],
        results=results,
        git=git,
        dirty_allowed=allow_dirty,
        workers=workers,
        cpu_count=os.cpu_count(),
        total_runtime_s=time.perf_counter() - started,
        env=environment_info(),
        headline_forecaster=grid["headline_forecaster"],
        forecaster_source=forecaster_source,
        **_params_fields(grid),
    )
    write_outputs(results, out_dir, manifest)
    return manifest


# ---------------------------------------------------------------------------- shards


SHARD_MANIFEST = "shard_manifest.json"
CELL_DIR = "cells"
# Fields that describe the machine or the timing of one run, not its result. They never match between two
# runs, so the byte-identity guarantee of a merged run covers every other manifest field.
VOLATILE_MANIFEST_KEYS = ("total_runtime_s", "workers", "cpu_count", "merged_from")


class MergeError(ValueError):
    """Shard outputs that cannot be merged into one complete grid."""


def parse_shard(text: str) -> tuple[int, int]:
    """Parse ``i/N`` (0-based shard index i of N shards) into ``(i, N)``."""
    left, sep, right = text.strip().partition("/")
    if not sep or not left.isdigit() or not right.isdigit():
        raise ValueError(f"shard must look like i/N with 0-based i, got {text!r}")
    index, count = int(left), int(right)
    if count < 1 or index >= count:
        raise ValueError(f"shard {index}/{count}: need 0 <= i < N")
    return index, count


def shard_name(shard: tuple[int, int]) -> str:
    return f"shard-{shard[0]}of{shard[1]}"


def shard_items(items: list[Any], shard: tuple[int, int]) -> list[tuple[int, Any]]:
    """The items of one shard with their canonical indices (``k % N == i``). Shared by headline and
    montecarlo."""
    index, count = shard
    return [(k, item) for k, item in enumerate(items) if k % count == index]


def shard_cells(cells: list[Cell], shard: tuple[int, int]) -> list[tuple[int, Cell]]:
    """The cells of one shard with their canonical indices (``k % N == i``)."""
    return shard_items(cells, shard)


def grid_spec(
    *,
    fast: bool,
    scenarios: tuple[str, ...] | None = None,
    controllers=CONTROLLERS,
    headline_forecaster: str | None = None,
    params: str = "default",
    tuned_dir: str | Path | None = None,
    p0: bool = False,
) -> dict:
    """The grid a shard or a merge must reproduce: fast flag, scenario names, controller names, the forecaster
    of the DT Guardian rows (so a merge refuses shards run with a different forecaster) and the parameter
    mode (``default``, or ``tuned`` with its directory, so shards and merges read the same parameters)."""
    if params not in ("default", "tuned"):
        raise ValueError(f"params must be 'default' or 'tuned', got {params!r}")
    if p0 and fast:
        raise ValueError("RESULTS_P0 applies to the full grid only; unset RESULTS_FAST")
    if p0:
        scenarios = HEADLINE_SCENARIOS + P0_SCENARIOS if scenarios is None else scenarios
        controllers = CONTROLLERS + P0_CONTROLLERS if controllers == CONTROLLERS else controllers
    grid = {
        "fast": bool(fast),
        "results_version": RESULTS_VERSION
        + ("-tuned" if params == "tuned" else "")
        + ("-fast" if fast else "-p0" if p0 else "")
        + ("-fleet" if any(name.startswith("fleet_") for name in resolve_names(fast, scenarios)) else ""),
        "scenarios": list(resolve_names(fast, scenarios)),
        "controllers": list(controllers),
        "headline_forecaster": headline_forecaster or default_headline_forecaster(),
        "params": params,
    }
    if p0:
        grid["p0"] = True
    if params == "tuned":
        grid["tuned_dir"] = str(tuned_dir) if tuned_dir is not None else None
    return grid


def grid_tuned(grid: dict[str, Any]) -> Any:
    """The tuned parameters a grid uses (None for the default parameters)."""
    if grid.get("params", "default") != "tuned":
        return None
    from dtg.experiments.tuning import load_tuned  # local: tuning imports this module

    return load_tuned(grid.get("tuned_dir"), headline_forecaster=grid["headline_forecaster"])


def _params_fields(grid: dict[str, Any]) -> dict[str, Any]:
    from dtg.experiments.tuning import tuned_manifest  # local: tuning imports this module

    tuned = grid_tuned(grid)
    return {
        "params_mode": grid.get("params", "default"),
        # Historical shards without a version must stay unversioned on merge.
        "results_version": grid.get("results_version"),
        "p0": grid.get("p0", False),
        "tuned": tuned_manifest(tuned) if tuned is not None else None,
    }


def grid_cells(grid: dict[str, Any]) -> list[Cell]:
    return build_cells(
        fast=grid["fast"],
        controllers=tuple(grid["controllers"]),
        scenarios=tuple(grid["scenarios"]),
        headline_forecaster=grid["headline_forecaster"],
        tuned=grid_tuned(grid),
    )


def _json_default(value: Any) -> Any:
    if hasattr(value, "item"):  # numpy scalar
        return value.item()
    raise TypeError(f"not JSON serialisable: {type(value).__name__}")


def run_shard_and_write(
    grid: dict[str, Any],
    shard: tuple[int, int],
    out_dir: Path,
    *,
    git: tuple[str, bool],
    allow_dirty: bool,
    workers: int,
    forecaster_source: str = "config",
) -> dict[str, Any]:
    """Run one shard of a grid and write its per-cell files and shard manifest (no final tables)."""
    started = time.perf_counter()
    selected = shard_cells(grid_cells(grid), shard)
    results = run_grid([cell for _, cell in selected], workers)
    sha, dirty = git
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / CELL_DIR).mkdir(exist_ok=True)
    entries = []
    for (index, _), result in zip(selected, results, strict=True):
        name = f"{index:04d}.json"
        # No sort_keys: metric order is part of the result (compare_values follows it).
        payload = json.dumps({"index": index, **result}, indent=2, default=_json_default)
        (out_dir / CELL_DIR / name).write_text(payload + "\n", encoding="utf-8")
        entries.append(
            {
                "index": index,
                "scenario": result["scenario"],
                "controller": result["controller"],
                "spec_sha256": result["spec_sha256"],
                "file": f"{CELL_DIR}/{name}",
            }
        )
    manifest = {
        "generator": "dtg.experiments.headline",
        "role": "shard",
        "shard": {"index": shard[0], "count": shard[1]},
        "grid": grid,
        "mode": "fast" if grid["fast"] else "p0" if grid.get("p0") else "full",
        "primary_metric": PRIMARY_METRIC,
        "git_sha": sha,
        "git_dirty": dirty,
        "git_dirty_allowed": bool(dirty and allow_dirty),
        "workers": workers,
        "cpu_count": os.cpu_count(),
        "headline_forecaster_source": forecaster_source,
        "params_mode": grid.get("params", "default"),
        **environment_info(),
        "cells": entries,
        "total_runtime_s": round(time.perf_counter() - started, 3),
    }
    (out_dir / SHARD_MANIFEST).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def _common(values: list[Any]) -> Any:
    return values[0] if values and all(v == values[0] for v in values) else None


def merge_shards(shard_dirs: list[Path], out_dir: Path | None = None) -> dict[str, str]:
    """Merge shard directories into the four outputs of the full grid. Raises MergeError on any mismatch."""
    if not shard_dirs:
        raise MergeError("merge needs at least one shard directory")
    loaded: list[tuple[Path, dict[str, Any]]] = []
    for directory in shard_dirs:
        path = directory / SHARD_MANIFEST
        if not path.is_file():
            raise MergeError(f"{directory}: no {SHARD_MANIFEST} (shard unfinished or not downloaded)")
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("role") != "shard":
            raise MergeError(f"{directory}: {SHARD_MANIFEST} is not a shard manifest")
        loaded.append((directory, manifest))

    first_dir, first = loaded[0]
    grid, count = first["grid"], first["shard"]["count"]
    for directory, manifest in loaded:
        for key in ("generator", "primary_metric", "git_sha", "grid", *ENVIRONMENT_KEYS):
            if manifest.get(key) != first.get(key):
                raise MergeError(f"{directory}: {key} differs from {first_dir}")
        if manifest["shard"]["count"] != count:
            raise MergeError(f"{directory}: shard count {manifest['shard']['count']} != {count}")
    indices = [manifest["shard"]["index"] for _, manifest in loaded]
    duplicated = sorted({i for i in indices if indices.count(i) > 1})
    if duplicated:
        raise MergeError(f"shard index given more than once: {duplicated}")
    missing_shards = sorted(set(range(count)) - set(indices))
    if missing_shards:
        raise MergeError(f"missing shards {missing_shards} of {count}")

    expected = grid_cells(grid)
    results: dict[int, dict[str, Any]] = {}
    for directory, manifest in loaded:
        shard_index = manifest["shard"]["index"]
        for entry in manifest["cells"]:
            k = entry["index"]
            if k % count != shard_index:
                raise MergeError(f"{directory}: cell {k} does not belong to shard {shard_index}/{count}")
            if not 0 <= k < len(expected):
                raise MergeError(f"{directory}: cell {k} is outside the grid of {len(expected)} cells")
            if k in results:
                raise MergeError(f"cell {k} is present in more than one shard")
            want = expected[k]
            if (entry["scenario"], entry["controller"]) != (want.scenario, want.controller):
                raise MergeError(f"{directory}: cell {k} is not {want.scenario}/{want.controller}")
            if entry["spec_sha256"] != spec_sha256(want.spec):
                raise MergeError(f"{directory}: cell {k} spec hash differs from this checkout's grid")
            payload = json.loads((directory / entry["file"]).read_text(encoding="utf-8"))
            if payload.pop("index", None) != k or payload["spec_sha256"] != entry["spec_sha256"]:
                raise MergeError(f"{directory}: cell file {entry['file']} disagrees with the shard manifest")
            results[k] = payload
    absent = [k for k in range(len(expected)) if k not in results]
    if absent:
        raise MergeError(f"{len(absent)} cells absent from the shards, first {absent[:10]}")

    ordered = [results[k] for k in range(len(expected))]
    by_index = sorted(loaded, key=lambda item: item[1]["shard"]["index"])
    merged_from = [
        {
            "shard": manifest["shard"],
            "dir": directory.name,
            "workers": manifest["workers"],
            "cpu_count": manifest["cpu_count"],
            "total_runtime_s": manifest["total_runtime_s"],
        }
        for directory, manifest in by_index
    ]
    manifest = make_manifest(
        fast=grid["fast"],
        results=ordered,
        git=(first["git_sha"], any(m["git_dirty"] for _, m in loaded)),
        dirty_allowed=any(m["git_dirty_allowed"] for _, m in loaded),
        workers=_common([m["workers"] for _, m in loaded]),
        cpu_count=_common([m["cpu_count"] for _, m in loaded]),
        total_runtime_s=sum(m["total_runtime_s"] for _, m in loaded),
        env={key: first[key] for key in ENVIRONMENT_KEYS},
        headline_forecaster=grid["headline_forecaster"],
        forecaster_source=_common([m.get("headline_forecaster_source") for _, m in loaded]),
        **_params_fields(grid),
        merged_from=merged_from,
    )
    target = (
        out_dir
        if out_dir is not None
        else default_out(
            repo_root(), grid["fast"], tuned=grid.get("params") == "tuned", p0=grid.get("p0", False)
        )
    )
    return write_outputs(ordered, target, manifest)


def merge_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m dtg.experiments.headline merge")
    parser.add_argument(
        "dirs", nargs="+", type=Path, help="shard directories (each holds shard_manifest.json)"
    )
    parser.add_argument("--out", type=Path, help="output directory (default: results/ or results/fast/)")
    args = parser.parse_args(argv)
    try:
        merge_shards(args.dirs, args.out)
    except MergeError as exc:
        print(f"merge refused: {exc}", file=sys.stderr)
        return 1
    print(f"merged {len(args.dirs)} shards into {args.out or 'the default results directory'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["merge"]:
        return merge_main(argv[1:])
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--out",
        help="directory for the outputs (default: results/, results/fast/ with RESULTS_FAST=1; "
        "a shard writes to <default>/shard-iofN/)",
    )
    parser.add_argument("--shard", help="run only shard i/N (0-based); overrides RESULTS_SHARD")
    parser.add_argument(
        "--forecaster",
        choices=HEADLINE_FORECASTERS,
        help="forecaster for the DT Guardian rows (default: forecasting.headline_forecaster in the config)",
    )
    parser.add_argument(
        "--params",
        choices=("default", "tuned"),
        default="default",
        help="controller parameters: 'default' (the registry, unchanged) or 'tuned' (results/tuning, #121). "
        "Tuned tables default to results/tuned/ so the default tables are never overwritten.",
    )
    parser.add_argument(
        "--tuned-dir", default=None, help="tuned parameter directory (default results/tuning)"
    )
    args = parser.parse_args(argv)
    tuned_mode = args.params == "tuned"
    fast = _flag("RESULTS_FAST")
    p0 = _flag("RESULTS_P0")
    if p0 and fast:
        raise SystemExit("RESULTS_P0 applies to the full grid only; unset RESULTS_FAST")
    allow_dirty = _flag("RESULTS_ALLOW_DIRTY")
    workers = _workers()
    root = repo_root()
    shard_text = (args.shard or os.environ.get("RESULTS_SHARD", "")).strip()
    shard = parse_shard(shard_text) if shard_text else None
    git = git_state(root)
    sha, dirty = git
    if dirty and not fast and not allow_dirty:
        raise SystemExit(
            "refusing to write the full results from a dirty git tree; commit first, or set "
            "RESULTS_ALLOW_DIRTY=1 (the dirty flag is recorded in the manifest)"
        )
    if dirty:
        print("warning: git tree is dirty; the manifest records git_dirty=true")
    grid = grid_spec(
        fast=fast, headline_forecaster=args.forecaster, params=args.params, tuned_dir=args.tuned_dir, p0=p0
    )
    source = "cli" if args.forecaster else "config"
    if shard is None:
        out_dir = Path(args.out) if args.out else default_out(root, fast, tuned=tuned_mode, p0=p0)
        manifest = run_and_write(
            grid, out_dir, git=git, allow_dirty=allow_dirty, workers=workers, forecaster_source=source
        )
        print(
            f"wrote {out_dir} ({len(manifest['cells'])} cells, {workers} workers, "
            f"{manifest['total_runtime_s']} s)"
        )
        return 0
    out_dir = Path(args.out) if args.out else default_out(root, fast, shard, tuned=tuned_mode, p0=p0)
    manifest = run_shard_and_write(
        grid, shard, out_dir, git=git, allow_dirty=allow_dirty, workers=workers, forecaster_source=source
    )
    print(
        f"wrote {out_dir} (shard {shard[0]}/{shard[1]}, {len(manifest['cells'])} cells, "
        f"{workers} workers, {manifest['total_runtime_s']} s)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
