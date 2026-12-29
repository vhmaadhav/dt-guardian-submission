"""Scenario-based stochastic MPC (#120): non-anticipativity, S=1 equivalence, determinism, fallback.

The equivalence tolerance is the solver tolerance: HiGHS is run with one thread and a fixed seed, and the
S=1 model at the P50 level is the same MILP as DT Guardian at ``use_quantile=0.5`` (identical objective and
constraints), so the planned profile and actions must agree to 1e-6 kVA / kW on the crafted world.
"""

import copy
import re

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, crafted

from dtg.config import load_assumptions
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.stochastic import StochasticMPC, scenario_kva, scenario_levels
from dtg.dispatch.types import Observation, Signals
from dtg.forecasting.base import QuantileForecast
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state

TOL = 1e-6


@pytest.fixture
def cfg():
    return copy.deepcopy(load_assumptions())


def _world(cfg, base_kw=150.0):
    loadset, plant = crafted(base_kw=base_kw)
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg)
    ambient = pd.Series(38.0, index=INDEX)
    kva = np.full(96, 170.0)
    forecast = QuantileForecast(INDEX, {0.1: kva * 0.9, 0.5: kva, 0.9: kva * 1.1})
    obs = Observation(
        INDEX[0],
        170.0,
        38.0,
        steady_state(170, 38, params),
        None,
        {f.id: True for f in loadset.flex_loads},
    )
    signals = Signals(np.full(96, 7.0), np.ones(96, dtype=bool), np.zeros(96))
    headroom = np.full(96, 260.0)
    loads = {f.id: f for f in loadset.flex_loads}
    return loadset, plant, params, criterion, ambient, forecast, obs, signals, headroom, loads


def _actions(plans):
    return {(t, a.load_id, a.kind.value): a.kw for t, acts in plans.items() for a in acts}


def test_scenario_kva_hits_forecast_knots_and_is_monotone():
    q = {0.1: np.array([80.0, 90.0]), 0.5: np.array([100.0, 100.0]), 0.9: np.array([130.0, 120.0])}
    at_p50 = scenario_kva(q, [0.5])
    np.testing.assert_array_equal(at_p50[0], q[0.5])
    levels = np.array([0.02, 0.1, 0.3, 0.5, 0.7, 0.9, 0.99])
    kva = scenario_kva(q, levels)
    assert (kva >= 0).all()
    assert np.all(np.diff(kva, axis=0) >= -1e-12)  # higher level, never lower kVA
    np.testing.assert_allclose(scenario_kva(q, [0.1])[0], q[0.1])


def test_scenario_levels_are_seeded_and_stratified():
    t = pd.Timestamp("2025-05-15 12:00", tz="Asia/Kolkata")
    a = scenario_levels(10, 20261207, t, "stratified")
    b = scenario_levels(10, 20261207, t, "stratified")
    np.testing.assert_array_equal(a, b)
    assert not np.array_equal(a, scenario_levels(10, 20261207, t + pd.Timedelta(minutes=15), "stratified"))
    assert np.all((0 < a) & (a < 1))
    # one draw per equal-probability stratum
    assert sorted(np.floor(a * 10).astype(int)) == list(range(10))
    np.testing.assert_array_equal(scenario_levels(3, 1, t, "median"), np.full(3, 0.5))


