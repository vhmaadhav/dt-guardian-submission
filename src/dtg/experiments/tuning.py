"""Equal-budget hyperparameter tuning for every controller (#121).

The search is the same for every controller: ``budget.trials`` Latin-hypercube points drawn once from one
seed (``config/tuning_spaces.yaml``), each point mapped into that controller's declared space, and each trial
run on the same TRAIN cells (``train.templates`` x ``train.days``). The objective is essential EENS (the
primary metric of :mod:`dtg.experiments.headline`), tie-broken by loss of life, curtailed kWh and ToD energy
cost, lexicographically. Selection never sees a headline evaluation window: :func:`check_disjoint` and the
tests enforce that.

Outputs (``results/tuning/`` by default):

* ``<controller>.json``: the design, every counted trial (parameters, objective, per-cell spec hashes), the
  best trial, and the default-parameter reference (not counted in the budget).
* ``manifest.json``: git state, budget, seed, space file hash, train and evaluation day sets, runtime.

``headline --params tuned`` reads the best parameters back through :func:`load_tuned` and evaluates them
on the headline grid. The default headline output is unchanged.

All loads and forecast errors are SYNTHETIC: these are simulation results, not field measurements.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import math
import os
import platform
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from dtg.config import load_assumptions, repo_root, value
from dtg.experiments import headline as H
from dtg.experiments._common import package_version as _version
from dtg.rng import rng

SPACES_RELPATH = Path("config") / "tuning_spaces.yaml"
TUNING_DIR = Path("results") / "tuning"
OBJECTIVE_KEYS = ("essential_eens_kwh", "loss_of_life_h", "curtailed_kwh", "tod_energy_cost_inr")
OPTION_NAMES = frozenset({"use_quantile", "fairness_weight"})  # DTGuardian constructor options
TUNED_CONTROLLERS = ("fixed_threshold", "tariff_dr", "battery_only", "dt_guardian")
# Controllers that take the tuned dt_guardian parameters (their registry-forced options still win).
SHARES_TUNED_WITH = {
    "oracle": "dt_guardian",
    "dtg_no_uncertainty": "dt_guardian",
    "dtg_no_fairness": "dt_guardian",
}
DESIGN_DECIMALS = 6
TUNING_PROTOCOL = "holdout-cutoff-v1"


# ---------------------------------------------------------------------------- spaces


@dataclass(frozen=True)
class Param:
    name: str
    target: str  # "option" or "config"
    path: str | None  # config dot-path when target == "config"
    kind: str  # "float" or "choice"
    low: float | None
    high: float | None
    choices: tuple[str, ...]
    default: Any


@dataclass(frozen=True)
class Spaces:
    sha256: str
    trials: int
    seed: int
    design: str
    reference_default: bool
    primary: str
    tie_breaks: tuple[str, ...]
    train_days: tuple[str, ...]
    buffer_days: int
    templates: tuple[str, ...]
    controllers: dict[str, tuple[Param, ...]] = field(default_factory=dict)


def load_spaces(path: str | Path | None = None) -> Spaces:
    """Parse and validate ``config/tuning_spaces.yaml``. Invalid spaces raise ``ValueError``."""
    resolved = repo_root() / SPACES_RELPATH if path is None else Path(path)
    raw_bytes = resolved.read_bytes()
    data = yaml.safe_load(raw_bytes)
    budget, objective, train = data["budget"], data["objective"], data["train"]
    if objective["primary"] != "essential_eens_kwh":
        raise ValueError("the tuning primary metric must be essential_eens_kwh (the headline primary)")
    controllers: dict[str, tuple[Param, ...]] = {}
    for controller, node in data["controllers"].items():
        params = []
        for name, leaf in node["params"].items():
            params.append(_parse_param(name, leaf, controller))
        controllers[controller] = tuple(params)
    spaces = Spaces(
        sha256=hashlib.sha256(raw_bytes).hexdigest(),
        trials=int(budget["trials"]),
        seed=int(budget["seed"]),
        design=str(budget["design"]),
        reference_default=bool(budget["reference_default"]),
        primary=str(objective["primary"]),
        tie_breaks=tuple(objective["tie_breaks"]),
        train_days=tuple(str(d) for d in train["days"]),
        buffer_days=int(train["buffer_days"]),
        templates=tuple(train["templates"]),
        controllers=controllers,
    )
    validate_spaces(spaces)
    return spaces


def _parse_param(name: str, leaf: dict[str, Any], controller: str) -> Param:
    target = str(leaf["target"])
    if target not in ("option", "config"):
        raise ValueError(f"{controller}.{name}: target must be 'option' or 'config'")
    kind = str(leaf["kind"])
    path = leaf.get("path")
    if target == "config" and not path:
        raise ValueError(f"{controller}.{name}: config targets need a path")
    if kind == "float":
        low, high = float(leaf["low"]), float(leaf["high"])
        return Param(name, target, path, kind, low, high, (), float(leaf["default"]))
    if kind == "choice":
        choices = tuple(str(c) for c in leaf["choices"])
        return Param(name, target, path, kind, None, None, choices, str(leaf["default"]))
    raise ValueError(f"{controller}.{name}: kind must be 'float' or 'choice', got {kind!r}")


def validate_spaces(spaces: Spaces) -> None:
    """Structural checks that need no simulation: bounds, defaults, targets, budget and train window."""
    if spaces.trials < 1:
        raise ValueError("budget.trials must be at least 1")
    if not spaces.train_days:
        raise ValueError("train.days must not be empty")
    cfg = load_assumptions()
    for controller in TUNED_CONTROLLERS:
        if controller not in spaces.controllers:
            raise ValueError(f"no tuning space for {controller}")
    for controller, params in spaces.controllers.items():
        if not params:
            raise ValueError(f"{controller}: empty parameter list")
        for p in params:
            if p.target == "option":
                if controller != "dt_guardian" or p.name not in OPTION_NAMES:
                    raise ValueError(f"{controller}.{p.name}: not a constructor option")
            else:
                value(cfg, p.path)  # raises KeyError for a missing path
            if p.kind == "float":
                if not (p.low is not None and p.high is not None and p.low < p.high):
                    raise ValueError(f"{controller}.{p.name}: need low < high")
                if not p.low <= float(p.default) <= p.high:
                    raise ValueError(f"{controller}.{p.name}: default outside bounds")
            elif str(p.default) not in p.choices:
                raise ValueError(f"{controller}.{p.name}: default not among choices")
            if p.target == "config" and p.kind == "float":
                current = float(value(cfg, p.path))
                if not math.isclose(current, float(p.default), rel_tol=1e-12, abs_tol=1e-12):
                    raise ValueError(
                        f"{controller}.{p.name}: default {p.default} differs from config {p.path}={current}"
                    )
            if p.target == "config" and p.kind == "choice" and str(value(cfg, p.path)) != str(p.default):
                raise ValueError(f"{controller}.{p.name}: default differs from config {p.path}")
            if controller == "tariff_dr" and p.name == "pump_window":

                def minutes(window):
                    return tuple(int(h) * 60 + int(m) for h, m in (t.split(":") for t in window.split("-")))

                allowed_start, allowed_end = minutes(str(value(cfg, "pumps.window")))
                required = float(value(cfg, "pumps.daily_run_h")) * 60.0
                for choice in p.choices:
                    start, end = minutes(choice)
                    if not allowed_start <= start < end <= allowed_end or end - start < required:
                        raise ValueError(
                            f"tariff_dr.pump_window {choice}: cannot meet the physical pump window"
                        )
    for day in spaces.train_days:
        dt.date.fromisoformat(day)


# ---------------------------------------------------------------------------- design and mapping


def unit_design(seed: int, n: int, dims: int) -> np.ndarray:
    """Latin hypercube of ``n`` points in ``[0, 1)^dims``. One seed gives one design for all controllers.

    Columns are independent stratified permutations, so the first ``d`` columns are a Latin hypercube in ``d``
    dimensions for any ``d`` (controllers with fewer parameters use a prefix of the same design).
    """
    gen = rng(seed, "tuning", "latin_hypercube")
    unit = np.empty((n, dims))
    for j in range(dims):
        strata = gen.permutation(n)
        unit[:, j] = (strata + gen.random(n)) / n
    return unit


def trial_plan(spaces: Spaces, controllers: tuple[str, ...], trials: int) -> dict[str, list[dict[str, Any]]]:
    """Counted trial parameters per controller: ``trials`` points of one shared design, mapped per space."""
    unit = unit_design(spaces.seed, trials, max_dims(spaces))
    return {c: [trial_params(spaces.controllers[c], unit, k) for k in range(trials)] for c in controllers}


def max_dims(spaces: Spaces) -> int:
    return max(len(params) for params in spaces.controllers.values())


def params_from_unit(params: tuple[Param, ...], unit_row: np.ndarray) -> dict[str, Any]:
    """Map one unit-cube row onto a controller's parameters, in declaration order."""
    out: dict[str, Any] = {}
    for p, u in zip(params, unit_row, strict=False):
        u = float(u)
        if p.kind == "float":
            out[p.name] = round(p.low + u * (p.high - p.low), DESIGN_DECIMALS)
        else:
            index = min(int(u * len(p.choices)), len(p.choices) - 1)
            out[p.name] = p.choices[index]
    return out


