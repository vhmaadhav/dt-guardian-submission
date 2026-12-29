"""Monte Carlo parameter-uncertainty harness (#115).

The uncertain inputs are the declared set in ``config/mc_uncertainty.yaml`` (eight leaves, each with a
reason). Every other leaf stays at its ``value``, including the other ranged leaves, which are listed in the
manifest as not declared. Sample ``k`` draws one value per declared leaf, uniform on its range (integers
uniform over their integer range), plus one scenario seed. That draw and seed are shared by every controller
and every scenario family of sample ``k``, so the design is paired: the same world is shown to every
controller.

Grid: sample x family x controller. Each cell is one :func:`dtg.simulator.run.run_scenario` call with the draw
in ``spec["overrides"]``. Cells use the headline grid's cell builder and runner
(:mod:`dtg.experiments.headline`) and its shard rule (``k % N == i``), so a sharded run merges byte-
identically to an unsharded run.

Outputs (``python -m dtg.experiments.montecarlo``):

* ``samples.csv``: one row per cell (sample, family, controller) with every metric of
  :data:`dtg.experiments.metrics.METRICS`. No runtimes.

* ``draws.csv``: the parameter draw and scenario seed of every sample.

* ``summary.md``: generated from ``samples.csv`` only (:func:`render_summary`). Mean and median with a
  bootstrap 95 % CI per family x controller x key metric; paired tests of DT Guardian against no_control and
  against the best baseline (Wilcoxon signed-rank and sign test, Holm-corrected, with effect sizes); and the
  win-rate table.

* ``manifest.json``: git state, environment, grid, sampled and excluded leaves, per-cell spec hashes and
  runtimes.

Environment:

* ``MC_FAST=1``: a tiny local smoke, 6 samples x ``no_control``, ``dt_guardian`` on the one-day ``smoke``
  scenario, written to ``results/mc/fast/``.

* ``MC_SAMPLES``: samples per family (default 100 full, 6 fast); ``--samples`` overrides it.

* ``MC_WORKERS`` (else ``RESULTS_WORKERS``, else the CPU count): process count. The output does not depend on
  it.

* ``MC_SHARD`` (else ``DTG_SHARD``, else ``--shard``): run only shard ``i/N`` (0-based), into ``shard-iofN/``.

* ``RESULTS_ALLOW_DIRTY=1``: allow a full run from a dirty tree (the dirty flag is recorded either way).

``python -m dtg.experiments.montecarlo merge DIR1 DIR2 ... [--out DIR]`` checks the shards and writes the same
outputs an unsharded run writes.

Sampling policy (``uniform-v1``):

* Uniform on each declared leaf's ``range``. Integer units (``steps``, ``trees``, ``leaves``,
  ``count``) draw integers.

* Physical caps: ``pumps.daily_run_h`` is capped at the shortest business-as-usual window (4 h). No other
  range changes.

* Physical bounds: percentages in [0, 100]; probability-like, power-factor-like and state-of-charge leaves in
  [0, 1]; everything else >= 0, except ``temp_coeff_per_c``, which is negative by construction.

* ``*_lo`` / ``*_hi`` pairs are sorted so that lo <= hi.

* Joint constraints (:data:`CONSTRAINTS`) are enforced by redrawing the sample from the same stream: soc_min <
  soc_init < soc_max, cooling threshold < saturation, and train + calibration < 1.

* Excluded leaves, listed in the manifest: every ranged leaf not in the declared set (with that reason),
  battery size, battery topology and thermal profile (scenario design), every leaf a scenario fixes in its
  own ``overrides``, and calibration targets that are not simulator inputs. A declared leaf that is fixed,
  is a calibration target, has no range or does not exist is an error, not an exclusion.

* The calibrated load scales (``neighbourhood.household_scale``, ``dt_light_scale``) have no range; the
  declared ``loads.mc_load_multiplier`` replaces them (#115).

All loads, weather noise and forecast errors are SYNTHETIC: these are simulation results, not field
measurements. The ranges are uncertainty bounds from the register, not validated distributions.
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from math import comb, erfc, sqrt
from pathlib import Path
from types import MappingProxyType
from typing import Any

import numpy as np
import yaml

from dtg.config import iter_leaves, load_assumptions, repo_root
from dtg.experiments import headline as H
from dtg.experiments import metrics as M
from dtg.experiments._common import csv_text as _csv
from dtg.experiments._common import text_sha256 as _text_sha256
from dtg.rng import rng as make_rng

MASTER_SEED = 20261207
DEFAULT_SAMPLES = 100
FAST_SAMPLES = 6
# Calibrated load scales, tuned by scripts/calibrate_loads.py to the 245 kVA target. They have no range: the
# Monte Carlo draws loads.mc_load_multiplier (one joint multiplier on both) instead of sampling them alone.
# Cooling-centre leaves (#97): a positive cooling_centre_kw raises unless the scenario has a heat alert,
# and no Monte Carlo family has one, so they are excluded rather than drawn.
NEEDS_HEAT_ALERT = frozenset({"heat_resilience.cooling_centre_kw", "heat_resilience.cooling_centre_pf"})
CALIBRATED_SCALES = frozenset({"neighbourhood.household_scale", "neighbourhood.dt_light_scale"})
# outage_sampled draws its outages from the events ranges (the other outage families replay fixed windows or
# disable outages, so the sampled outage parameters have no effect there).
FULL_FAMILIES = ("hot_evening", "outage_2h", "outage_6h_30kwh_busbar", "outage_sampled")
FAST_FAMILIES = ("smoke",)
FULL_CONTROLLERS = ("no_control", "fixed_threshold", "tariff_dr", "battery_only", "dt_guardian", "oracle")
FAST_CONTROLLERS = ("no_control", "dt_guardian")
REFERENCE = "no_control"
CANDIDATE = "dt_guardian"
BASELINES = ("fixed_threshold", "tariff_dr", "battery_only")
BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261207
ALPHA = 0.05
EXACT_MAX_N = 25  # exact Wilcoxon distribution up to this many non-zero pairs (no ties)
SAMPLING_POLICY = "uniform-v1"
MAX_REDRAWS = 1000
# Leaves the scenarios decide, never sampled: battery size, battery topology, thermal profile.
DESIGN_FIXED = ("bess.energy_kwh", "bess.topology", "transformer.thermal_profile")
NOT_AN_INPUT_PREFIX = "calibration target (not an input)"
INTEGER_UNITS = frozenset({"steps", "trees", "leaves", "count"})
NEGATIVE_ALLOWED = frozenset({"temp_coeff_per_c"})
FRACTION_NAME = re.compile(r"(^pf|_pf$|^eta_|^soc_|^derate$|^ar1_phi$|probability$|_prob$|fraction$|share$)")
# Joint constraints a draw must satisfy: each mirrors a simulator validation or a physical ordering.
# A draw that violates one is redrawn from the same stream. A constraint applies only when all its paths are
# sampled.
CONSTRAINTS: tuple[tuple[tuple[str, ...], str, Callable[[dict[str, Any]], bool]], ...] = (
    (
        ("bess.soc_min", "bess.soc_init"),
        "soc_min < soc_init",
        lambda d: d["bess.soc_min"] < d["bess.soc_init"],
    ),
    (
        ("bess.soc_init", "bess.soc_max"),
        "soc_init < soc_max",
        lambda d: d["bess.soc_init"] < d["bess.soc_max"],
    ),
    (
        ("load_model.cooling_t_threshold_c", "load_model.cooling_t_saturation_c"),
        "cooling threshold < saturation",
        lambda d: d["load_model.cooling_t_threshold_c"] < d["load_model.cooling_t_saturation_c"],
    ),
    (
        ("forecasting.train_fraction", "forecasting.calibration_fraction"),
        "train + calibration < 1 (the test split is non-empty)",
        lambda d: d["forecasting.train_fraction"] + d["forecasting.calibration_fraction"] < 1.0,
    ),
)
KEY_METRICS = tuple(c.key for c in H.TABLE_COLUMNS)
BETTER = {c.key: c.better for c in H.TABLE_COLUMNS}
LABEL = {c.key: c.label.replace("**", "") for c in H.TABLE_COLUMNS}
FORMAT = {c.key: c.fmt for c in H.TABLE_COLUMNS}
SAMPLE_COLUMNS = (
    "sample",
    "scenario",
    "controller",
    "forecaster",
    "seed",
    "spec_sha256",
    "optimiser_fallback_events_n",
)
SHARD_MANIFEST = H.SHARD_MANIFEST
CELL_DIR = H.CELL_DIR
VOLATILE_MANIFEST_KEYS = ("total_runtime_s", "workers", "cpu_count", "merged_from")


class MergeError(ValueError):
    """Shard outputs that cannot be merged into one complete Monte Carlo run."""


# ---------------------------------------------------------------------------- sampling


@dataclass(frozen=True)
class Parameter:
    """One sampled leaf: the dotted path, its sampling range, integer flag and physical bounds."""

    path: str
    lo: float
    hi: float
    integer: bool
    bound_lo: float
    bound_hi: float


def physical_bounds(path: str, unit: str) -> tuple[float, float]:
    """The physical bounds a draw must respect, from the leaf's unit and name."""
    name = path.rsplit(".", 1)[-1]
    if "%" in unit:
        return 0.0, 100.0
    if unit == "0-1" or FRACTION_NAME.search(name):
        return 0.0, 1.0
    if name in NEGATIVE_ALLOWED:
        return -math.inf, math.inf
    return 0.0, math.inf


