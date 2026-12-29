"""Safety invariants against realised plant state, including forced failures."""

import copy
import time
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions
from dtg.dispatch.assets import ControlLevel, Tier
from dtg.dispatch.battery import reserve_soc
from dtg.dispatch.fairness import BurdenTracker, indices
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.types import ActionKind, Observation, Signals, check_actions
from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP, TZ
from dtg.simulator.loads import generate_loads, net_kva
from dtg.simulator.plant import Plant, bess_from_config
from dtg.simulator.run import resolve, run_scenario
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state

pytestmark = pytest.mark.slow


def setup():
    cfg = load_assumptions()
    cfg["bess"]["energy_kwh"]["value"] = 100
    index = pd.date_range("2025-05-15", periods=192, freq=STEP, tz=TZ)
    ambient = pd.Series(38.0, index=index)
    loads = generate_loads(index, ambient, cfg, 20261207)
    plant = Plant(loads, bess_from_config(cfg))
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg)
    controller = DTGuardian(cfg, plant, loads, params, criterion, ambient)
    for moment in index[:80]:
        plant.step(moment, [], True)
    t = index[80]
    horizon = index[80:176]
    kva = net_kva(loads).loc[horizon].to_numpy()
    forecast = QuantileForecast(horizon, {q: kva.copy() for q in [0.1, 0.5, 0.9]})
    obs = Observation(
        t, kva[0], 38.0, steady_state(180, 38, params), plant.bess.soc, {f.id: True for f in loads.flex_loads}
    )
    signals = Signals(np.full(96, 7.0), np.ones(96, dtype=bool), np.zeros(96))
    flex = {f.id: f for f in loads.flex_loads if f.deadline is None or f.deadline > t}
    return controller, obs, forecast, np.full(96, 300.0), flex, signals


def test_dwell_preserves_bau_and_shared_requirement():
    cfg = load_assumptions()
    index = pd.date_range("2025-05-15", periods=192, freq=STEP, tz=TZ)
    ambient = pd.Series(38.0, index=index)
    cfg["ev_yard"]["midday_dwell_share"]["value"] = 0
    original = generate_loads(index, ambient, cfg, 1)
    cfg["ev_yard"]["midday_dwell_share"]["value"] = 1
    dwell = generate_loads(index, ambient, cfg, 1)
    pd.testing.assert_frame_equal(original.p_kw, dwell.p_kw)
    pd.testing.assert_frame_equal(original.ev_requests, dwell.ev_requests)
    plant = Plant(dwell)
    ev = next(f for f in dwell.flex_loads if f.load_class == "ev_charger")
    controller, obs, _, _, _, _ = setup()
    controller.plant = plant
    controller.all_flex = {f.id: f for f in dwell.flex_loads}
    for t in index[:128]:
        present = plant.device_states(t)["ev"][ev.id]["present"]
        acts = (
            [controller.make_action(replace(obs, t=t), ev.id, ActionKind.SHIFT, ev.p_max_kw)]
            if present
            else []
        )
        plant.step(t, acts, True)
    state = plant.device_states()["ev"][ev.id]
    assert state["energy_delivered_kwh"] == pytest.approx(ev.energy_need_kwh)
    assert state["remaining_kwh"] == 0


def test_solver_deterministic_energy_and_control_invariants():
    c, obs, fc, hr, loads, signals = setup()
    started = time.perf_counter()
    plans, profile, deficit = c.solve(obs, fc, hr, loads, signals)
    elapsed = time.perf_counter() - started
    other = setup()[0]
    plans2, _, _ = other.solve(obs, fc, hr, loads, signals)
    assert [(a.load_id, a.kind, round(a.kw, 7)) for a in plans[obs.t]] == [
        (a.load_id, a.kind, round(a.kw, 7)) for a in plans2[obs.t]
    ]
    assert np.isfinite(profile).all()
    assert not deficit
    assert elapsed < 2
    for t in fc.index:
        actions = c.safe_actions(plans[t], replace(obs, t=t), loads)
        check_actions(actions, loads)
        for a in actions:
            if a.load_id != "BESS":
                assert loads[a.load_id].tier not in (Tier.T0, Tier.T1)
        result = c.plant.step(t, actions, True)
        assert result.dt_p_kw + result.bess_p_kw == pytest.approx(result.p_kw.sum())
        assert c.plant.bess.soc_min - 1e-9 <= c.plant.bess.soc <= c.plant.bess.soc_max + 1e-9
        for counter in result.state["curtailment"].values():
            assert counter["curtailed_continuous_min"] <= 30
            assert counter["curtailed_min_today"] <= 90
    for key, ev in c.plant.device_states()["ev"].items():
        if obs.t <= ev["arrival"] and ev["departure"] <= fc.index[-1]:
            assert ev["remaining_kwh"] < 1e-5, key


def test_offline_and_tier_never_become_actions():
    c, obs, fc, hr, loads, signals = setup()
    obs = replace(obs, endpoint_online={key: False for key in loads})
    plan = c.plan(obs, fc, hr, loads, signals)
    assert all(a.load_id == "BESS" for a in plan.actions)


