"""Tests for the plant: device state and action semantics (#25, part A). Loads are SYNTHETIC."""

import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions, value
from dtg.dispatch.assets import Bess, Tier
from dtg.dispatch.types import Action, ActionKind, WhyRecord
from dtg.rng import DEFAULT_SEED
from dtg.schema import STEP, TZ
from dtg.simulator.loads import design_hot_inputs, generate_loads
from dtg.simulator.plant import Plant, bess_from_config

DT_H = 0.25  # hours per step


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions()


@pytest.fixture(scope="module")
def design_day(cfg):
    """Index and loads for the first design-hot day (96 steps)."""
    index, ambient, _ = design_hot_inputs(cfg)
    day = index[index.normalize() == index[0].normalize()]
    assert len(day) == 96
    return day, generate_loads(day, ambient.reindex(day), cfg, DEFAULT_SEED, "DT-REF")


@pytest.fixture(scope="module")
def three_days(cfg):
    index = pd.date_range("2025-05-10", periods=3 * 96, freq=STEP, tz=TZ)
    ambient = pd.Series(np.full(len(index), 38.0), index=index)
    return index, generate_loads(index, ambient, cfg, DEFAULT_SEED, "DT-REF")


def _why(load_id: str, tier: Tier = Tier.T3) -> WhyRecord:
    return WhyRecord(
        load_id=load_id,
        tier=tier,
        reason="test",
        kva_impact=0.0,
        requirement=None,
        burden_min_today=0.0,
        tier_median_min=0.0,
        deadline_met=None,
    )


def _act(t, load_id, kind, kw=0.0, tier=Tier.T3):
    return Action(t=pd.Timestamp(t), load_id=load_id, kind=kind, kw=kw, why=_why(load_id, tier))


def _run(plant, index, actions_by_t=None, supply=None):
    """Step the plant over ``index``. ``actions_by_t`` maps a timestamp to a list of actions."""
    actions_by_t = actions_by_t or {}
    supply = supply or {}
    return [plant.step(t, actions_by_t.get(t, []), supply.get(t, True)) for t in index]


def _sessions(loadset):
    return [f for f in loadset.flex_loads if f.load_class == "ev_charger"]


def _ids_of(loadset, control):
    return list(loadset.meta.loc[loadset.meta["control"] == control, "id"])


def _pumps(loadset):
    return [c for c in _ids_of(loadset, "direct") if c.startswith("PUMP")]


def _busiest_ac(loads, index):
    """The opt-in circuit and step with the largest BAU demand on the first day."""
    ac_ids = _ids_of(loads, "opt_in")
    totals = loads.p_kw.loc[index[:96], ac_ids]
    cid = totals.sum().idxmax()
    return cid, totals[cid].idxmax()


# ---------------------------------------------------------------- BAU and config


def test_no_actions_reproduces_bau_on_design_day(design_day):
    index, loads = design_day
    results = _run(Plant(loads), index)
    p = np.vstack([r.p_kw.to_numpy() for r in results])
    q = np.vstack([r.q_kvar.to_numpy() for r in results])
    assert np.allclose(p, loads.p_kw.to_numpy(), rtol=0, atol=1e-9)
    assert np.allclose(q, loads.q_kvar.to_numpy(), rtol=0, atol=1e-9)
    assert all(r.unserved_kw.sum() == 0 for r in results)
    assert all(r.curtailed_kw == 0 and r.shifted_kw == 0 for r in results)
    assert all(r.bess_p_kw == 0 for r in results)
    assert np.allclose([r.dt_p_kw for r in results], loads.p_kw.sum(axis=1).to_numpy(), atol=1e-9)


def test_no_action_pump_run_minutes_match_daily_run_hours(design_day, cfg):
    index, loads = design_day
    results = _run(Plant(loads), index)
    pumps = _pumps(loads)
    assert pumps, "design day has pumps"
    last = results[-1].state["pumps"]
    for pump in pumps:
        assert last[pump]["run_minutes_today"] == pytest.approx(value(cfg, "pumps.daily_run_h") * 60)