def _minutes(text: str) -> int:
    hours, minutes = text.strip().split(":")
    return int(hours) * 60 + int(minutes)


def window_caps(cfg: dict[str, Any]) -> dict[str, float]:
    """Physical caps from the schedule: a pump's daily run must fit inside one business-as-usual window.

    ``pumps.bau_windows`` lists the windows; each pump runs ``daily_run_h`` from its window start, so the run
    cannot
    exceed the shortest window (4 h for the register's two 4 h windows).
    """
    if "pumps" not in cfg or "bau_windows" not in cfg["pumps"]:
        return {}
    lengths = []
    for part in str(cfg["pumps"]["bau_windows"]["value"]).split(","):
        start, end = (_minutes(x) for x in part.split("-"))
        lengths.append((end - start) % (24 * 60))
    return {"pumps.daily_run_h": min(lengths) / 60.0}


UNCERTAINTY_FILE = repo_root() / "config" / "mc_uncertainty.yaml"
NOT_DECLARED = "not in the declared uncertainty set (config/mc_uncertainty.yaml); held at its value"


def load_declared(path: Path = UNCERTAINTY_FILE) -> list[str]:
    """The declared uncertainty set: the leaf paths in ``config/mc_uncertainty.yaml``, in file order.

    Every entry needs a ``path`` and a non-empty ``reason``; duplicates are refused.
    """
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    paths: list[str] = []
    for entry in data.get("declared") or []:
        if not isinstance(entry, dict) or not entry.get("path") or not str(entry.get("reason", "")).strip():
            raise ValueError(f"{path}: every entry needs a path and a reason, got {entry!r}")
        paths.append(str(entry["path"]))
    if len(set(paths)) != len(paths):
        raise ValueError(f"{path}: duplicate path in the declared uncertainty set")
    return paths