def default_params(params: tuple[Param, ...]) -> dict[str, Any]:
    return {p.name: (float(p.default) if p.kind == "float" else str(p.default)) for p in params}


def split_params(params: tuple[Param, ...], values: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(constructor options, config overrides)`` for one controller's parameter dict."""
    by_name = {p.name: p for p in params}
    options: dict[str, Any] = {}
    overrides: dict[str, Any] = {}
    for name, val in values.items():
        p = by_name[name]
        if p.target == "option":
            options[name] = val
        else:
            overrides[p.path] = val
    return options, overrides


# ---------------------------------------------------------------------------- days and cells


def iso_next(day: str) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()


def train_cells(spaces: Spaces) -> list[tuple[str, str]]:
    """``(template, day)`` pairs in canonical order: template-major, day-minor."""
    return [(template, day) for template in spaces.templates for day in spaces.train_days]


def cell_label(template: str, day: str) -> str:
    return f"{template}@{day}"


def scenario_template(template: str) -> dict[str, Any]:
    """The headline scenario spec for ``template`` (full length, with its own day pick, unchanged)."""
    _, spec = H.scenario_spec(template, fast=False)
    return spec


def trial_forecaster(controller: str, headline_forecaster: str) -> str:
    """The forecaster a trial of ``controller`` runs with: the headline cell's (shared helper), or
    ``"scenario"`` for the template's own forecaster (persistence in every headline template)."""
    return H.headline_forecaster_for(controller, headline_forecaster) or "scenario"


def trial_spec(
    template: str,
    day: str,
    controller: str,
    params: tuple[Param, ...],
    values: dict[str, Any],
    headline_forecaster: str = "scenario",
    *,
    fit_before: str | None = None,
) -> dict[str, Any]:
    """Run spec for one trial cell: the template on one train day with the trial's parameters.

    The controller block holds the trial's constructor options only (the registry's forced options are not
    applied during search: the bare controller is tuned). Config overrides go to the spec's ``overrides``,
    which accept existing assumption paths only (:mod:`dtg.simulator.run`). The forecaster is the headline
    cell's (:func:`dtg.experiments.headline.headline_forecaster_for`), so a DT-family trial is searched under
    the forecaster it is evaluated with; baselines keep the template's. Every other field comes from the
    template.
    """
    spec = copy.deepcopy(scenario_template(template))
    options, overrides = split_params(params, values)
    spec["days"] = {"start": day, "end": iso_next(day)}
    spec["name"] = f"tune_{controller}_{template}_{day}"
    spec["controller"] = {"name": controller, "params": options}
    forecaster = H.headline_forecaster_for(controller, headline_forecaster)
    if forecaster is not None:
        spec["forecaster"] = {"name": forecaster, "params": {}}
        if forecaster == "quantile_gbm" and fit_before is not None:
            spec["forecaster"]["params"]["fit_before"] = fit_before
    if overrides:
        spec["overrides"] = {**spec.get("overrides", {}), **overrides}
    return spec


def trial_params(params: tuple[Param, ...], unit: np.ndarray, k: int) -> dict[str, Any]:
    return params_from_unit(params, unit[k, : len(params)])


def eval_days(*, fast_modes: tuple[bool, ...] = (False, True)) -> dict[str, list[str]]:
    """Calendar days of every headline and fast-grid evaluation window, per scenario label.

    Uses the scenarios' own day selection (``days`` pick, random seeded picks included), so the set cannot
    drift from what the grid actually runs.
    """
    from dtg.simulator.run import scenario_weather  # heavy import; kept local

    cfg = load_assumptions()
    out: dict[str, list[str]] = {}
    for fast in fast_modes:
        names = H.FAST_SCENARIOS if fast else H.HEADLINE_SCENARIOS
        for name in names:
            label, spec = H.scenario_spec(name, fast=fast)
            weather = scenario_weather(copy.deepcopy(spec), cfg)
            out[label] = sorted({ts.date().isoformat() for ts in weather.index})
    return out


def forecast_fit_before(spaces: Spaces, evaluation: dict[str, list[str]] | None = None) -> str:
    """Exclusive fit/calibration cutoff before all protected evaluation days and their buffer."""
    evaluation = eval_days() if evaluation is None else evaluation
    days = [dt.date.fromisoformat(day) for group in evaluation.values() for day in group]
    if not days:
        raise ValueError("cannot protect an empty evaluation calendar")
    return (min(days) - dt.timedelta(days=spaces.buffer_days)).isoformat()


def check_disjoint(
    train_days: tuple[str, ...] | list[str], evaluation: dict[str, list[str]], buffer: int
) -> None:
    """Raise ``ValueError`` if any train day is an evaluation day or within ``buffer`` days of one."""
    eval_set = {d for days in evaluation.values() for d in days}
    for day in train_days:
        if day in eval_set:
            raise ValueError(f"train day {day} is an evaluation day")
        d0 = dt.date.fromisoformat(day)
        for delta in range(1, buffer + 1):
            for sign in (-1, 1):
                if (d0 + dt.timedelta(days=sign * delta)).isoformat() in eval_set:
                    raise ValueError(f"train day {day} is within {buffer} day(s) of an evaluation day")


# ---------------------------------------------------------------------------- objective


def objective(metrics: dict[str, Any]) -> tuple[float, ...]:
    """Lexicographic objective of one cell (lower is better). Non-finite values score +inf."""
    out = []
    for key in OBJECTIVE_KEYS:
        v = metrics.get(key)
        out.append(math.inf if v is None or not math.isfinite(float(v)) else float(v))
    return tuple(out)


def aggregate(cell_metrics: list[dict[str, Any]]) -> tuple[float, ...]:
    """Sum of each objective key over the train cells (a single non-finite cell makes its key +inf)."""
    totals = [0.0] * len(OBJECTIVE_KEYS)
    for metrics in cell_metrics:
        for i, v in enumerate(objective(metrics)):
            totals[i] += v
    return tuple(totals)


def _objective_json(values: tuple[float, ...]) -> dict[str, float | None]:
    return {k: (None if math.isinf(v) else round(v, 9)) for k, v in zip(OBJECTIVE_KEYS, values, strict=True)}


# ---------------------------------------------------------------------------- search


def _finite(value_: Any) -> float | None:
    return None if value_ is None or not math.isfinite(float(value_)) else float(value_)


def run_search(
    spaces: Spaces,
    controllers: tuple[str, ...],
    *,
    trials: int,
    workers: int,
    out_dir: Path,
    cells: list[tuple[str, str]] | None = None,
    reference: bool | None = None,
    headline_forecaster: str | None = None,
) -> dict[str, Any]:
    """Run the equal-budget search for ``controllers``; write ``<controller>.json`` and ``manifest.json``.

    Every controller gets ``trials`` counted trials from the same design, each run on every cell. The default
    parameters are run once more as a reference when ``reference`` is set; that run is never counted.
    """
    started = time.perf_counter()
    headline_forecaster = headline_forecaster or H.default_headline_forecaster()
    cells = cells or train_cells(spaces)
    evaluation = eval_days_manifest()
    check_disjoint([day for _, day in cells], evaluation, spaces.buffer_days)
    fit_before = forecast_fit_before(spaces, evaluation) if headline_forecaster == "quantile_gbm" else None
    reference = spaces.reference_default if reference is None else reference
    unit = unit_design(spaces.seed, trials, max_dims(spaces))
    planned = trial_plan(spaces, controllers, trials)
    jobs: list[H.Cell] = []
    owners: list[
        tuple[str, int | None, str]
    ] = []  # (controller, trial index or None for the reference, cell)
    values_of: dict[tuple[str, int | None], dict[str, Any]] = {}
    for controller in controllers:
        params = spaces.controllers[controller]
        keyed = list(enumerate(planned[controller]))
        if reference:
            keyed.append((None, default_params(params)))
        for k, values in keyed:
            values_of[(controller, k)] = values
            for template, day in cells:
                label = cell_label(template, day)
                spec = trial_spec(
                    template, day, controller, params, values, headline_forecaster, fit_before=fit_before
                )
                jobs.append(H.Cell(label, controller, spec))
                owners.append((controller, k, label))
    results = H.run_grid(jobs, workers) if jobs else []
    rows_of: dict[tuple[str, int | None], list[dict[str, Any]]] = {}
    for (controller, k, label), result in zip(owners, results, strict=True):
        metrics = {key: _finite(result["metrics"][key]) for key in OBJECTIVE_KEYS}
        rows_of.setdefault((controller, k), []).append(
            {"cell": label, "spec_sha256": result["spec_sha256"], "metrics": metrics}
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {}
    for controller in controllers:
        params = spaces.controllers[controller]
        counted = []
        for k in range(trials):
            cell_rows = rows_of[(controller, k)]
            obj = aggregate([c["metrics"] for c in cell_rows])
            options, overrides = split_params(params, values_of[(controller, k)])
            counted.append(
                {
                    "trial": k,
                    "unit": [round(float(x), DESIGN_DECIMALS) for x in unit[k, : len(params)]],
                    "params": values_of[(controller, k)],
                    "constructor_options": options,
                    "config_overrides": overrides,
                    "objective": _objective_json(obj),
                    "cells": cell_rows,
                    "_key": obj,
                }
            )
        best = min(counted, key=lambda row: (row["_key"], row["trial"]))
        ref_block, ref_key = None, None
        if reference:
            ref_rows = rows_of[(controller, None)]
            ref_key = aggregate([c["metrics"] for c in ref_rows])
            values = default_params(params)
            options, overrides = split_params(params, values)
            ref_block = {
                "params": values,
                "constructor_options": options,
                "config_overrides": overrides,
                "objective": _objective_json(ref_key),
                "cells": ref_rows,
                "counted_in_budget": False,
            }
        trial_rows = [{k: v for k, v in row.items() if k != "_key"} for row in counted]
        payload = {
            "controller": controller,
            "tuning_protocol": TUNING_PROTOCOL,
            "forecast_fit_before": fit_before,
            "headline_forecaster": headline_forecaster,
            "trial_forecaster": trial_forecaster(controller, headline_forecaster),
            "space_sha256": spaces.sha256,
            "budget_trials": trials,
            "design": spaces.design,
            "seed": spaces.seed,
            "objective": {
                "primary": spaces.primary,
                "tie_breaks": list(spaces.tie_breaks),
                "keys": list(OBJECTIVE_KEYS),
                "aggregation": "sum over train cells",
            },
            "train_days": list(spaces.train_days),
            "train_cells": [cell_label(t, d) for t, d in cells],
            "trials": trial_rows,
            "best": {k: v for k, v in trial_rows[best["trial"]].items()},
            "reference_default": ref_block,
            "best_beats_default": ref_key is not None and best["_key"] < ref_key,
        }
        path = out_dir / f"{controller}.json"
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        summary[controller] = {
            "file": path.name,
            "trials_counted": len(counted),
            "best_trial": best["trial"],
            "best_objective": _objective_json(best["_key"]),
            "default_objective": None if ref_key is None else _objective_json(ref_key),
            "best_beats_default": payload["best_beats_default"],
        }
    sha, dirty = H.git_state(repo_root())
    manifest = {
        "generator": "dtg.experiments.tuning",
        "git_sha": sha,
        "git_dirty": dirty,
        "space_file": str(SPACES_RELPATH),
        "space_sha256": spaces.sha256,
        "budget_trials": trials,
        "tuning_protocol": TUNING_PROTOCOL,
        "forecast_fit_before": fit_before,
        "headline_forecaster": headline_forecaster,
        "controllers": list(controllers),
        "design": spaces.design,
        "seed": spaces.seed,
        "objective": {"primary": spaces.primary, "tie_breaks": list(spaces.tie_breaks)},
        "train_days": list(spaces.train_days),
        "train_cells": [cell_label(t, d) for t, d in cells],
        "buffer_days": spaces.buffer_days,
        "evaluation_days": evaluation,
        "summary": summary,
        "workers": workers,
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "dtg": _version("dtg"),
        "total_runtime_s": round(time.perf_counter() - started, 3),
        "synthetic": True,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def eval_days_manifest() -> dict[str, list[str]]:
    days = eval_days()
    return {label: days[label] for label in sorted(days)}


# ---------------------------------------------------------------------------- headline bridge


@dataclass(frozen=True)
class Tuned:
    by_controller: dict[str, dict[str, Any]]  # controller -> {"options": {...}, "config": {...}}
    space_sha256: str
    budget_trials: int
    train_days: tuple[str, ...]
    directory: str
    headline_forecaster: str
    forecast_fit_before: str | None = None


def load_tuned(
    directory: str | Path | None = None,
    spaces: Spaces | None = None,
    *,
    headline_forecaster: str | None = None,
) -> Tuned:
    """Read the best parameters of every tuned controller. Refuses files from another space file, budget or
    headline forecaster (the forecaster the parameters were searched under must be the one they are evaluated
    with; pass the grid's ``headline_forecaster`` to check it)."""
    directory = Path(directory) if directory is not None else repo_root() / TUNING_DIR
    spaces = spaces or load_spaces()
    by_controller: dict[str, dict[str, Any]] = {}
    payloads: dict[str, dict[str, Any]] = {}
    budgets = set()
    for controller in TUNED_CONTROLLERS:
        path = directory / f"{controller}.json"
        if not path.exists():
            raise FileNotFoundError(f"no tuned parameters for {controller} at {path}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        payloads[controller] = payload
        if payload["space_sha256"] != spaces.sha256:
            raise ValueError(f"{path}: tuned with a different space file; rerun the search")
        budgets.add(int(payload["budget_trials"]))
        best = payload["best"]
        by_controller[controller] = {
            "options": dict(best["constructor_options"]),
            "config": dict(best["config_overrides"]),
            "params": dict(best["params"]),
            "trial": best["trial"],
        }
    if len(budgets) != 1:
        raise ValueError(f"tuned controllers used unequal budgets: {sorted(budgets)}")
    forecasters = {p["headline_forecaster"] for p in payloads.values()}
    if len(forecasters) != 1:
        raise ValueError(f"tuned controllers used unequal headline forecasters: {sorted(forecasters)}")
    searched_under = forecasters.pop()
    if headline_forecaster is not None and headline_forecaster != searched_under:
        raise ValueError(
            f"{directory}: tuned under headline forecaster {searched_under!r}, evaluation asks for "
            f"{headline_forecaster!r}; rerun the tuning with --forecaster {headline_forecaster} "
            "(or evaluate with the same forecaster)"
        )
    fit_before = forecast_fit_before(spaces) if searched_under == "quantile_gbm" else None
    for controller, payload in payloads.items():
        if (
            payload.get("tuning_protocol") != TUNING_PROTOCOL
            or "forecast_fit_before" not in payload
            or payload["forecast_fit_before"] != fit_before
        ):
            raise ValueError(f"{controller}: tuning holdout protocol differs; rerun the guarded search")
    return Tuned(
        by_controller,
        spaces.sha256,
        budgets.pop(),
        spaces.train_days,
        str(directory),
        searched_under,
        fit_before,
    )


def tuned_for_controller(controller: str, tuned: Tuned) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(constructor options, config overrides)`` a headline cell gets in ``--params tuned`` mode."""
    source = SHARES_TUNED_WITH.get(controller, controller)
    if source not in tuned.by_controller:
        return {}, {}
    entry = tuned.by_controller[source]
    return copy.deepcopy(entry["options"]), copy.deepcopy(entry["config"])


def tuned_manifest(tuned: Tuned) -> dict[str, Any]:
    return {
        "directory": tuned.directory,
        "tuning_protocol": TUNING_PROTOCOL,
        "forecast_fit_before": tuned.forecast_fit_before,
        "headline_forecaster": tuned.headline_forecaster,
        "space_sha256": tuned.space_sha256,
        "budget_trials": tuned.budget_trials,
        "train_days": list(tuned.train_days),
        "controllers": {
            k: {"params": v["params"], "trial": v["trial"]} for k, v in tuned.by_controller.items()
        },
    }


# ---------------------------------------------------------------------------- CLI


def _parse_cells(text: str | None, spaces: Spaces) -> list[tuple[str, str]] | None:
    if not text:
        return None
    out = []
    for item in text.split(","):
        template, _, day = item.strip().partition("@")
        if template not in spaces.templates or day not in spaces.train_days:
            raise SystemExit(f"--cells {item!r}: must be template@day from the train set")
        out.append((template, day))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--controllers", default=",".join(TUNED_CONTROLLERS))
    parser.add_argument("--trials", type=int, default=None, help="counted trials (default: budget.trials)")
    parser.add_argument("--cells", default=None, help="comma list of template@day (default: all train cells)")
    parser.add_argument("--no-reference", action="store_true", help="skip the default-parameter reference")
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--spaces", default=None, help="space file (default config/tuning_spaces.yaml)")
    parser.add_argument("--out", default=None, help="output directory (default results/tuning)")
    parser.add_argument(
        "--forecaster",
        choices=H.HEADLINE_FORECASTERS,
        default=None,
        help="headline forecaster the DT-family trials use (default: forecasting.headline_forecaster); "
        "the headline --params tuned run must use the same one",
    )
    args = parser.parse_args(argv)
    spaces = load_spaces(args.spaces)
    controllers = tuple(c for c in args.controllers.split(",") if c)
    for c in controllers:
        if c not in spaces.controllers:
            raise SystemExit(f"no tuning space for {c!r}")
    trials = args.trials if args.trials is not None else spaces.trials
    default_out = repo_root() / TUNING_DIR
    out_dir = Path(args.out) if args.out else default_out
    full_run = out_dir.resolve() == default_out.resolve() and trials == spaces.trials
    sha, dirty = H.git_state(repo_root())
    if full_run and dirty and not H._flag("RESULTS_ALLOW_DIRTY"):
        raise SystemExit(
            "refusing a full tuning run from a dirty git tree; commit first or set RESULTS_ALLOW_DIRTY=1"
        )
    if args.workers < 1:
        raise SystemExit("--workers must be at least 1")
    check_disjoint(spaces.train_days, eval_days(), spaces.buffer_days)
    manifest = run_search(
        spaces,
        controllers,
        trials=trials,
        workers=args.workers,
        out_dir=out_dir,
        cells=_parse_cells(args.cells, spaces),
        reference=not args.no_reference,
        headline_forecaster=args.forecaster,
    )
    runtime = manifest["total_runtime_s"]
    print(f"wrote {out_dir} ({len(controllers)} controllers, {trials} trials each, {runtime} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