def test_bess_from_config_is_none_at_zero_and_built_otherwise(cfg):
    assert bess_from_config(cfg) is None
    tuned = load_assumptions()
    tuned["bess"]["energy_kwh"]["value"] = 50
    bess = bess_from_config(tuned)
    assert isinstance(bess, Bess)
    assert bess.energy_kwh == 50
    assert bess.soc == pytest.approx(value(cfg, "bess.soc_init"))
    assert bess.p_max_kw == pytest.approx(value(cfg, "bess.p_max_kw"))


def test_steps_must_increase_and_stay_on_the_index(three_days):
    index, loads = three_days
    plant = Plant(loads)
    plant.step(index[5], [], True)
    with pytest.raises(ValueError, match="increasing"):
        plant.step(index[4], [], True)
    with pytest.raises(ValueError, match="not a step"):
        plant.step(pd.Timestamp("2025-05-10 00:07", tz=TZ), [], True)


def test_action_for_another_step_is_ignored(three_days):
    index, loads = three_days
    ac = _ids_of(loads, "opt_in")[0]
    plant = Plant(loads)
    result = plant.step(index[3], [_act(index[7], ac, ActionKind.CURTAIL, kw=1e6)], True)
    assert result.curtailed_kw == 0
    assert result.p_kw[ac] == pytest.approx(loads.p_kw.loc[index[3], ac])


# ---------------------------------------------------------------- EV sessions


def test_ev_setpoint_zero_then_charge_tracks_delivered_energy(three_days):
    index, loads = three_days
    session = _sessions(loads)[0]
    vehicle = session.id.split("/")[0]
    present = [t for t in index if session.earliest <= t < session.deadline]
    assert len(present) > 8
    held, later = present[:8], present[8:]  # first 2 h held at zero, then full charger power
    actions = {t: [_act(t, session.id, ActionKind.SHIFT, kw=0.0)] for t in held}
    actions.update({t: [_act(t, session.id, ActionKind.SHIFT, kw=session.p_max_kw)] for t in later})
    plant = Plant(loads)
    results = _run(plant, index, actions)

    for r in results:
        if r.t in held:
            assert r.p_kw[vehicle] == 0
    # The vehicle has one session per day; only this session's window counts here.
    charged = sum(r.p_kw[vehicle] for r in results if session.earliest <= r.t < session.deadline) * DT_H
    expected = min(session.energy_need_kwh, session.p_max_kw * DT_H * len(later))
    assert charged == pytest.approx(expected, abs=1e-9)
    state = plant.device_states()["ev"][session.id]
    assert state["energy_delivered_kwh"] == pytest.approx(charged, abs=1e-9)
    assert state["energy_delivered_kwh"] <= session.energy_need_kwh + 1e-9


def test_ev_cannot_charge_when_absent(three_days):
    index, loads = three_days
    session = _sessions(loads)[0]
    vehicle = session.id.split("/")[0]
    before = session.earliest - STEP
    assert before in index
    plant = Plant(loads)
    _run(plant, [t for t in index if t < before])
    result = plant.step(before, [_act(before, session.id, ActionKind.SHIFT, kw=session.p_max_kw)], True)
    assert result.p_kw[vehicle] == 0
    assert any("not present" in note for note in result.notes)
    assert plant.device_states()["ev"][session.id]["energy_delivered_kwh"] == 0


def test_ev_never_exceeds_need_when_always_charging(three_days):
    index, loads = three_days
    sessions = _sessions(loads)
    actions = {
        t: [_act(t, s.id, ActionKind.SHIFT, kw=s.p_max_kw) for s in sessions if s.earliest <= t < s.deadline]
        for t in index
    }
    plant = Plant(loads)
    _run(plant, index, actions)
    states = plant.device_states()["ev"]
    for s in sessions:
        assert states[s.id]["energy_delivered_kwh"] <= s.energy_need_kwh + 1e-9
    assert any(states[s.id]["energy_delivered_kwh"] > 0 for s in sessions)