def sampled_parameters(
    cfg: dict[str, Any] | None = None,
    excluded: Sequence[str] = DESIGN_FIXED,
    declared: Sequence[str] | None = None,
) -> tuple[list[Parameter], dict[str, str]]:
    """The declared leaves, in declared order, and every other ranged leaf with the reason it is not drawn.

    Only the declared set is drawn. A declared leaf must exist, carry a non-null range and not be fixed by
    the scenario design; otherwise this raises. A range is intersected with the physical caps of
    :func:`window_caps`; the cap is the only change to a range.
    """
    cfg = load_assumptions() if cfg is None else cfg
    declared_paths = load_declared() if declared is None else list(declared)
    fixed = set(excluded)
    caps = window_caps(cfg)
    leaves = dict(iter_leaves(cfg))
    params: list[Parameter] = []
    skipped: dict[str, str] = {}
    for path, leaf in leaves.items():
        if leaf.get("range") is not None and path not in declared_paths:
            skipped[path] = NOT_DECLARED
    for path in declared_paths:
        if path not in leaves:
            raise ValueError(f"{path}: declared for Monte Carlo but is not a leaf of config/assumptions.yaml")
        leaf = leaves[path]
        bounds = leaf.get("range")
        if bounds is None:
            raise ValueError(
                f"{path}: declared for Monte Carlo but has no range; give it a sourced range in "
                "config/assumptions.yaml or remove it from config/mc_uncertainty.yaml"
            )
        if path in fixed:
            raise ValueError(f"{path}: declared for Monte Carlo but fixed by the scenario design")
        if str(leaf.get("source", "")).startswith(NOT_AN_INPUT_PREFIX):
            raise ValueError(f"{path}: declared for Monte Carlo but is a calibration target, not an input")
        lo, hi = float(bounds[0]), float(bounds[1])
        if path in caps:
            hi = min(hi, caps[path])
        if not isinstance(leaf["value"], (int, float)) or isinstance(leaf["value"], bool):
            raise ValueError(f"{path}: a ranged leaf must have a numeric value")
        if not lo <= hi:
            raise ValueError(f"{path}: range [{lo}, {hi}] is not ordered")
        bound_lo, bound_hi = physical_bounds(path, str(leaf["unit"]))
        if lo < bound_lo or hi > bound_hi:
            raise ValueError(
                f"{path}: range [{lo}, {hi}] is outside the physical bounds [{bound_lo}, {bound_hi}]"
            )
        params.append(Parameter(path, lo, hi, str(leaf["unit"]) in INTEGER_UNITS, bound_lo, bound_hi))
    return params, skipped


@functools.lru_cache(maxsize=1)
def _nominal_values() -> Mapping[str, Any]:
    """Every leaf's point value, for the joint constraints of a leaf that is not drawn.

    Read-only: the result is cached, so a caller that mutated it would change every later call. Merge it
    into a new dict (``{**_nominal_values(), **draw}``) instead.
    """
    return MappingProxyType({path: leaf["value"] for path, leaf in iter_leaves(load_assumptions())})


def scenario_fixed_paths(families: Sequence[str]) -> list[str]:
    """Design leaves plus every leaf that any family fixes in its own ``overrides`` (never sampled)."""
    paths = set(DESIGN_FIXED)
    for name in families:
        _, spec = H.scenario_spec(name, fast=False)
        paths |= set(spec.get("overrides", {}))
    return sorted(paths)


def sample_seed(master: int, sample: int) -> int:
    """The scenario seed of sample ``sample``: shared by every family and controller of that sample."""
    return int(make_rng(master, "montecarlo", "seed", str(sample)).integers(1, 2**31 - 1))


def _order_pairs(draw: dict[str, float | int], paths: set[str]) -> None:
    for path in list(draw):
        if path.endswith("_lo") and path[:-3] + "_hi" in paths:
            high = path[:-3] + "_hi"
            low_value, high_value = sorted((draw[path], draw[high]))
            draw[path], draw[high] = low_value, high_value


def constraints_hold(draw: dict[str, Any]) -> bool:
    """True when every joint constraint whose paths are all present in ``draw`` holds."""
    return all(predicate(draw) for paths, _, predicate in CONSTRAINTS if all(p in draw for p in paths))


def draw_sample(params: Sequence[Parameter], master: int, sample: int) -> dict[str, float | int]:
    """One parameter draw for sample ``sample``. Deterministic: the stream depends only on (master,
    sample)."""
    gen = make_rng(master, "montecarlo", "draw", str(sample))
    paths = {p.path for p in params}
    for _ in range(MAX_REDRAWS):
        draw: dict[str, float | int] = {}
        for p in params:
            if p.integer:
                draw[p.path] = int(gen.integers(int(p.lo), int(p.hi) + 1))
            else:
                draw[p.path] = float(gen.uniform(p.lo, p.hi))
        _order_pairs(draw, paths)
        if constraints_hold({**_nominal_values(), **draw}):
            return draw
    raise RuntimeError(f"sample {sample}: no draw satisfied the constraints in {MAX_REDRAWS} tries")


def sample_plan(grid: dict[str, Any]) -> tuple[list[Parameter], dict[str, str], list[tuple[int, int, dict]]]:
    """Parameters, excluded leaves and ``(sample, seed, draw)`` for every sample of a grid."""
    params, skipped = sampled_parameters(excluded=scenario_fixed_paths(grid["families"]))
    plan = []
    for k in range(grid["samples"]):
        plan.append((k, sample_seed(grid["master_seed"], k), draw_sample(params, grid["master_seed"], k)))
    return params, skipped, plan


def mc_grid(
    *,
    fast: bool,
    samples: int,
    families: Sequence[str],
    controllers: Sequence[str],
    master_seed: int = MASTER_SEED,
) -> dict[str, Any]:
    """The grid a shard or a merge must reproduce."""
    if samples < 1:
        raise ValueError("samples must be at least 1")
    if not families or not controllers:
        raise ValueError("need at least one family and one controller")
    return {
        "fast": bool(fast),
        "samples": int(samples),
        "families": list(families),
        "controllers": list(controllers),
        "master_seed": int(master_seed),
        "sampling": SAMPLING_POLICY,
    }


def build_cells(grid: dict[str, Any]) -> tuple[list[tuple[int, H.Cell]], list[str], dict[str, str]]:
    """Cells in canonical order (sample-major, then family, then controller), each with its sample index.

    Returns ``(cells, parameter paths, excluded leaves)``. Every family and controller of sample ``k`` runs
    the same
    draw and the same seed.
    """
    params, skipped, plan = sample_plan(grid)
    families = {name: H.scenario_spec(name, fast=False)[1] for name in grid["families"]}
    cells: list[tuple[int, H.Cell]] = []
    for sample, seed, draw in plan:
        for name in grid["families"]:
            for controller in grid["controllers"]:
                spec = H.cell_spec(families[name], controller, "scenario")  # MC: scenario's own forecaster
                spec["overrides"] = {**families[name].get("overrides", {}), **draw}
                spec["seed"] = seed
                cells.append((sample, H.Cell(name, controller, spec)))
    return cells, [p.path for p in params], skipped


