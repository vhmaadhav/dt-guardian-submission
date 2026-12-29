"""Corrupt one piece of a finished simulation and require an independent rejection."""

from dataclasses import replace
from pathlib import Path

import pytest

from dtg.dispatch.assets import ControlLevel, Tier
from dtg.dispatch.types import Action, ActionKind, Plan, WhyRecord
from dtg.experiments.trace_audit import audit_trace
from dtg.schema import STEP
from dtg.simulator.events import Event
from dtg.simulator.run import ScenarioRun


def _finished(spec):
    run = ScenarioRun(spec)
    for i in range(run.n_steps):
        ctx = run.begin_step(i)
        run.apply(ctx, run.plan_with(run.controller, ctx))
    run.finish(write=False)
    return run


def _spec(controller, capacity):
    return {
        "name": "audit_synthetic",
        "days": {"synthetic": {"tmax": 43, "tmin": 29}},
        "controller": {"name": controller},
        "bess_kwh": capacity,
        "bess_topology": "lv_busbar",
        "overrides": {"bess.p_max_kw": 10, "bess.soc_init": 0.45},
        "events": {
            "overrides": {
                "outages_local": [["00:00", "02:00"], ["21:00", "23:00"]],
                "disable": ["comms", "meter", "timeouts"],
            }
        },
    }


@pytest.fixture(scope="module")
def battery():
    return _finished(_spec("battery_only", 20))


@pytest.fixture(scope="module")
def tariff():
    return _finished(_spec("tariff_dr", 0))


def test_audit_accepts_charging_depletion_and_unserved_critical_load(battery):
    assert any(r["bess_p_kw"] < 0 for r in battery.rows)
    assert any(r["bess_p_kw"] > 0 for r in battery.rows)
    assert any(r["critical_unserved_kw"] > 0 for r in battery.rows)
    audit_trace(battery)


def test_audit_accepts_no_battery_and_authorized_shifts(tariff):
    assert any(e.type == "ACTION" for e in tariff.events)
    assert tariff.rows[0]["critical_unserved_kw"] > 0
    audit_trace(tariff)


def test_disjoint_days_reset_thermal_memory_but_keep_ageing_and_soc(monkeypatch):
    run = _finished(Path(__file__).resolve().parents[2] / "scenarios" / "outage_4h.yaml")
    i = next(i for i in range(1, run.n_steps) if run.index[i] - run.index[i - 1] != STEP)
    audit_trace(run)
    monkeypatch.setitem(run.rows[i], "loss_of_life_h", 0.0)
    with pytest.raises(ValueError, match="loss_of_life_h"):
        audit_trace(run)


@pytest.mark.parametrize(
    ("field", "corruption"),
    [
        ("top_oil_c", 21.0),
        ("hot_spot_c", 25.0),
        ("rel_ageing", float("nan")),
        ("loss_of_life_h", float("inf")),
        ("dt_kva", 9.0),
        ("dt_p_kw", 1.0),
        ("dt_q_kvar", 5.0),
        ("ambient_c", float("nan")),
        ("curtailed_kw", float("nan")),
        ("fc_p90_kva", float("inf")),
        ("supply_available", True),
        ("bess_soc", 0.99),
        ("bess_p_kw", -1.0),
        ("critical_unserved_kw", float("nan")),
    ],
)
def test_audit_rejects_corrupt_first_outage_step(battery, monkeypatch, field, corruption):
    monkeypatch.setitem(battery.rows[0], field, corruption)
    with pytest.raises(ValueError, match=field):
        audit_trace(battery)


def test_cannot_hide_essential_eens_by_moving_demand_to_served(tariff, monkeypatch):
    row = tariff.rows[0]
    monkeypatch.setitem(row, "critical_served_kw", row["critical_unserved_kw"])
    monkeypatch.setitem(row, "critical_unserved_kw", 0.0)
    with pytest.raises(ValueError, match="critical_"):
        audit_trace(tariff)


def test_unexplained_grid_import_does_not_pass_even_with_consistent_kva(battery, monkeypatch):
    row = next(r for r in battery.rows if r["supply_available"])
    monkeypatch.setitem(row, "dt_p_kw", 0.0)
    monkeypatch.setitem(row, "dt_kva", abs(row["dt_q_kvar"]))
    with pytest.raises(ValueError, match="dt_p_kw"):
        audit_trace(battery)


def test_charge_replay_uses_configured_efficiency_and_command(battery, monkeypatch):
    i = next(i for i, row in enumerate(battery.rows) if row["bess_p_kw"] < 0)
    row = battery.rows[i]
    lossless_soc = battery.rows[i - 1]["bess_soc"] - row["bess_p_kw"] * 0.25 / 20
    with monkeypatch.context() as patch:
        patch.setitem(row, "bess_soc", lossless_soc)
        with pytest.raises(ValueError, match="bess_soc"):
            audit_trace(battery)
    action = next(e for e in battery.events if e.type == "ACTION" and e.t == battery.index[i])
    monkeypatch.setitem(action.payload, "kw", 0.0)
    with pytest.raises(ValueError, match="bess_p_kw|realised_kw"):
        audit_trace(battery)