def test_ev_bau_charges_no_more_than_need(three_days):
    index, loads = three_days
    session = _sessions(loads)[0]
    vehicle = session.id.split("/")[0]
    plant = Plant(loads)
    results = _run(plant, index)
    charged = sum(r.p_kw[vehicle] for r in results if session.earliest <= r.t < session.deadline) * DT_H
    assert charged <= session.energy_need_kwh + 1e-9
    assert plant.device_states()["ev"][session.id]["energy_delivered_kwh"] == pytest.approx(charged, abs=1e-9)


def test_ev_bau_matches_loadset_when_no_action(three_days):
    """The energy-driven BAU reproduces the uncontrolled arrival-to-need charging in the LoadSet."""
    index, loads = three_days
    results = _run(Plant(loads), index)
    for session in _sessions(loads):
        vehicle = session.id.split("/")[0]
        window = [r for r in results if session.earliest <= r.t < session.deadline]
        assert sum(r.p_kw[vehicle] for r in window) * DT_H <= session.energy_need_kwh + 1e-9
        assert [r.p_kw[vehicle] for r in window] == pytest.approx(
            list(loads.p_kw.loc[[r.t for r in window], vehicle]), abs=1e-9
        )


def test_ev_vehicle_id_is_not_an_action_target(three_days):
    index, loads = three_days
    with pytest.raises(ValueError, match="session id"):
        Plant(loads).step(index[0], [_act(index[0], "EV-01", ActionKind.SHIFT, kw=1.0)], True)


# ---------------------------------------------------------------- opt-in circuits and direct loads


def test_curtail_ac_reduces_by_kw_and_is_clipped_to_bau(three_days):
    index, loads = three_days
    cid, t = _busiest_ac(loads, index)
    bau = loads.p_kw.loc[t, cid]
    assert bau > 0
    pf = loads.meta.set_index("id").loc[cid, "pf"]
    steps_before = [s for s in index if s < t]

    partial = Plant(loads)
    _run(partial, steps_before)
    half = partial.step(t, [_act(t, cid, ActionKind.CURTAIL, kw=bau / 2)], True)
    assert half.p_kw[cid] == pytest.approx(bau / 2)
    assert half.curtailed_kw == pytest.approx(bau / 2)
    assert half.q_kvar[cid] == pytest.approx(half.p_kw[cid] * np.tan(np.arccos(pf)))

    over = Plant(loads)
    _run(over, steps_before)
    full = over.step(t, [_act(t, cid, ActionKind.CURTAIL, kw=10 * bau)], True)
    assert full.p_kw[cid] == pytest.approx(0.0)
    assert full.curtailed_kw == pytest.approx(bau)
    assert full.realised_kw[cid] == pytest.approx(bau)


def test_curtailment_counters_update_and_continuous_resets(three_days):
    index, loads = three_days
    cid, t = _busiest_ac(loads, index)
    nxt = t + STEP
    plant = Plant(loads)
    _run(plant, [s for s in index if s < t])
    plant.step(t, [_act(t, cid, ActionKind.CURTAIL, kw=1e6)], True)
    state = plant.device_states()["curtailment"][cid]
    assert state["curtailed_min_today"] == pytest.approx(15)
    assert state["curtailed_continuous_min"] == pytest.approx(15)
    assert state["curtailed_kwh"] == pytest.approx(loads.p_kw.loc[t, cid] * DT_H)

    plant.step(nxt, [], True)  # not curtailed: continuous run resets, daily total stays
    state = plant.device_states()["curtailment"][cid]
    assert state["curtailed_continuous_min"] == 0
    assert state["curtailed_min_today"] == pytest.approx(15)

    after = nxt + STEP
    if after in index and loads.p_kw.loc[after, cid] > 0:
        plant.step(after, [_act(after, cid, ActionKind.CURTAIL, kw=1e6)], True)
        state = plant.device_states()["curtailment"][cid]
        assert state["curtailed_continuous_min"] == pytest.approx(15)
        assert state["curtailed_min_today"] == pytest.approx(30)