def draws_rows(grid: dict[str, Any], paths: Sequence[str]) -> list[dict[str, Any]]:
    """One row per sample: the sample index, its seed and its draw."""
    _, _, plan = sample_plan(grid)
    return [{"sample": k, "seed": seed, **{path: draw[path] for path in paths}} for k, seed, draw in plan]


# ---------------------------------------------------------------------------- statistics


def bootstrap_ci(
    values: Sequence[float],
    statistic: str = "mean",
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
    alpha: float = ALPHA,
) -> tuple[float, float]:
    """Percentile bootstrap CI of the mean or the median. NaN values must be removed first."""
    if statistic not in {"mean", "median"}:
        raise ValueError(f"unknown statistic {statistic!r}")
    x = np.asarray(values, dtype=float)
    if x.size == 0:
        return math.nan, math.nan
    gen = np.random.default_rng(seed)
    idx = gen.integers(0, x.size, size=(resamples, x.size))
    stats = x[idx].mean(axis=1) if statistic == "mean" else np.median(x[idx], axis=1)
    lo, hi = np.quantile(stats, [alpha / 2, 1 - alpha / 2])
    return float(lo), float(hi)


def _average_ranks(a: np.ndarray) -> np.ndarray:
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(a.size, dtype=float)
    sorted_a = a[order]
    start = 0
    while start < a.size:
        stop = start
        while stop + 1 < a.size and sorted_a[stop + 1] == sorted_a[start]:
            stop += 1
        ranks[order[start : stop + 1]] = (start + stop) / 2 + 1
        start = stop + 1
    return ranks


def _exact_two_sided(w_plus: float, n: int) -> float:
    """Exact two-sided p of the Wilcoxon statistic W+ for n untied ranks 1..n (all 2^n sign patterns)."""
    total_sum = n * (n + 1) // 2
    ways = np.zeros(total_sum + 1)
    ways[0] = 1.0
    for rank in range(1, n + 1):
        shifted = np.zeros_like(ways)
        shifted[rank:] = ways[:-rank]
        ways = ways + shifted
    count = 2.0**n
    w = int(round(w_plus))
    p_lower = ways[: w + 1].sum() / count
    p_upper = ways[w:].sum() / count
    return min(1.0, 2 * min(p_lower, p_upper))


def wilcoxon_signed_rank(diffs: Sequence[float]) -> dict[str, Any]:
    """Wilcoxon signed-rank test of paired differences (positive = first sample larger).

    NaN and exactly-zero differences are dropped (Wilcox's zero method). Exact when there are at most
    :data:`EXACT_MAX_N` non-zero differences and no ties in their absolute values; otherwise the normal
    approximation with tie correction and continuity correction. Returns W+, W-, the two-sided p and the
    method.
    """
    d = np.asarray(diffs, dtype=float)
    d = d[~np.isnan(d)]
    d = d[d != 0]
    n = int(d.size)
    if n == 0:
        return {
            "n": 0,
            "w_plus": math.nan,
            "w_minus": math.nan,
            "p_two_sided": 1.0,
            "method": "no non-zero pairs",
        }
    ranks = _average_ranks(np.abs(d))
    w_plus = float(ranks[d > 0].sum())
    w_minus = float(ranks[d < 0].sum())
    absolute = np.abs(d)
    _, counts = np.unique(absolute, return_counts=True)
    has_ties = bool(np.any(counts > 1))
    if n <= EXACT_MAX_N and not has_ties:
        p = _exact_two_sided(w_plus, n)
        method = "exact"
    else:
        mean = n * (n + 1) / 4
        variance = n * (n + 1) * (2 * n + 1) / 24 - float(np.sum(counts.astype(float) ** 3 - counts)) / 48
        if variance <= 0:
            p = 1.0
        else:
            z = (w_plus - mean - 0.5 * float(np.sign(w_plus - mean))) / sqrt(variance)
            p = min(1.0, erfc(abs(z) / sqrt(2)))
        method = "normal approximation (tie-corrected, continuity-corrected)"
    return {"n": n, "w_plus": w_plus, "w_minus": w_minus, "p_two_sided": float(p), "method": method}


def rank_biserial(w_plus: float, w_minus: float) -> float:
    """Rank-biserial correlation of a signed-rank test: +1 when every non-zero difference is positive."""
    total = w_plus + w_minus
    if not total > 0:
        return math.nan
    return (w_plus - w_minus) / total


def sign_test(diffs: Sequence[float]) -> dict[str, Any]:
    """Two-sided exact sign test of paired differences; zeros and NaNs are dropped and counted."""
    d = np.asarray(diffs, dtype=float)
    d = d[~np.isnan(d)]
    wins = int(np.sum(d > 0))
    losses = int(np.sum(d < 0))
    ties = int(np.sum(d == 0))
    n = wins + losses
    if n == 0:
        p = 1.0
    else:
        k = min(wins, losses)
        p = min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2.0**n)
    return {"n": n, "wins": wins, "losses": losses, "ties": ties, "p_two_sided": float(p)}


def holm_adjust(pvalues: Sequence[float]) -> list[float]:
    """Holm step-down adjusted p-values, in the input order."""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    adjusted = [1.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, (m - rank) * float(pvalues[i]))
        adjusted[i] = min(1.0, running)
    return adjusted


# ---------------------------------------------------------------------------- rows and tables


def _plain(value_: Any) -> Any:
    if isinstance(value_, bool):
        return value_
    if isinstance(value_, np.integer):
        return int(value_)
    if isinstance(value_, np.floating):
        return float(value_)
    return value_


