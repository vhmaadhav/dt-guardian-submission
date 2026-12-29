"""Equal-budget tuning (#121): space validity, one shared design, reproducible trials, disjoint days.

Fast tests build specs and plans only. The search itself (simulator runs) belongs to the Kaggle job; a
one-trial smoke is run by hand.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import math

import numpy as np
import pytest

from dtg.config import load_assumptions, value
from dtg.experiments import headline as H
from dtg.experiments import tuning as T
from dtg.simulator import weather


@pytest.fixture(scope="module")
def spaces() -> T.Spaces:
    return T.load_spaces()


@pytest.fixture(scope="module")
def evaluation() -> dict[str, list[str]]:
    return T.eval_days()


def test_search_spaces_load_and_name_the_real_parameters(spaces):
    assert spaces.primary == "essential_eens_kwh"
    assert spaces.tie_breaks == ("loss_of_life_h", "curtailed_kwh", "tod_energy_cost_inr")
    assert set(spaces.controllers) >= set(T.TUNED_CONTROLLERS)
    names = {c: [p.name for p in params] for c, params in spaces.controllers.items()}
    assert names["dt_guardian"] == [
        "use_quantile",
        "fairness_weight",
        "reserve_base",
        "reserve_risk_gain",
        "reserve_width_gain",
        "discomfort",
    ]
    assert names["battery_only"] == ["peak_pu", "recharge_below_pu", "reserve_soc"]
    assert names["tariff_dr"] == ["pump_window"]
    assert names["fixed_threshold"] == ["limit_pu"]


def test_every_config_target_exists_and_defaults_match_the_register(spaces):
    cfg = load_assumptions()
    for controller, params in spaces.controllers.items():
        for p in params:
            if p.target != "config":
                assert p.name in T.OPTION_NAMES and controller == "dt_guardian"
                continue
            current = value(cfg, p.path)  # KeyError if the path does not exist
            if p.kind == "float":
                assert math.isclose(float(current), float(p.default), rel_tol=1e-12, abs_tol=1e-12), p.path
            else:
                assert str(current) == str(p.default), p.path


def test_invalid_space_is_rejected(tmp_path, spaces):
    text = (T.repo_root() / T.SPACES_RELPATH).read_text(encoding="utf-8")
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        text.replace("path: dispatch.reserve_base", "path: dispatch.no_such_knob"), encoding="utf-8"
    )
    with pytest.raises(KeyError):
        T.load_spaces(bad)
    wrong_default = tmp_path / "default.yaml"
    wrong_default.write_text(text.replace("default: 0.25", "default: 0.3"), encoding="utf-8")
    with pytest.raises(ValueError, match="default"):
        T.load_spaces(wrong_default)


def test_tuning_refuses_pump_windows_that_cannot_deliver_the_service(tmp_path):
    source = (T.repo_root() / T.SPACES_RELPATH).read_text(encoding="utf-8")
    for candidate in ("00:00-05:00", "05:00-06:00"):
        path = tmp_path / "invalid-pump-window.yaml"
        path.write_text(source.replace('"10:00-16:00"', f'"{candidate}"'))
        with pytest.raises(ValueError, match="physical pump window"):
            T.load_spaces(path)


def test_every_controller_gets_the_same_budget_and_the_same_design(spaces):
    trials = spaces.trials
    plan = T.trial_plan(spaces, T.TUNED_CONTROLLERS, trials)
    assert {c: len(rows) for c, rows in plan.items()} == {c: trials for c in T.TUNED_CONTROLLERS}
    dims = T.max_dims(spaces)
    design = T.unit_design(spaces.seed, trials, dims)
    assert design.shape == (trials, dims)
    for j in range(dims):  # Latin hypercube: exactly one point in every stratum of every column
        strata = np.floor(design[:, j] * trials).astype(int)
        assert sorted(strata.tolist()) == list(range(trials))
    # Controllers with fewer parameters take a prefix of the same design row.
    for controller, params in spaces.controllers.items():
        for k in (0, trials - 1):
            assert plan[controller][k] == T.params_from_unit(params, design[k, : len(params)])


def test_trials_are_reproducible_from_the_seed(spaces):
    a = T.trial_plan(spaces, T.TUNED_CONTROLLERS, 5)
    b = T.trial_plan(spaces, T.TUNED_CONTROLLERS, 5)
    assert a == b
    other = dataclasses.replace(spaces, seed=spaces.seed + 1)
    assert T.trial_plan(other, T.TUNED_CONTROLLERS, 5) != a
    template, day = spaces.templates[0], spaces.train_days[0]
    for controller in ("battery_only", "dt_guardian"):
        params = spaces.controllers[controller]
        first = T.trial_spec(template, day, controller, params, a[controller][0])
        again = T.trial_spec(template, day, controller, params, b[controller][0])
        assert H.spec_sha256(first) == H.spec_sha256(again)
        second = T.trial_spec(template, day, controller, params, a[controller][1])
        assert H.spec_sha256(first) != H.spec_sha256(second)


def test_trial_spec_routes_options_and_config_overrides(spaces):
    params = spaces.controllers["dt_guardian"]
    values = {p.name: p.default for p in params}
    values["use_quantile"] = 0.7
    values["reserve_base"] = 0.3
    spec = T.trial_spec(spaces.templates[1], spaces.train_days[0], "dt_guardian", params, values)
    assert spec["controller"] == {
        "name": "dt_guardian",
        "params": {"use_quantile": 0.7, "fairness_weight": 0.02},
    }
    assert spec["overrides"]["dispatch.reserve_base"] == 0.3
    assert spec["days"] == {"start": spaces.train_days[0], "end": "2025-06-13"}


def test_train_cells_are_one_per_template_and_day(spaces):
    cells = T.train_cells(spaces)
    assert len(cells) == len(spaces.templates) * len(spaces.train_days)
    assert len(set(cells)) == len(cells)


def test_train_and_evaluation_days_are_disjoint(spaces, evaluation):
    assert evaluation, "no evaluation windows found"
    hourly = weather.load_weather()
    available = {ts.date().isoformat() for ts in weather.to_15min(hourly).index}
    for day in spaces.train_days:
        assert day in available, f"train day {day} is not in the committed weather record"
    T.check_disjoint(spaces.train_days, evaluation, spaces.buffer_days)
    # The check itself must bite: an evaluation day, and a day next to one, are both refused.
    some_eval = sorted({d for days in evaluation.values() for d in days})[0]
    with pytest.raises(ValueError):
        T.check_disjoint((some_eval,), evaluation, 0)
    neighbour = (dt.date.fromisoformat(some_eval) + dt.timedelta(days=1)).isoformat()
    with pytest.raises(ValueError):
        T.check_disjoint((neighbour,), evaluation, 1)


def test_objective_is_lexicographic_and_non_finite_scores_worst():
    base = {
        "essential_eens_kwh": 1.0,
        "loss_of_life_h": 9.0,
        "curtailed_kwh": 9.0,
        "tod_energy_cost_inr": 9.0,
    }
    better_tie_break = {**base, "loss_of_life_h": 2.0, "curtailed_kwh": 0.0}
    assert T.objective(better_tie_break) < T.objective(base)
    lower_eens = {**base, "essential_eens_kwh": 0.5, "loss_of_life_h": 99.0}
    assert T.objective(lower_eens) < T.objective(better_tie_break)
    assert T.objective({**base, "essential_eens_kwh": float("nan")})[0] == math.inf
    assert T.aggregate([base, base]) == (2.0, 18.0, 18.0, 18.0)


def test_tuned_parameters_reach_only_their_controller(spaces):
    tuned = T.Tuned(
        by_controller={
            "dt_guardian": {
                "options": {"use_quantile": 0.7},
                "config": {"dispatch.reserve_base": 0.3},
                "params": {},
                "trial": 3,
            },
            "fixed_threshold": {
                "options": {},
                "config": {"baselines.fixed_threshold.limit_pu": 0.9},
                "params": {},
                "trial": 1,
            },
            "tariff_dr": {
                "options": {},
                "config": {"baselines.tariff_dr.pump_window": "10:00-16:00"},
                "params": {},
                "trial": 2,
            },
            "battery_only": {
                "options": {},
                "config": {"baselines.battery_only.reserve_soc": 0.6},
                "params": {},
                "trial": 4,
            },
        },
        space_sha256=spaces.sha256,
        budget_trials=spaces.trials,
        train_days=spaces.train_days,
        directory="unused",
        headline_forecaster="quantile_gbm",
    )
    scenario = H.scenario_spec("outage_2h", fast=False)[1]
    dtg = H.cell_spec(scenario, "dt_guardian", tuned=tuned)
    assert dtg["controller"]["params"] == {"use_quantile": 0.7}
    assert dtg["overrides"] == {"dispatch.reserve_base": 0.3}
    oracle = H.cell_spec(scenario, "oracle", tuned=tuned)
    assert oracle["controller"]["params"] == {"use_quantile": 0.7}
    assert oracle["forecaster"]["name"] == "oracle"
    ablation = H.cell_spec(scenario, "dtg_no_uncertainty", tuned=tuned)
    assert ablation["controller"]["params"] == {"use_quantile": 0.5}  # the registry-forced option wins
    no_fair = H.cell_spec(scenario, "dtg_no_fairness", tuned=tuned)
    assert no_fair["controller"]["params"] == {"use_quantile": 0.7, "fairness_weight": 0}
    assert H.cell_spec(scenario, "battery_only", tuned=tuned)["overrides"] == {
        "baselines.battery_only.reserve_soc": 0.6
    }
    assert H.cell_spec(scenario, "no_control", tuned=tuned)["controller"]["params"] == {}
    default = H.cell_spec(scenario, "dt_guardian")
    assert default["controller"]["params"] == {}
    assert "overrides" not in default


def test_tuned_directory_from_another_space_is_refused(tmp_path, spaces):
    for controller in T.TUNED_CONTROLLERS:
        payload = {
            "controller": controller,
            "space_sha256": "0" * 64,
            "budget_trials": spaces.trials,
            "best": {"params": {}, "constructor_options": {}, "config_overrides": {}, "trial": 0},
        }
        (tmp_path / f"{controller}.json").write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="different space"):
        T.load_tuned(tmp_path, spaces)


@pytest.mark.parametrize("headline", ["quantile_gbm", "scenario"])
def test_tuning_trial_and_tuned_evaluation_use_the_same_forecaster(spaces, headline):
    """A tuned controller is searched and evaluated under one forecaster: the DT family takes the headline
    forecaster in both, the baselines keep the template's (persistence) in both."""
    template, day = "hot_evening", "2025-06-12"
    scenario = H.scenario_spec(template, fast=False)[1]
    tuned = T.Tuned(
        by_controller={
            c: {"options": {}, "config": {}, "params": {}, "trial": 0} for c in T.TUNED_CONTROLLERS
        },
        space_sha256=spaces.sha256,
        budget_trials=spaces.trials,
        train_days=spaces.train_days,
        directory="unused",
        headline_forecaster=headline,
    )
    for controller in T.TUNED_CONTROLLERS:
        params = spaces.controllers[controller]
        trial = T.trial_spec(template, day, controller, params, T.default_params(params), headline)
        evaluated = H.cell_spec(scenario, controller, headline, tuned=tuned)
        assert trial.get("forecaster") == evaluated.get("forecaster"), controller
        expected = T.trial_forecaster(controller, headline)
        if expected == "scenario":  # baseline: the template's own forecaster on both sides
            assert trial["forecaster"] == evaluated["forecaster"] == scenario["forecaster"], controller
        else:
            assert trial["forecaster"] == evaluated["forecaster"] == {"name": expected, "params": {}}
    dt_trial = T.trial_spec(template, day, "dt_guardian", spaces.controllers["dt_guardian"], {}, headline)
    for ablation in T.SHARES_TUNED_WITH:
        if ablation == "oracle":
            continue
        evaluated = H.cell_spec(scenario, ablation, headline, tuned=tuned)
        assert evaluated.get("forecaster") == dt_trial.get("forecaster"), ablation