def test_curtail_on_pump_is_setpoint_below_bau(three_days):
    index, loads = three_days
    pump = _pumps(loads)[0]
    t = next(s for s in index if loads.p_kw.loc[s, pump] > 0)
    bau = loads.p_kw.loc[t, pump]
    plant = Plant(loads)
    _run(plant, [s for s in index if s < t])
    result = plant.step(t, [_act(t, pump, ActionKind.CURTAIL, kw=bau / 4)], True)
    assert result.p_kw[pump] == pytest.approx(bau * 3 / 4)


def test_restore_is_bau(three_days):
    index, loads = three_days
    cid, t = _busiest_ac(loads, index)
    plant = Plant(loads)
    _run(plant, [s for s in index if s < t])
    result = plant.step(t, [_act(t, cid, ActionKind.RESTORE)], True)
    assert result.p_kw[cid] == pytest.approx(loads.p_kw.loc[t, cid])
    assert result.curtailed_kw == 0


def test_pump_setpoint_is_clipped_to_rating_and_counts_minutes(three_days):
    index, loads = three_days
    pump = _pumps(loads)[0]
    rating = float(loads.meta.set_index("id").loc[pump, "p_max_kw"])
    t_off = next(s for s in index if loads.p_kw.loc[s, pump] == 0)
    plant = Plant(loads)
    _run(plant, [s for s in index if s < t_off])
    result = plant.step(t_off, [_act(t_off, pump, ActionKind.SHIFT, kw=2 * rating)], True)
    assert result.p_kw[pump] == pytest.approx(rating)
    assert result.shifted_kw == pytest.approx(rating)
    assert result.state["pumps"][pump]["run_minutes_today"] == pytest.approx(15)


# ---------------------------------------------------------------- battery


def _battery(soc=0.5, energy=10.0):
    return Bess(
        id="BESS",
        energy_kwh=energy,
        p_max_kw=50.0,
        soc_min=0.1,
        soc_max=0.95,
        eta_charge=0.95,
        eta_discharge=0.95,
        soc=soc,
    )


def test_battery_charge_respects_soc_headroom_and_efficiency(three_days):
    index, loads = three_days
    plant = Plant(loads, bess=_battery(soc=0.5))
    t0 = index[0]
    r = plant.step(t0, [_act(t0, "BESS", ActionKind.BESS_CHARGE, kw=100.0)], True)
    limit = (0.95 - 0.5) * 10 / (0.95 * DT_H)  # SoC headroom binds before the 50 kW power limit
    assert -r.bess_p_kw == pytest.approx(limit)
    soc = plant.device_states()["bess"]["soc"]
    assert soc == pytest.approx(0.95)
    assert (soc - 0.5) * 10 == pytest.approx(limit * DT_H * 0.95)  # stored = grid energy times eta_c
    assert r.dt_p_kw == pytest.approx(r.p_kw.sum() + limit)  # charging adds to DT import


def test_battery_charge_power_limit_binds_when_soc_is_low(three_days):
    index, loads = three_days
    plant = Plant(loads, bess=_battery(soc=0.1, energy=1000.0))
    t0 = index[0]
    r = plant.step(t0, [_act(t0, "BESS", ActionKind.BESS_CHARGE, kw=100.0)], True)
    assert -r.bess_p_kw == pytest.approx(50.0)


def test_battery_charge_at_soc_max_does_nothing(three_days):
    index, loads = three_days
    plant = Plant(loads, bess=_battery(soc=0.95))
    t0 = index[0]
    r = plant.step(t0, [_act(t0, "BESS", ActionKind.BESS_CHARGE, kw=20.0)], True)
    assert r.bess_p_kw == 0
    assert plant.device_states()["bess"]["soc"] == pytest.approx(0.95)


def test_battery_discharge_respects_soc_min_and_efficiency(three_days):
    index, loads = three_days
    plant = Plant(loads, bess=_battery(soc=0.11))
    t0 = index[0]
    r = plant.step(t0, [_act(t0, "BESS", ActionKind.BESS_DISCHARGE, kw=100.0)], True)
    power = (0.11 - 0.1) * 10 * 0.95 / DT_H  # energy above soc_min, delivered through eta_d
    assert r.bess_p_kw == pytest.approx(power)
    assert plant.device_states()["bess"]["soc"] == pytest.approx(0.1)