def _row(sample: int, result: dict[str, Any]) -> dict[str, Any]:
    """One samples.csv row from one cell result (the same function for unsharded and merged runs)."""
    row: dict[str, Any] = {
        "sample": sample,
        "scenario": result["scenario"],
        "controller": result["controller"],
        "forecaster": result["forecaster"],
        "seed": int(result["seed"]),
        "spec_sha256": result["spec_sha256"],
        "optimiser_fallback_events_n": int(result["optimiser_fallback_events_n"]),
    }
    for key in M.METRICS:
        row[key] = _plain(result["metrics"][key])
    return row


def samples_csv(rows: list[dict[str, Any]]) -> str:
    header = [*SAMPLE_COLUMNS, *M.METRICS]
    return _csv(header, [[row[c] for c in header] for row in rows])


def draws_csv(rows: list[dict[str, Any]], paths: Sequence[str]) -> str:
    header = ["sample", "seed", *paths]
    return _csv(header, [[row[c] for c in header] for row in rows])


def _index(rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[int, dict[str, Any]]]:
    table: dict[tuple[str, str], dict[int, dict[str, Any]]] = {}
    for row in rows:
        table.setdefault((row["scenario"], row["controller"]), {})[row["sample"]] = row
    return table


def _aligned(
    a: dict[int, dict[str, Any]], b: dict[int, dict[str, Any]], key: str
) -> tuple[np.ndarray, np.ndarray]:
    xs, ys = [], []
    for sample in sorted(set(a) & set(b)):
        x, y = a[sample].get(key), b[sample].get(key)
        if (
            isinstance(x, (int, float))
            and isinstance(y, (int, float))
            and not (math.isnan(x) or math.isnan(y))
        ):
            xs.append(float(x))
            ys.append(float(y))
    return np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)


def _improvement(candidate: np.ndarray, other: np.ndarray, key: str) -> np.ndarray:
    """Positive = the candidate is better on ``key`` (direction-aware)."""
    diff = candidate - other
    return diff if BETTER[key] == "higher" else -diff


def _values(index, family: str, controller: str, key: str) -> np.ndarray:
    rows = index.get((family, controller), {})
    values = [
        float(r[key])
        for r in rows.values()
        if isinstance(r.get(key), (int, float)) and not math.isnan(r[key])
    ]
    return np.asarray(values, dtype=float)


def _fmt(value: float, fmt: str = ".3f") -> str:
    return "n/a" if value is None or (isinstance(value, float) and math.isnan(value)) else format(value, fmt)


def _p(value: float) -> str:
    return "n/a" if math.isnan(value) else format(value, ".3g")


def _best_baseline(index, family: str, key: str, controllers: Sequence[str]) -> str | None:
    best_name, best_mean = None, None
    for name in BASELINES:
        if name not in controllers:
            continue
        values = _values(index, family, name, key)
        if values.size == 0:
            continue
        mean = float(values.mean())
        better = best_mean is None or (mean > best_mean if BETTER[key] == "higher" else mean < best_mean)
        if better:
            best_name, best_mean = name, mean
    return best_name


def _comparisons(index, families, controllers) -> list[dict[str, Any]]:
    """Every paired test of the summary, before the Holm correction."""
    tests: list[dict[str, Any]] = []
    for family in families:
        for key in KEY_METRICS:
            pairs = []
            if CANDIDATE in controllers and REFERENCE in controllers:
                pairs.append((CANDIDATE, REFERENCE, "vs no_control"))
            best = _best_baseline(index, family, key, controllers)
            if CANDIDATE in controllers and best is not None:
                pairs.append((CANDIDATE, best, f"vs best baseline ({best})"))
            if REFERENCE in controllers:
                pairs += [(b, REFERENCE, "baseline vs no_control") for b in BASELINES if b in controllers]
            for name, other, label in pairs:
                a, b = _aligned(index.get((family, name), {}), index.get((family, other), {}), key)
                improvement = _improvement(a, b, key)
                signed = sign_test(improvement)
                wilcoxon = wilcoxon_signed_rank(improvement)
                ci = (
                    bootstrap_ci(improvement[~np.isnan(improvement)], "median")
                    if improvement.size
                    else (math.nan, math.nan)
                )
                tests.append(
                    {
                        "family": family,
                        "metric": key,
                        "comparison": label,
                        "candidate": name,
                        "other": other,
                        "n": int(improvement.size),
                        "median_improvement": float(np.median(improvement)) if improvement.size else math.nan,
                        "median_ci": ci,
                        "sign": signed,
                        "wilcoxon": wilcoxon,
                        "effect": rank_biserial(wilcoxon["w_plus"], wilcoxon["w_minus"]),
                    }
                )
    holm = holm_adjust(
        [t["wilcoxon"]["p_two_sided"] for t in tests] + [t["sign"]["p_two_sided"] for t in tests]
    )
    count = len(tests)
    for i, test in enumerate(tests):
        test["holm_wilcoxon"] = holm[i]
        test["holm_sign"] = holm[count + i]
    return tests