def test_truncated_trace_fails_closed(battery, monkeypatch):
    monkeypatch.setattr(battery, "rows", battery.rows[:-1])
    with pytest.raises(ValueError, match="length|incomplete"):
        audit_trace(battery)


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"tier": Tier.T0}, "T0"),
        ({"tier": Tier.T1}, "T1"),
        ({"consent": False}, "consent"),
        ({"control": ControlLevel.BEHAVIOURAL}, "control"),
    ],
)
def test_real_permissions_override_event_labels(tariff, monkeypatch, changes, error):
    action = next(e for e in tariff.events if e.type == "ACTION")
    load_id = action.payload["load_id"]
    monkeypatch.setitem(tariff.flex, load_id, replace(tariff.flex[load_id], **changes))
    with pytest.raises(ValueError, match=error):
        audit_trace(tariff)


def test_offline_endpoint_cannot_be_commanded(tariff, monkeypatch):
    action = next(e for e in tariff.events if e.type == "ACTION")
    window = (action.t, action.t + STEP, f"endpoint:{action.payload['load_id']}")
    monkeypatch.setattr(tariff.schedule, "comms_loss", [window])
    with pytest.raises(ValueError, match="offline"):
        audit_trace(tariff)


def test_forged_event_cannot_pass_off_critical_load_as_t3(tariff, monkeypatch):
    critical = tariff.loads.meta.loc[tariff.loads.meta.critical_bus, "id"].iloc[0]
    payload = {"kind": "shift", "load_id": critical, "kw": 1.0, "realised_kw": 1.0, "tier": "T3"}
    event = Event(tariff.index[20], "ACTION", payload)
    monkeypatch.setattr(tariff, "events", [*tariff.events, event])
    with pytest.raises(ValueError, match="T0"):
        audit_trace(tariff)


@pytest.fixture(scope="module")
def dwell():
    """One truncated session with a 2 kW charger, 3 kWh request and 1 kWh usable capacity."""
    spec = _spec("no_control", 0)
    spec["overrides"].update(
        {
            "ev_yard.vehicles": 1,
            "ev_yard.midday_dwell_share": 1.0,
            "ev_yard.charger_kw_lo": 2.0,
            "ev_yard.charger_kw_hi": 2.0,
            "ev_yard.daily_need_kwh_lo": 3.0,
            "ev_yard.daily_need_kwh_hi": 3.0,
            "ev_yard.battery_usable_kwh": 1.0,
        }
    )
    spec["events"]["overrides"]["outages_local"] = [["13:00", "13:15"]]
    run = ScenarioRun(spec)
    ev = next(f for f in run.flex.values() if f.load_class == "ev_charger")
    why = WhyRecord(ev.id, ev.tier, "test delivery", 0, None, 0, 0, None)
    commands = {
        run.index[51]: (ActionKind.SHIFT, 3.0),  # 12:45, rate-limited to 2 kW
        run.index[52]: (ActionKind.SHIFT, 3.0),  # 13:00, no supply
        run.index[53]: (ActionKind.RESTORE, 0.0),  # no default charge in extra dwell
        ev.earliest: (ActionKind.CURTAIL, 1.0),  # arrival, 1 kW delivered and 1 kW curtailed
    }
    for i, t in enumerate(run.index):
        ctx = run.begin_step(i)
        actions = [Action(t, ev.id, *commands[t], why)] if t in commands else []
        run.apply(ctx, Plan(t, actions, [], "optimal", 0.0))
    run.finish(write=False)
    return run, ev


def test_replay_observed_service_even_when_departure_is_after_run_end(dwell):
    run, ev = dwell
    assert ev.deadline > run.index[-1] + STEP
    assert [r["ev_kw"] for r in run.rows[50:54]] == [0.0, 2.0, 0.0, 0.0]
    start = run.index.get_loc(ev.earliest)
    assert [r["ev_kw"] for r in run.rows[start : start + 3]] == [1.0, 1.0, 0.0]
    audit_trace(run)


@pytest.mark.parametrize("slot", [51, 52])
def test_individual_ev_setpoint_cannot_claim_fictitious_delivery(dwell, monkeypatch, slot):
    run, _ = dwell
    action = next(e for e in run.events if e.type == "ACTION" and e.t == run.index[slot])
    monkeypatch.setitem(action.payload, "realised_kw", 0.75)
    with pytest.raises(ValueError, match="realised_kw"):
        audit_trace(run)


def test_audit_rejects_phantom_ev_shift_before_presence(dwell, monkeypatch):
    run, ev = dwell
    payload = {"kind": "shift", "load_id": ev.id, "kw": 1.0, "realised_kw": 1.0, "tier": "T3"}
    monkeypatch.setattr(run, "events", [*run.events, Event(run.index[40], "ACTION", payload)])
    with pytest.raises(ValueError, match="realised_kw"):
        audit_trace(run)


def test_ev_aggregate_is_checked_before_net_power(dwell, monkeypatch):
    run, ev = dwell
    row = run.rows[run.index.get_loc(ev.earliest) + 1]
    monkeypatch.setitem(row, "ev_kw", 2.0)  # only 0.25 kWh remained before this final charge
    with pytest.raises(ValueError, match="ev_kw"):
        audit_trace(run)


def test_pump_delivery_must_match_the_clipped_setpoint(tariff, monkeypatch):
    action = next(
        e
        for e in tariff.events
        if e.type == "ACTION" and e.payload["load_id"] in tariff.pump_ids and e.payload["kw"] > 0
    )
    monkeypatch.setitem(action.payload, "realised_kw", 0.1)
    with pytest.raises(ValueError, match="realised_kw"):
        audit_trace(tariff)