def test_timeout_and_second_level_fallback(monkeypatch):
    c, obs, fc, hr, loads, signals = setup()

    def fail(*args, **kwargs):
        raise TimeoutError("forced timeout")

    monkeypatch.setattr(c, "solve", fail)
    plan = c.plan(obs, fc, hr, loads, signals)
    assert plan.solver_status == "fallback_greedy"
    assert any(e.code == "OPTIMISER_FALLBACK" for e in plan.escalations)

    def broken(*args, **kwargs):
        raise RuntimeError("greedy unavailable")

    monkeypatch.setattr("dtg.dispatch.failsafe.greedy", broken)
    plan = c.plan(obs, fc, hr, loads, signals)
    assert plan.solver_status == "hold_last"
    assert all(a.kw >= 0 for a in plan.actions)


def test_curtailment_limits_include_history():
    c, obs, fc, hr, loads, signals = setup()
    key = next(k for k, f in loads.items() if f.control is ControlLevel.OPT_IN)
    c.plant._curtail[key].curtailed_continuous_min = 30
    c.plant._curtail[key].curtailed_min_today = 90
    plans, _, _ = c.solve(obs, fc, np.full(96, 120.0), loads, signals)
    assert not any(a.load_id == key and a.kind is ActionKind.CURTAIL for a in plans[obs.t])


def test_fairness_and_reserve():
    assert indices([0, 0]) == {"jain": 1.0, "gini": 0.0, "spread": 0.0, "worst_served": 0.0}
    assert indices([0, 10])["gini"] == 0.5
    tracker = BurdenTracker()
    t = pd.Timestamp("2025-05-15", tz=TZ)
    tracker.add(t, "a", 15, 1)
    assert tracker.median(t, ["a", "b"]) == 7.5
    assert tracker.totals(t + pd.Timedelta(days=7), ["a"])["a"] == [0, 0]
    c, _, fc, _, _, signals = setup()
    low = reserve_soc(c.plant.bess, fc, signals, c.cfg)
    high = reserve_soc(c.plant.bess, fc, replace(signals, supply_available=np.zeros(96, dtype=bool)), c.cfg)
    assert c.plant.bess.soc_min <= low < high <= c.plant.bess.soc_max


def test_injected_timeout_runner():
    spec = resolve("scenarios/smoke.yaml")[0]
    spec["controller"] = {"name": "dt_guardian"}
    spec["events"]["overrides"]["disable"].remove("timeouts")
    spec["overrides"] = {"events.optimiser_timeout_prob": 1.0}
    result = run_scenario(copy.deepcopy(spec), write=False)
    assert (result.timeseries.solver_status == "fallback_greedy").all()
    assert any(e.type == "ESCALATION" and e.payload["code"] == "OPTIMISER_FALLBACK" for e in result.events)


def test_insufficient_flex_is_explicit_and_verification_bounded():
    c, obs, fc, hr, loads, signals = setup()
    obs = replace(obs, endpoint_online={key: False for key in loads})
    plan = c.plan(obs, fc, np.full(96, 50.0), loads, signals)
    assert any(e.code == "INSUFFICIENT_FLEX" for e in plan.escalations)
    assert c.last_diagnostics["verify_solves"] <= 3


def test_midday_session_never_exceeds_battery_capacity():
    cfg = load_assumptions()
    cfg["ev_yard"]["battery_usable_kwh"]["value"] = 2
    cfg["ev_yard"]["midday_dwell_share"]["value"] = 1
    index = pd.date_range("2025-05-15", periods=128, freq=STEP, tz=TZ)
    loadset = generate_loads(index, pd.Series(38.0, index=index), cfg, 1)
    plant = Plant(loadset)
    c, obs, _, _, _, _ = setup()
    c.plant = plant
    c.all_flex = {f.id: f for f in loadset.flex_loads}
    ev = next(f for f in loadset.flex_loads if f.load_class == "ev_charger")
    for t in index:
        action = c.make_action(replace(obs, t=t), ev.id, ActionKind.SHIFT, ev.p_max_kw)
        plant.step(t, [action], True)
    state = plant.device_states()["ev"][ev.id]
    assert state["energy_delivered_kwh"] == pytest.approx(2)
    assert state["remaining_kwh"] > 0  # excess demand is explicit, not silently reduced


@pytest.mark.slow
def test_overloaded_low_participation_never_silently_exceeds_headroom():
    spec = resolve("scenarios/overloaded_1p5.yaml")[0]
    spec["controller"] = {"name": "dt_guardian"}
    spec["overrides"].update(
        {f"neighbourhood.{x}_opt_in_share_pct": 20 for x in ["low_income", "middle_income", "higher_use"]}
    )
    # Full three-day stress scenario with a tight solve budget exercises fail-safe dispatch.
    spec["overrides"]["dispatch.solver_timeout_s"] = 0.1
    result = run_scenario(spec, write=False)
    excess = result.timeseries.dt_kva > result.timeseries.headroom_kva + 1e-6
    escalated = {
        e.t for e in result.events if e.type == "ESCALATION" and e.payload["code"] == "INSUFFICIENT_FLEX"
    }
    assert set(result.timeseries.index[excess]) <= escalated


@pytest.mark.parametrize("battery", [False, True])
def test_planned_outage_has_zero_grid_exchange(battery):
    controller, obs, forecast, headroom, loads, signals = setup()
    if not battery:
        controller.plant.bess = None
    available = signals.supply_available.copy()
    available[8:16] = False
    signals = replace(signals, supply_available=available)
    _, profile, _ = controller.solve(obs, forecast, headroom, loads, signals)
    np.testing.assert_allclose(profile[8:16], 0, atol=1e-10)
    assert np.max(profile[available]) > 0