def render_summary(rows: list[dict[str, Any]], info: dict[str, Any]) -> str:
    """``summary.md`` from the rows of ``samples.csv`` and the grid facts in ``info`` only."""
    index = _index(rows)
    families, controllers = info["families"], info["controllers"]
    lines = [
        "# Monte Carlo summary (#115)",
        "",
        "<!-- Generated by `python -m dtg.experiments.montecarlo` from samples.csv "
        "(src/dtg/experiments/montecarlo.py). Do not edit by hand. -->",
        "",
        "SYNTHETIC loads, weather noise and forecast errors: simulation results, not field measurements. "
        "The draws span the `range` of each leaf in config/assumptions.yaml; they are not validated "
        "distributions.",
        "",
        "## Design",
        "",
        f"- Mode: {info['mode']}. Samples per family: {info['samples']} (master seed {info['master_seed']}, "
        f"sampling `{info['sampling']}`).",
        f"- Families: {', '.join(families)}. Controllers: {', '.join(controllers)}.",
        f"- Declared uncertain leaves (config/mc_uncertainty.yaml): {len(info['parameters'])}. Other leaves "
        f"held at their value, including {len(info['excluded'])} with a range (listed in manifest.json).",
        "- Physical caps: pumps.daily_run_h is capped at the shortest BAU window (4 h); no other range is "
        "changed.",
        "- Joint constraints (redraw): soc_min < soc_init < soc_max (soc_min and soc_max at their values); "
        "cooling threshold < saturation; train + calibration < 1.",
        "- Paired: sample k has one parameter draw and one scenario seed, shared by every family and "
        "controller.",
        "- Best baseline, per family and metric: the baseline with the best mean (direction-aware) over the "
        "same samples the test uses, so the choice favours the baseline.",
        "- Paired tests: Wilcoxon signed-rank (exact up to 25 non-zero pairs without ties, else normal "
        "approximation) and two-sided exact sign test. Holm-corrected over all tests in this summary. "
        "Improvement "
        "> 0 means the first controller is better on that metric. Rank-biserial r = (W+ - W-)/(W+ + W-).",
        f"- Intervals: percentile bootstrap, {BOOTSTRAP_RESAMPLES} resamples, seed {BOOTSTRAP_SEED}, 95 %.",
        "",
        "## Descriptive statistics",
        "",
    ]
    for family in families:
        lines += [f"### {family}", ""]
        for key in KEY_METRICS:
            lines += [
                f"**{LABEL[key]}** (better: {BETTER[key]})",
                "",
                "| Controller | n | Mean [95 % CI] | Median [95 % CI] |",
                "|---|---:|---:|---:|",
            ]
            for controller in controllers:
                values = _values(index, family, controller, key)
                if values.size == 0:
                    lines.append(f"| {controller} | 0 | n/a | n/a |")
                    continue
                m_lo, m_hi = bootstrap_ci(values, "mean")
                d_lo, d_hi = bootstrap_ci(values, "median")
                fmt = FORMAT[key]
                lines.append(
                    f"| {controller} | {values.size} | {_fmt(float(values.mean()), fmt)} "
                    f"[{_fmt(m_lo, fmt)}, {_fmt(m_hi, fmt)}] | {_fmt(float(np.median(values)), fmt)} "
                    f"[{_fmt(d_lo, fmt)}, {_fmt(d_hi, fmt)}] |"
                )
            lines.append("")
    tests = _comparisons(index, families, controllers)
    lines += [
        "## Paired tests",
        "",
        "Candidate is "
        f"`{CANDIDATE}`; reference is `{REFERENCE}`. `better/worse/tie` counts samples where the first "
        "controller is better, worse or equal on that metric.",
        "",
        "| Family | Metric | Comparison | n | Median improvement [95 % CI] | better/worse/tie | r | p "
        "Wilcoxon | p sign | p Holm (Wilcoxon) | p Holm (sign) |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for t in tests:
        fmt = FORMAT[t["metric"]]
        lo, hi = t["median_ci"]
        sign = t["sign"]
        lines.append(
            f"| {t['family']} | {t['metric']} | {t['candidate']} {t['comparison']} | {t['n']} | "
            f"{_fmt(t['median_improvement'], fmt)} [{_fmt(lo, fmt)}, {_fmt(hi, fmt)}] | "
            f"{sign['wins']}/{sign['losses']}/{sign['ties']} | {_fmt(t['effect'], '.2f')} | "
            f"{_p(t['wilcoxon']['p_two_sided'])} | {_p(sign['p_two_sided'])} | "
            f"{_p(t['holm_wilcoxon'])} | {_p(t['holm_sign'])} |"
        )
    lines += [
        "",
        "## Win rates",
        "",
        f"Fraction of samples in which `{CANDIDATE}` is strictly better than each comparator "
        "(ties are not wins).",
        "",
        "| Family | Metric | vs no_control | vs fixed_threshold | vs tariff_dr | vs battery_only |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for family in families:
        for key in KEY_METRICS:
            cells = []
            for other in (REFERENCE, *BASELINES):
                if CANDIDATE not in controllers or other not in controllers:
                    cells.append("n/a")
                    continue
                a, b = _aligned(index.get((family, CANDIDATE), {}), index.get((family, other), {}), key)
                improvement = _improvement(a, b, key)
                cells.append(_fmt(float(np.mean(improvement > 0)), ".2f") if improvement.size else "n/a")
            lines.append(f"| {family} | {key} | " + " | ".join(cells) + " |")
    lines += ["", "Samples where a comparator is missing from the grid show n/a.", ""]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------- running and writing


def _workers() -> int:
    raw = os.environ.get("MC_WORKERS", "").strip()
    if raw:
        workers = int(raw)
        if workers < 1:
            raise ValueError("MC_WORKERS must be at least 1")
        return workers
    return H._workers()


def shard_dir_name(shard: tuple[int, int]) -> str:
    return H.shard_name(shard)


def make_info(grid: dict[str, Any], paths: Sequence[str], skipped: dict[str, str]) -> dict[str, Any]:
    return {
        "mode": "fast" if grid["fast"] else "full",
        "samples": grid["samples"],
        "master_seed": grid["master_seed"],
        "sampling": grid["sampling"],
        "families": grid["families"],
        "controllers": grid["controllers"],
        "parameters": list(paths),
        "excluded": dict(sorted(skipped.items())),
    }


def write_outputs(
    rows: list[dict[str, Any]],
    draws: list[dict[str, Any]],
    info: dict[str, Any],
    out_dir: Path,
    manifest: dict[str, Any],
) -> dict[str, str]:
    """Write samples.csv, draws.csv, summary.md and manifest.json. Returns the SHA-256 of each table."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tables = {
        "samples.csv": samples_csv(rows),
        "draws.csv": draws_csv(draws, info["parameters"]),
        "summary.md": render_summary(rows, info),
    }
    for name, text in tables.items():
        (out_dir / name).write_text(text, encoding="utf-8")
    hashes = {name: _text_sha256(text) for name, text in tables.items()}
    (out_dir / "manifest.json").write_text(
        json.dumps({**manifest, "outputs": hashes}, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return hashes


def _manifest(
    *,
    grid: dict[str, Any],
    cells_meta: list[dict[str, Any]],
    git: tuple[str, bool],
    dirty_allowed: bool,
    workers: int,
    cpu_count: int | None,
    total_runtime_s: float,
    env: dict[str, Any],
    info: dict[str, Any],
    merged_from: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    sha, dirty = git
    manifest: dict[str, Any] = {
        "generator": "dtg.experiments.montecarlo",
        "mode": info["mode"],
        "results_version": H.RESULTS_VERSION + ("-fast" if grid["fast"] else ""),
        "grid": grid,
        "git_sha": sha,
        "git_dirty": dirty,
        "git_dirty_allowed": bool(dirty and dirty_allowed),
        "workers": workers,
        "cpu_count": cpu_count,
        **{key: env[key] for key in H.ENVIRONMENT_KEYS},
        "parameters": info["parameters"],
        "excluded": info["excluded"],
        "cells": cells_meta,
        "total_runtime_s": round(total_runtime_s, 3),
    }
    if merged_from is not None:
        manifest["merged_from"] = merged_from
    return manifest


def _cell_meta(sample: int, result: dict[str, Any], index: int) -> dict[str, Any]:
    return {
        "index": index,
        "sample": sample,
        "scenario": result["scenario"],
        "controller": result["controller"],
        "spec_sha256": result["spec_sha256"],
        "seed": int(result["seed"]),
        "runtime_s": round(result["runtime_s"], 3),
    }


def run_and_write(
    grid: dict[str, Any], out_dir: Path, *, git: tuple[str, bool], allow_dirty: bool, workers: int
) -> dict[str, Any]:
    """Run every cell of a grid and write the four outputs."""
    started = time.perf_counter()
    cells, paths, skipped = build_cells(grid)
    results = H.run_grid([cell for _, cell in cells], workers)
    rows = [_row(sample, result) for (sample, _), result in zip(cells, results, strict=True)]
    meta = [
        _cell_meta(sample, result, i)
        for i, ((sample, _), result) in enumerate(zip(cells, results, strict=True))
    ]
    info = make_info(grid, paths, skipped)
    manifest = _manifest(
        grid=grid,
        cells_meta=meta,
        git=git,
        dirty_allowed=allow_dirty,
        workers=workers,
        cpu_count=os.cpu_count(),
        total_runtime_s=time.perf_counter() - started,
        env=H.environment_info(),
        info=info,
    )
    write_outputs(rows, draws_rows(grid, paths), info, out_dir, manifest)
    return manifest


def run_shard_and_write(
    grid: dict[str, Any],
    shard: tuple[int, int],
    out_dir: Path,
    *,
    git: tuple[str, bool],
    allow_dirty: bool,
    workers: int,
) -> dict[str, Any]:
    """Run one shard of a grid: per-cell JSON files and a shard manifest, no final tables."""
    started = time.perf_counter()
    cells, paths, skipped = build_cells(grid)
    selected = H.shard_items(cells, shard)
    results = H.run_grid([cell for _, (_, cell) in selected], workers)
    sha, dirty = git
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / CELL_DIR).mkdir(exist_ok=True)
    entries = []
    for (index, (sample, _)), result in zip(selected, results, strict=True):
        name = f"{index:05d}.json"
        payload = {"index": index, "sample": sample, **result}
        (out_dir / CELL_DIR / name).write_text(
            json.dumps(payload, indent=2, default=H._json_default) + "\n", encoding="utf-8"
        )
        entries.append(
            {
                "index": index,
                "sample": sample,
                "scenario": result["scenario"],
                "controller": result["controller"],
                "spec_sha256": result["spec_sha256"],
                "file": f"{CELL_DIR}/{name}",
            }
        )
    manifest = {
        "generator": "dtg.experiments.montecarlo",
        "role": "shard",
        "shard": {"index": shard[0], "count": shard[1]},
        "grid": grid,
        "mode": "fast" if grid["fast"] else "full",
        "results_version": H.RESULTS_VERSION + ("-fast" if grid["fast"] else ""),
        "git_sha": sha,
        "git_dirty": dirty,
        "git_dirty_allowed": bool(dirty and allow_dirty),
        "workers": workers,
        "cpu_count": os.cpu_count(),
        **H.environment_info(),
        "parameters": paths,
        "excluded": dict(sorted(skipped.items())),
        "cells": entries,
        "total_runtime_s": round(time.perf_counter() - started, 3),
    }
    (out_dir / SHARD_MANIFEST).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def merge_shards(shard_dirs: list[Path], out_dir: Path | None = None) -> dict[str, str]:
    """Merge shard directories into the outputs of the full grid. Raises :class:`MergeError` on any
    mismatch."""
    if not shard_dirs:
        raise MergeError("merge needs at least one shard directory")
    loaded: list[tuple[Path, dict[str, Any]]] = []
    for directory in shard_dirs:
        path = directory / SHARD_MANIFEST
        if not path.is_file():
            raise MergeError(f"{directory}: no {SHARD_MANIFEST} (shard unfinished or not downloaded)")
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("role") != "shard" or manifest.get("generator") != "dtg.experiments.montecarlo":
            raise MergeError(f"{directory}: {SHARD_MANIFEST} is not a Monte Carlo shard manifest")
        loaded.append((directory, manifest))

    first_dir, first = loaded[0]
    grid, count = first["grid"], first["shard"]["count"]
    for directory, manifest in loaded:
        for key in ("generator", "git_sha", "grid", "parameters", *H.ENVIRONMENT_KEYS):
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

    cells, paths, skipped = build_cells(grid)
    if paths != first["parameters"]:
        raise MergeError("sampled parameters differ from this checkout's register")
    results: dict[int, dict[str, Any]] = {}
    for directory, manifest in loaded:
        shard_index = manifest["shard"]["index"]
        for entry in manifest["cells"]:
            k = entry["index"]
            if k % count != shard_index:
                raise MergeError(f"{directory}: cell {k} does not belong to shard {shard_index}/{count}")
            if not 0 <= k < len(cells):
                raise MergeError(f"{directory}: cell {k} is outside the grid of {len(cells)} cells")
            if k in results:
                raise MergeError(f"cell {k} is present in more than one shard")
            sample, want = cells[k]
            if (entry["sample"], entry["scenario"], entry["controller"]) != (
                sample,
                want.scenario,
                want.controller,
            ):
                raise MergeError(
                    f"{directory}: cell {k} is not sample {sample} {want.scenario}/{want.controller}"
                )
            if entry["spec_sha256"] != H.spec_sha256(want.spec):
                raise MergeError(f"{directory}: cell {k} spec hash differs from this checkout's grid")
            payload = json.loads((directory / entry["file"]).read_text(encoding="utf-8"))
            if payload.pop("index", None) != k or payload["spec_sha256"] != entry["spec_sha256"]:
                raise MergeError(f"{directory}: cell file {entry['file']} disagrees with the shard manifest")
            payload.pop("sample", None)
            results[k] = payload
    absent = [k for k in range(len(cells)) if k not in results]
    if absent:
        raise MergeError(f"{len(absent)} cells absent from the shards, first {absent[:10]}")

    ordered = [results[k] for k in range(len(cells))]
    rows = [_row(sample, result) for (sample, _), result in zip(cells, ordered, strict=True)]
    meta = [
        _cell_meta(sample, result, i)
        for i, ((sample, _), result) in enumerate(zip(cells, ordered, strict=True))
    ]
    by_index = sorted(loaded, key=lambda item: item[1]["shard"]["index"])
    merged_from = [
        {
            "shard": m["shard"],
            "dir": d.name,
            "workers": m["workers"],
            "cpu_count": m["cpu_count"],
            "total_runtime_s": m["total_runtime_s"],
        }
        for d, m in by_index
    ]
    info = make_info(grid, paths, skipped)
    manifest = _manifest(
        grid=grid,
        cells_meta=meta,
        git=(first["git_sha"], any(m["git_dirty"] for _, m in loaded)),
        dirty_allowed=any(m["git_dirty_allowed"] for _, m in loaded),
        workers=H._common([m["workers"] for _, m in loaded]),
        cpu_count=H._common([m["cpu_count"] for _, m in loaded]),
        total_runtime_s=sum(m["total_runtime_s"] for _, m in loaded),
        env={key: first[key] for key in H.ENVIRONMENT_KEYS},
        info=info,
        merged_from=merged_from,
    )
    target = out_dir if out_dir is not None else default_out(repo_root(), grid["fast"])
    return write_outputs(rows, draws_rows(grid, paths), info, target, manifest)


def default_out(root: Path, fast: bool, shard: tuple[int, int] | None = None) -> Path:
    base = root / "results" / "mc" / ("fast" if fast else "")
    return base if shard is None else base / shard_dir_name(shard)


def merge_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m dtg.experiments.montecarlo merge")
    parser.add_argument(
        "dirs", nargs="+", type=Path, help="shard directories (each holds shard_manifest.json)"
    )
    parser.add_argument(
        "--out", type=Path, help="output directory (default: results/mc/ or results/mc/fast/)"
    )
    args = parser.parse_args(argv)
    try:
        merge_shards(args.dirs, args.out)
    except MergeError as exc:
        print(f"merge refused: {exc}", file=sys.stderr)
        return 1
    print(f"merged {len(args.dirs)} shards into {args.out or 'the default Monte Carlo directory'}")
    return 0


def _csv_list(text: str | None, default: Sequence[str]) -> tuple[str, ...]:
    if text is None or not text.strip():
        return tuple(default)
    return tuple(part.strip() for part in text.split(",") if part.strip())


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["merge"]:
        return merge_main(argv[1:])
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--out", help="output directory (default: results/mc/, results/mc/fast/ with MC_FAST=1)"
    )
    parser.add_argument("--shard", help="run only shard i/N (0-based); overrides MC_SHARD and DTG_SHARD")
    parser.add_argument(
        "--samples", type=int, help="samples per family (default MC_SAMPLES, else 100; 6 fast)"
    )
    parser.add_argument("--families", help="comma-separated scenario names")
    parser.add_argument("--controllers", help="comma-separated controller names")
    args = parser.parse_args(argv)

    fast = H._flag("MC_FAST")
    allow_dirty = H._flag("RESULTS_ALLOW_DIRTY")
    root = repo_root()
    samples = args.samples or int(
        os.environ.get("MC_SAMPLES", "") or (FAST_SAMPLES if fast else DEFAULT_SAMPLES)
    )
    families = _csv_list(args.families, FAST_FAMILIES if fast else FULL_FAMILIES)
    controllers = _csv_list(args.controllers, FAST_CONTROLLERS if fast else FULL_CONTROLLERS)
    grid = mc_grid(fast=fast, samples=samples, families=families, controllers=controllers)
    shard_text = (args.shard or os.environ.get("MC_SHARD", "") or os.environ.get("DTG_SHARD", "")).strip()
    shard = H.parse_shard(shard_text) if shard_text else None
    git = H.git_state(root)
    if git[1] and not fast and not allow_dirty:
        raise SystemExit(
            "refusing to write the full Monte Carlo results from a dirty git tree; commit first, or set "
            "RESULTS_ALLOW_DIRTY=1 (the dirty flag is recorded in the manifest)"
        )
    if git[1]:
        print("warning: git tree is dirty; the manifest records git_dirty=true")
    workers = _workers()
    if shard is None:
        out_dir = Path(args.out) if args.out else default_out(root, fast)
        manifest = run_and_write(grid, out_dir, git=git, allow_dirty=allow_dirty, workers=workers)
        print(
            f"wrote {out_dir} ({len(manifest['cells'])} cells, {workers} workers, "
            f"{manifest['total_runtime_s']} s)"
        )
        return 0
    out_dir = Path(args.out) if args.out else default_out(root, fast, shard)
    manifest = run_shard_and_write(grid, shard, out_dir, git=git, allow_dirty=allow_dirty, workers=workers)
    print(
        f"wrote {out_dir} (shard {shard[0]}/{shard[1]}, {len(manifest['cells'])} cells, "
        f"{workers} workers, {manifest['total_runtime_s']} s)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
