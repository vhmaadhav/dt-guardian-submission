"""Tests for causal outage hiding and soft pre-charging battery reserve floor."""

from __future__ import annotations

import numpy as np

from dtg.dispatch.types import ActionKind
from dtg.simulator.run import ScenarioRun


def _outage_spec(controller: str = "dt_guardian") -> dict:
    return {
        "name": "test_outage_reserve",
        "variant": "DT-REF",
        "seed": 42,
        "days": {"synthetic": {"tmax": 36.0, "tmin": 26.0, "n": 1}},
        "controller": {"name": controller, "params": {}},
        "forecaster": {"name": "persistence", "params": {"spread_frac": 0.1}},
        "bess_kwh": 30.0,
        "bess_topology": "lv_busbar",
        "overrides": {
            "bess.p_max_kw": 15.0,
            "bess.soc_init": 0.25,
        },
        "events": {
            "overrides": {
                "outages_local": [["10:00", "13:00"]],
                "disable": ["comms", "meter", "timeouts"],
            }
        },
        "headroom_every_steps": 4,
    }


def test_hide_future_outages_masks_steps_after_zero():
    run_visible = ScenarioRun(_outage_spec(), hide_future_outages=False)
    run_hidden = ScenarioRun(_outage_spec(), hide_future_outages=True)

    # At 00:00 (step 0), outage is 10 hours away: visible sees False later, hidden sees all True
    ctx_vis = run_visible.begin_step(0)
    ctx_hid = run_hidden.begin_step(0)
    assert ctx_vis.signals.supply_available[0]
    assert not ctx_vis.signals.supply_available.all()
    assert ctx_hid.signals.supply_available.all()

    # At 10:00 (step 40, outage onset), step 0 is False for both, but future steps remain True when hidden
    for i in range(40):
        c = run_hidden.begin_step(i)
        run_hidden.apply(c, run_hidden.plan_with(run_hidden.controller, c))
    ctx_cut = run_hidden.begin_step(40)
    assert not ctx_cut.signals.supply_available[0]
    assert ctx_cut.signals.supply_available[1:].all()


def test_soft_reserve_floor_precharges_drained_battery():
    # Battery starts at SoC 0.25; high soft floor 0.85 must cause charging at step 0
    spec = _outage_spec()
    run_soft = ScenarioRun(
        spec,
        hide_future_outages=True,
        reserve_floor_fn=lambda _t, fi: np.full(len(fi), 0.85, dtype=float),
        reserve_shortfall_penalty=80.0,
    )
    ctx = run_soft.begin_step(0)
    plan = run_soft.plan_with(run_soft.controller, ctx)
    bess_step0 = [
        a
        for a in plan.actions
        if a.t == ctx.t and a.kind in (ActionKind.BESS_CHARGE, ActionKind.BESS_DISCHARGE)
    ]
    assert any(a.kind is ActionKind.BESS_CHARGE and a.kw > 1.0 for a in bess_step0)
    rec = run_soft.apply(ctx, plan)
    assert rec.row["bess_soc"] > 0.25

    # By contrast, legacy hard floor caps at current SoC (0.25) and does not pre-charge at step 0
    run_legacy = ScenarioRun(spec, hide_future_outages=True)
    ctx_l = run_legacy.begin_step(0)
    plan_l = run_legacy.plan_with(run_legacy.controller, ctx_l)
    rec_l = run_legacy.apply(ctx_l, plan_l)
    assert rec_l.row["bess_soc"] < rec.row["bess_soc"]


def test_oracle_still_sees_future_outages_even_with_hide_flag():
    spec = _outage_spec("oracle")
    spec["forecaster"] = {"name": "oracle", "params": {}}
    run = ScenarioRun(spec, hide_future_outages=True)
    ctx = run.begin_step(0)
    assert not ctx.signals.supply_available.all()