def test_battery_round_trip_obeys_efficiency(three_days):
    index, loads = three_days
    plant = Plant(loads, bess=_battery(soc=0.5))
    t0, t1 = index[0], index[1]
    charge = plant.step(t0, [_act(t0, "BESS", ActionKind.BESS_CHARGE, kw=10.0)], True)
    soc_mid = plant.device_states()["bess"]["soc"]
    stored = (soc_mid - 0.5) * 10
    assert stored == pytest.approx(-charge.bess_p_kw * DT_H * 0.95)
    discharge = plant.step(t1, [_act(t1, "BESS", ActionKind.BESS_DISCHARGE, kw=1e6)], True)
    removed = (soc_mid - plant.device_states()["bess"]["soc"]) * 10
    assert removed * 0.95 == pytest.approx(discharge.bess_p_kw * DT_H)  # delivered = removed times eta_d


# ---------------------------------------------------------------- outage


def test_outage_main_loads_zero_and_unserved_equals_bau(three_days):
    index, loads = three_days
    t = index[60]  # evening, so EV and AC demand is present
    plant = Plant(loads)
    _run(plant, [s for s in index if s < t])
    r = plant.step(t, [], False)
    crit = list(loads.meta.loc[loads.meta["critical_bus"], "id"])
    main = [c for c in loads.p_kw.columns if c not in crit]
    assert (r.p_kw[main] == 0).all()
    assert np.allclose(r.unserved_kw[main], loads.p_kw.loc[t, main])
    assert r.dt_p_kw == pytest.approx(0.0)
    assert r.critical_served_kw == 0
    assert r.critical_unserved_kw == pytest.approx(loads.p_kw.loc[t, crit].sum())


def test_outage_ev_keeps_remaining_requirement(three_days):
    index, loads = three_days
    session = _sessions(loads)[0]
    vehicle = session.id.split("/")[0]
    t = next(s for s in index if s >= session.earliest)
    plant = Plant(loads)
    _run(plant, [s for s in index if s < t])
    before = plant.device_states()["ev"][session.id]["energy_delivered_kwh"]
    r = plant.step(t, [_act(t, session.id, ActionKind.SHIFT, kw=session.p_max_kw)], False)
    assert r.bau_kw[vehicle] > 0  # the session is present and would have charged
    assert r.p_kw[vehicle] == 0
    assert r.unserved_kw[vehicle] == pytest.approx(r.bau_kw[vehicle])
    assert plant.device_states()["ev"][session.id]["energy_delivered_kwh"] == pytest.approx(before)
    assert any("void" in note for note in r.notes)


def test_outage_critical_served_from_bess_until_soc_min(three_days):
    index, loads = three_days
    crit = list(loads.meta.loc[loads.meta["critical_bus"], "id"])
    bess = Bess(
        id="BESS",
        energy_kwh=2.0,
        p_max_kw=50.0,
        soc_min=0.1,
        soc_max=0.95,
        eta_charge=0.95,
        eta_discharge=0.95,
        soc=0.9,
    )
    t, t_next = index[40], index[41]
    plant = Plant(loads, bess=bess)
    _run(plant, [s for s in index if s < t])
    demand = loads.p_kw.loc[t, crit].sum()
    cap = (0.9 - 0.1) * 2.0 * 0.95 / DT_H  # energy above soc_min, through eta_d, per step
    first = plant.step(t, [], False)
    assert first.critical_served_kw == pytest.approx(min(demand, 50.0, cap))
    assert first.critical_unserved_kw == pytest.approx(demand - first.critical_served_kw)
    assert plant.device_states()["bess"]["soc"] == pytest.approx(0.1)
    second = plant.step(t_next, [], False)
    assert second.critical_served_kw == 0
    assert second.critical_unserved_kw == pytest.approx(loads.p_kw.loc[t_next, crit].sum())