def test_non_anticipativity_first_stage_and_tail_are_shared(cfg):
    loadset, plant, params, criterion, ambient, fc, obs, sig, hr, loads = _world(cfg)
    controller = StochasticMPC(
        cfg, plant, loadset, params, criterion, ambient, scenarios=4, recourse_steps=24
    )
    controller.solve(obs, fc, hr.copy(), loads, sig)
    names = [v.name for v in controller.last_problem.variables()]
    # first stage (step 0) and open-loop tail (steps >= recourse_steps): one copy, no scenario suffix
    first = [n for n in names if re.fullmatch(r"ac_\d+_0(_s\d+)?", n)]
    tail = [n for n in names if re.fullmatch(r"ac_\d+_(2[4-9]|[3-9]\d)(_s\d+)?", n)]
    assert first and tail
    assert all(not re.search(r"_s\d+$", n) for n in first + tail)
    # recourse steps (1..23): one copy per scenario for every circuit
    recourse = [n for n in names if re.fullmatch(r"ac_\d+_5_s\d+", n)]
    circuits = sorted({n.split("_")[1] for n in recourse})
    assert circuits
    for j in circuits:
        assert sorted(n for n in recourse if n.split("_")[1] == j) == [f"ac_{j}_5_s{s}" for s in range(4)]
    # per-scenario slacks: every scenario has its own copy of each step's thermal slack
    assert len([n for n in names if re.fullmatch(r"slack_0_s\d+", n)]) == 4
    assert len([n for n in names if re.fullmatch(r"slack_0", n)]) == 0


def test_s1_median_matches_deterministic_dt_guardian_at_p50(cfg):
    loadset, plant, params, criterion, ambient, fc, obs, sig, hr, loads = _world(cfg)
    det = DTGuardian(cfg, plant, loadset, params, criterion, ambient, use_quantile=0.5)
    plans_d, profile_d, deficit_d = det.solve(obs, fc, hr.copy(), loads, sig)
    sto = StochasticMPC(
        cfg,
        plant,
        loadset,
        params,
        criterion,
        ambient,
        scenarios=1,
        scenario_levels="median",
        use_quantile=0.5,
    )
    plans_s, profile_s, deficit_s = sto.solve(obs, fc, hr.copy(), loads, sig)
    np.testing.assert_allclose(profile_s, profile_d, atol=TOL, rtol=0)
    ad, as_ = _actions(plans_d), _actions(plans_s)
    assert set(ad) == set(as_)
    assert max((abs(ad[k] - as_[k]) for k in ad), default=0.0) <= TOL
    assert deficit_s == deficit_d


def test_same_seed_same_plan(cfg):
    loadset, plant, params, criterion, ambient, fc, obs, sig, hr, loads = _world(cfg)
    runs = []
    for _ in range(2):
        c = StochasticMPC(cfg, plant, loadset, params, criterion, ambient, scenarios=3)
        plans, profile, _ = c.solve(obs, fc, hr.copy(), loads, sig)
        runs.append((_actions(plans), profile.copy(), c.last_objective, c.scenario_levels_used.copy()))
    assert runs[0][0] == runs[1][0]
    np.testing.assert_array_equal(runs[0][1], runs[1][1])
    assert runs[0][2] == runs[1][2]
    np.testing.assert_array_equal(runs[0][3], runs[1][3])


def test_solver_failure_falls_back_like_dt_guardian(cfg, monkeypatch):
    loadset, plant, params, criterion, ambient, fc, obs, sig, hr, loads = _world(cfg)
    controller = StochasticMPC(cfg, plant, loadset, params, criterion, ambient, scenarios=3)

    def failing(*args, **kwargs):
        raise TimeoutError("forced solver failure")

    monkeypatch.setattr(controller, "solve", failing)
    plan = controller.plan(obs, fc, hr, loads, sig)
    assert plan.solver_status in {"fallback_greedy", "hold_last"}
    assert [e.code for e in plan.escalations][0] == "OPTIMISER_FALLBACK"


def test_unknown_options_and_bad_values_are_rejected(cfg):
    loadset, plant, params, criterion, ambient, _, _, _, _, _ = _world(cfg)
    with pytest.raises(ValueError, match="unknown options"):
        StochasticMPC(cfg, plant, loadset, params, criterion, ambient, scenario_count=3)
    with pytest.raises(ValueError, match="scenarios must be at least 1"):
        StochasticMPC(cfg, plant, loadset, params, criterion, ambient, scenarios=0)
