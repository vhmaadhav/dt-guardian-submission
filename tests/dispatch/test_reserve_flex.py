"""Exercise the edge policy without granting it a future demand or outage trace."""

from dataclasses import replace

import numpy as np
import pytest
from crafted_world import INDEX, _ts, crafted

from dtg.config import load_assumptions
from dtg.dispatch.assets import Bess
from dtg.dispatch.registry import build_controller
from dtg.dispatch.types import ActionKind, Observation, Signals
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state


def _world(name="reserve_flex", soc=0.9, at="2025-05-15 19:00", observed=210):
    cfg = load_assumptions()
    b = Bess("B", 30, 15, 0.1, 0.95, 0.95, 0.95, soc)
    loadset, plant = crafted(bess=b)
    params = ThermalParams.from_config(cfg)
    model = build_controller(
        name,
        {},
        cfg=cfg,
        plant=plant,
        loadset=loadset,
        thermal=params,
        criterion=ThermalCriterion.from_config(cfg),
        ambient_fc=None,
    )
    loads = {f.id: f for f in loadset.flex_loads}
    obs = Observation(_ts(at), observed, 38, steady_state(150, 38, params), soc, dict.fromkeys(loads, True))
    signals = Signals(np.array([7.0]), np.array([True]), np.array([0.0]))
    return model, obs, loads, signals


@pytest.mark.parametrize("name", ["reserve_only", "reserve_flex"])
def test_reserve_requests_only_the_storable_energy_and_never_discharges_on_grid(name):
    model, obs, loads, signals = _world(name)
    plan = model.plan(obs, None, None, loads, signals)
    battery = [a for a in plan.actions if a.load_id == "B"]
    assert len(battery) == 1 and battery[0].kind == ActionKind.BESS_CHARGE
    assert battery[0].kw == pytest.approx(1.5 / (0.95 * 0.25))
    result = model.plant.step(obs.t, plan.actions, True)
    assert result.state["bess"]["soc"] == pytest.approx(0.95)
    assert plan.solver_status == "rule_based"
    if name == "reserve_only":
        assert plan.actions == battery


@pytest.mark.parametrize("name", ["reserve_only", "reserve_flex"])
def test_outage_is_left_to_the_islanding_plant(name):
    model, obs, loads, signals = _world(name)
    signals.supply_available[0] = False
    plan = model.plan(obs, None, None, loads, signals)
    assert not plan.actions and plan.solver_status == "no_supply"


def test_future_outages_prices_pv_and_unarrived_sessions_cannot_change_first_action():
    model, obs, loads, signals = _world()
    plan = model.plan(obs, None, None, loads, signals)
    changed = Signals(np.arange(96), np.arange(96) == 0, np.arange(96) * 100)
    filtered = {k: v for k, v in loads.items() if not k.startswith("EV-02")}
    other = model.plan(obs, object(), np.full(96, np.nan), filtered, changed)
    assert (plan.actions, plan.escalations) == (other.actions, other.escalations)
    assert not any(a.load_id.startswith("EV-02") for a in plan.actions)


def test_only_present_online_direct_loads_are_scheduled_and_thermal_pressure_defers_ev():
    model, obs, loads, signals = _world(soc=0.95)
    plan = model.plan(obs, None, None, loads, signals)
    assert {a.load_id: a.kw for a in plan.actions} == {"EV-01/2025-05-15": 0.0, "PUMP-1": 3.7}
    obs = replace(obs, endpoint_online={"PUMP-1": False, "EV-01/2025-05-15": False})
    assert not model.plan(obs, None, None, loads, signals).actions


def test_no_deadline_slack_preserves_final_slot_and_escalates_overload():
    model, obs, loads, signals = _world(soc=0.95, at="2025-05-16 06:45", observed=210)
    plan = model.plan(obs, None, None, loads, signals)
    assert any(a.load_id.startswith("EV-01") and a.kw == 1.25 for a in plan.actions)
    assert any(e.code == "INSUFFICIENT_FLEX" for e in plan.escalations)


def test_pump_does_not_overrun_after_solar_service():
    model, obs, loads, signals = _world(soc=0.95, observed=90)
    for t in INDEX[:16]:
        plan = model.plan(replace(obs, t=t), None, None, loads, signals)
        result = model.plant.step(t, plan.actions, True)
        assert result.p_kw["PUMP-1"] == 3.7
    plan = model.plan(obs, None, None, loads, signals)
    assert model.plant.step(obs.t, plan.actions, True).p_kw["PUMP-1"] == 0


def test_no_battery_and_unknown_endpoint_status_fail_closed():
    model, obs, loads, signals = _world()
    model.plant.bess = None
    obs = replace(obs, endpoint_online={}, bess_soc=None)
    assert not model.plan(obs, None, None, loads, signals).actions


def test_no_thermal_margin_blocks_even_urgent_work_and_raises_an_alarm():
    model, obs, loads, signals = _world(at="2025-05-16 06:45", observed=400)
    plan = model.plan(obs, None, None, loads, signals)
    assert all(a.kw == 0 for a in plan.actions)
    assert any(e.code == "INSUFFICIENT_FLEX" for e in plan.escalations)


def test_disruption_changes_charging_priority_but_expires():
    model, obs, loads, signals = _world(soc=0.95)
    lost = replace(signals, supply_available=np.array([False]))
    model.plan(replace(obs, t=INDEX[0]), None, None, loads, lost)
    plan = model.plan(obs, None, None, loads, signals)
    assert any(a.load_id.startswith("EV-01") and a.kw == 1.25 for a in plan.actions)
    earlier, obs, loads, signals = _world(soc=0.95)
    earlier.plan(replace(obs, t=obs.t - 101 * (INDEX[1] - INDEX[0])), None, None, loads, lost)
    plan = earlier.plan(obs, None, None, loads, signals)
    assert any(a.load_id.startswith("EV-01") and a.kw == 0 for a in plan.actions)


def test_heat_margin_shrinks_measured_thermal_budget():
    model, obs, loads, signals = _world()
    model.plan(obs, None, None, loads, signals)
    cap = model.applied_headroom_kva[0]
    model.plan(obs, None, None, loads, replace(signals, heat_alert=np.array([True])))
    assert model.applied_headroom_kva[0] == pytest.approx(0.9 * cap)


def test_heat_alert_explains_battery_charge_as_well_as_flexible_actions():
    model, obs, loads, signals = _world()
    plan = model.plan(obs, None, None, loads, replace(signals, heat_alert=np.array([True])))
    assert any(a.kind == ActionKind.BESS_CHARGE for a in plan.actions)
    assert all(a.why.reason.startswith("heat alert:") for a in plan.actions)