def test_outage_with_no_battery_leaves_all_critical_unserved(three_days):
    index, loads = three_days
    crit = list(loads.meta.loc[loads.meta["critical_bus"], "id"])
    t = index[40]
    plant = Plant(loads)
    _run(plant, [s for s in index if s < t])
    r = plant.step(t, [], False)
    assert r.critical_served_kw == 0
    assert r.critical_unserved_kw == pytest.approx(loads.p_kw.loc[t, crit].sum())
    assert np.allclose(r.unserved_kw[crit], loads.p_kw.loc[t, crit])


def test_outage_voids_battery_charge_and_still_discharges_to_critical(three_days):
    index, loads = three_days
    plant = Plant(loads, bess=_battery(soc=0.5))
    t = index[0]
    r = plant.step(t, [_act(t, "BESS", ActionKind.BESS_CHARGE, kw=20.0)], False)
    assert r.bess_p_kw >= 0  # no charging; discharge only
    assert plant.device_states()["bess"]["soc"] < 0.5
    assert any("void" in note for note in r.notes)


def test_outage_is_not_counted_as_curtailment(three_days):
    index, loads = three_days
    cid, t = _busiest_ac(loads, index)
    plant = Plant(loads)
    _run(plant, [s for s in index if s < t])
    r = plant.step(t, [_act(t, cid, ActionKind.CURTAIL, kw=1e6)], False)
    assert r.curtailed_kw == 0
    assert plant.device_states()["curtailment"][cid]["curtailed_min_today"] == 0


# ---------------------------------------------------------------- reactive power, DR, validation


def test_q_scales_with_p_for_controlled_loads(three_days):
    index, loads = three_days
    cid, _ = _busiest_ac(loads, index)
    meta = loads.meta.set_index("id")
    vehicles = sorted({f.id.split("/")[0] for f in _sessions(loads)})
    controlled = _ids_of(loads, "opt_in") + _pumps(loads) + vehicles
    actions = {t: [_act(t, cid, ActionKind.CURTAIL, kw=0.3)] for t in index if t.hour == 22}
    results = _run(Plant(loads), index, actions)
    for r in results:
        for c in controlled:
            tan = np.tan(np.arccos(meta.loc[c, "pf"]))
            assert r.q_kvar[c] == pytest.approx(r.p_kw[c] * tan, abs=1e-9), c


def test_dr_request_is_logged_without_physical_effect(three_days):
    index, loads = three_days
    t = index[30]
    r = Plant(loads).step(t, [_act(t, "LIGHTING", ActionKind.DR_REQUEST, kw=1.0)], True)
    assert r.p_kw["LIGHTING"] == pytest.approx(loads.p_kw.loc[t, "LIGHTING"])
    assert "LIGHTING" in r.dr_requests


def _invalid_action(loads, t, name):
    ac = _ids_of(loads, "opt_in")[0]
    cases = {
        "shift on opt-in": [_act(t, ac, ActionKind.SHIFT, kw=1.0)],
        "unknown load": [_act(t, "NOPE", ActionKind.CURTAIL, kw=1.0)],
        "behavioural load": [_act(t, "LIGHTING", ActionKind.CURTAIL, kw=1.0)],
        "T0 load dr": [_act(t, "CLINIC", ActionKind.DR_REQUEST, tier=Tier.T0)],
        "negative kw": [_act(t, ac, ActionKind.CURTAIL, kw=-1.0)],
        "two physical actions": [_act(t, ac, ActionKind.CURTAIL, kw=1.0), _act(t, ac, ActionKind.RESTORE)],
        "bess without battery": [_act(t, "BESS", ActionKind.BESS_CHARGE, kw=1.0)],
    }
    return cases[name]


@pytest.mark.parametrize(
    "name",
    [
        "shift on opt-in",
        "unknown load",
        "behavioural load",
        "T0 load dr",
        "negative kw",
        "two physical actions",
        "bess without battery",
    ],
)
def test_invalid_actions_are_rejected(three_days, name):
    index, loads = three_days
    t = index[0]
    with pytest.raises(ValueError):
        Plant(loads).step(t, _invalid_action(loads, t, name), True)


def test_plant_rejects_zero_energy_battery(three_days):
    _, loads = three_days
    with pytest.raises(ValueError):
        Plant(loads, bess=_battery(energy=0.0))
