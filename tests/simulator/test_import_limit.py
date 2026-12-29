"""The shared pump interlock uses realised power and never commands another load."""

import math

import pytest
from crafted_world import INDEX, crafted

from dtg.dispatch.assets import BESS_LV_BUSBAR, Bess, Tier
from dtg.dispatch.types import Action, ActionKind, WhyRecord
from dtg.simulator.import_limit import PumpBudget, import_fits, select_pumps
from dtg.simulator.run import ScenarioRun


def test_limit_uses_apparent_power():
    assert import_fits(80, 60, 100)
    assert not import_fits(80, 61, 100)
    assert not import_fits(-80, 60, 100)


def test_order_and_thermal_limit_and_no_extra_commands():
    requests = [(3, 10, 0), (1, 8, 0), (0, 4, 0), (2, 1, 0)]
    assert select_pumps(80, 0, requests, 93, 100) == ({3, 2}, False)
    assert select_pumps(80, 0, requests, math.inf, 89) == ({1, 2}, False)
    assert select_pumps(80, 60, [(1, 2, 1)], 100, 130) == (set(), False)
    assert select_pumps(80, 61, [], 100, 130) == (set(), True)
    assert select_pumps(0, 0, [(2, 2, 1)], 100, 130) == ({2}, False)


def test_export_bypasses_only_upstream_limit_and_requests_can_relieve_thermal_breach():
    assert select_pumps(-10, 0, [(0, 5, 0)], 1, 9) == ({0}, True)
    assert select_pumps(-10, 0, [(0, 1, 0)], 1, 8) == (set(), True)
    assert select_pumps(-10, 0, [(0, 13, 0)], 1, 10) == (set(), False)


@pytest.mark.parametrize("requests", [[(0, 1, 0)] * 2, [(i, 1, 0) for i in range(5)], [(0, -2, 1)]])
def test_invalid_pump_sets_are_rejected(requests):
    with pytest.raises(ValueError):
        select_pumps(0, 0, requests, 100, 130)


def _action(t, key, kind, power):
    return Action(t, key, kind, power, WhyRecord(key, Tier.T3, "test", 0, None, 0, 0, None))


def test_offline_pump_runs_bau_and_fixed_demand_is_never_shed():
    _, plant = crafted()
    t = INDEX[24]  # 18:00, pump scheduled
    action = _action(t, "PUMP-1", ActionKind.SHIFT, 0)
    budget = PumpBudget(0, 100, frozenset({"PUMP-1"}))
    result = plant.step(t, [action], True, pump_budget=budget)
    assert result.fixed_infeasible
    assert result.p_kw["PUMP-1"] == 3.7
    assert result.p_kw["HH-001"] == 3
    assert result.state["pumps"]["PUMP-1"]["run_minutes_today"] == 15
    assert result.pump_rejected_kw == {}


def test_battery_clipping_and_outage_use_the_single_realised_state():
    battery = Bess("BESS", 100, 50, 0.1, 0.95, 0.95, 0.95, 0.9, topology=BESS_LV_BUSBAR)
    _, plant = crafted(bess=battery)
    actions = [
        _action(INDEX[0], "PUMP-1", ActionKind.SHIFT, 3.7),
        _action(INDEX[0], "BESS", ActionKind.BESS_DISCHARGE, 50),
    ]
    # At net zero the pump still draws reactive power. Only the pump-off case fits.
    result = plant.step(INDEX[0], actions, True, pv_kw=10, pump_budget=PumpBudget(8, 100))
    assert not result.fixed_infeasible
    assert result.pump_rejected_kw == {"PUMP-1": 3.7}
    assert result.realised_kw["PUMP-1"] == 0
    assert result.shifted_kw == 0
    assert result.bess_p_kw == pytest.approx(5.9)
    assert plant.bess.soc == pytest.approx(0.9 - 5.9 * 0.25 / (100 * 0.95))
    outage = plant.step(INDEX[1], [], False, pv_kw=10, pump_budget=PumpBudget(0, 0))
    assert not outage.fixed_infeasible
    assert outage.critical_served_kw == outage.bess_p_kw == 5
    assert outage.dt_p_kw == pytest.approx(0)


def test_runner_exposes_limit_and_logs_rejected_bau_and_fixed_breaches():
    spec = {
        "days": {"synthetic": {"tmax": 44, "tmin": 30, "n": 1}},
        "import_limit_kva": 0,
        "events": {"overrides": {"disable": ["outages", "comms", "meter", "timeouts"]}},
    }
    run = ScenarioRun(spec)
    for i in range(21):
        ctx = run.begin_step(i)
        assert ctx.signals.import_limit_kva == 0
        rec = run.apply(ctx, run.plan_with(run.controller, ctx))
    assert rec.row["thermal_limit_kva"] > 0
    assert rec.row["fixed_infeasible"]
    assert rec.row["pump_rejected_kw"] == pytest.approx(7.4)
    assert rec.result.p_kw[run.pump_ids].sum() == 0
    assert any(e.type == "PUMP_REJECTED" and e.t == ctx.t for e in run.events)
    assert any(e.type == "ESCALATION" and e.payload.get("basis") == "fixed_load" for e in run.events)
    assert len(run.finish(write=False).timeseries) == 21