def test_load_tuned_refuses_parameters_searched_under_another_forecaster(spaces, tmp_path):
    for controller in T.TUNED_CONTROLLERS:
        payload = {
            "space_sha256": spaces.sha256,
            "budget_trials": spaces.trials,
            "headline_forecaster": "quantile_gbm",
            "tuning_protocol": T.TUNING_PROTOCOL,
            "forecast_fit_before": T.forecast_fit_before(spaces),
            "best": {"constructor_options": {}, "config_overrides": {}, "params": {}, "trial": 0},
        }
        (tmp_path / f"{controller}.json").write_text(json.dumps(payload), encoding="utf-8")
    assert T.load_tuned(tmp_path, spaces).headline_forecaster == "quantile_gbm"
    matched = T.load_tuned(tmp_path, spaces, headline_forecaster="quantile_gbm")
    assert matched.headline_forecaster == "quantile_gbm"
    with pytest.raises(ValueError, match="quantile_gbm"):
        T.load_tuned(tmp_path, spaces, headline_forecaster="scenario")


def test_guarded_search_keeps_all_gbm_trials_before_the_protected_calendar(spaces, tmp_path, monkeypatch):
    seen = []
    evaluation = {"held_out": ["2024-05-29", "2024-06-07"]}
    monkeypatch.setattr(T, "eval_days_manifest", lambda: evaluation)

    def grid(jobs, workers):
        seen.extend(jobs)
        return [
            {"spec_sha256": H.spec_sha256(cell.spec), "metrics": dict.fromkeys(T.OBJECTIVE_KEYS, 0.0)}
            for cell in jobs
        ]

    monkeypatch.setattr(H, "run_grid", grid)
    out = T.run_search(
        spaces,
        ("dt_guardian",),
        trials=1,
        workers=1,
        out_dir=tmp_path,
        cells=[("hot_evening", spaces.train_days[0])],
        headline_forecaster="quantile_gbm",
    )
    cutoff = T.forecast_fit_before(spaces, evaluation)
    assert seen
    assert all(cell.spec["forecaster"]["params"]["fit_before"] == cutoff for cell in seen)
    assert cutoff < min(evaluation["held_out"])
    assert out["forecast_fit_before"] == cutoff
    payload = json.loads((tmp_path / "dt_guardian.json").read_text())
    assert payload["forecast_fit_before"] == cutoff
    assert payload["tuning_protocol"] == T.TUNING_PROTOCOL


def test_tuned_unguarded_or_different_cutoff_files_are_rejected(spaces, tmp_path):
    for cutoff in (None, "2025-06-11"):
        for controller in T.TUNED_CONTROLLERS:
            payload = {
                "space_sha256": spaces.sha256,
                "budget_trials": spaces.trials,
                "headline_forecaster": "quantile_gbm",
                "tuning_protocol": T.TUNING_PROTOCOL,
                "forecast_fit_before": cutoff,
                "best": {"constructor_options": {}, "config_overrides": {}, "params": {}, "trial": 0},
            }
            if cutoff is None:
                del payload["tuning_protocol"]
            (tmp_path / f"{controller}.json").write_text(json.dumps(payload))
        with pytest.raises(ValueError, match="holdout protocol"):
            T.load_tuned(tmp_path, spaces)
