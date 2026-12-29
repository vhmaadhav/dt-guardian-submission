"""Tests for the roster rotation baseline (P0 E7): fixed round-robin groups, two-hour stretch limit.

The crafted world has two eligible opt-in AC circuits (HH-002-AC, HH-003-AC), so with the default
``baselines.rotation.groups`` each circuit is its own roster group. Every value is a test input.
"""

import copy
import dataclasses

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, crafted

from dtg.config import load_assumptions, value
from dtg.dispatch.assets import ControlLevel
from dtg.dispatch.baselines import Rotation
from dtg.dispatch.types import ActionKind, Observation, Signals, check_actions
from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP
from dtg.simulator.renewable import tod_price
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state

FIRST, SECOND = "HH-002-AC", "HH-003-AC"


@pytest.fixture
def cfg():
    return copy.deepcopy(load_assumptions())


def _forecast(t, n=96):
    index = pd.date_range(t, periods=n, freq=STEP)
    zeros = np.zeros(n)
    return QuantileForecast(index, {0.1: zeros, 0.5: zeros, 0.9: zeros})


def _signals(t, cfg, n=96):
    index = pd.date_range(t, periods=n, freq=STEP)
    return Signals(
        tod_price=tod_price(index, cfg).to_numpy(),
        supply_available=np.ones(n, dtype=bool),
        pv_fc_kw=np.zeros(n),
    )


def _one_circuit_kva(cfg):
    """A measured kVA that one opt-in circuit brings back under the limit, but two circuits do not need."""
    loadset, _ = crafted()
    params = ThermalParams.from_config(cfg)
    flex = {f.id: f for f in loadset.flex_loads}
    kw = float(loadset.p_kw.loc[INDEX[0], FIRST])
    assert kw > 0
    limit = float(value(cfg, "baselines.rotation.limit_pu")) * params.rated_kva
    return limit + 0.5 * kw / flex[FIRST].pf


def _run(cfg, steps, kva=None, loads=None, supply=True):
    """Drive the crafted plant with a Rotation controller for ``steps`` 15-minute steps."""
    loadset, plant = crafted()
    flex = {f.id: f for f in loadset.flex_loads} if loads is None else loads
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg)
    controller = Rotation(cfg, plant, loadset, params, criterion, pd.Series(38.0, index=INDEX))
    level = _one_circuit_kva(cfg) if kva is None else float(kva)
    trace = []
    for k in range(steps):
        t = INDEX[k]
        obs = Observation(
            t=t,
            dt_kva=level,
            ambient_c=38.0,
            thermal=steady_state(180.0, 38.0, params),
            bess_soc=None,
            endpoint_online={f.id: True for f in loadset.flex_loads},
        )
        sig = _signals(t, cfg)
        if not supply:
            sig.supply_available[:] = False
        plan = controller.plan(obs, _forecast(t), np.full(96, np.nan), flex, sig)
        check_actions(plan.actions, flex)
        result = plant.step(t, plan.actions, True)
        controller.record(t, result)
        trace.append((t, plan, result, list(controller.groups), list(controller.stretch_min)))
    return controller, trace


def _shed(plan):
    return [a.load_id for a in plan.actions if a.kind is ActionKind.CURTAIL]


def test_roster_is_fixed_round_robin_over_opt_in_ac_only(cfg):
    controller, _ = _run(cfg, 1)
    assert controller.groups == [[FIRST], [SECOND]]  # four configured groups, empty ones dropped
    opt_in = {f.id for f in crafted()[0].flex_loads if f.control is ControlLevel.OPT_IN}
    roster = {k for g in controller.groups for k in g}
    assert roster <= opt_in
    assert not roster & {"EV-01/2025-05-15", "EV-02/2025-05-15", "PUMP-1", "CLINIC", "HH-001"}


def test_turns_pass_between_groups_at_the_plant_limit(cfg):
    # One circuit is enough to bring the estimate under the limit. Each circuit may be curtailed for
    # 30 min in a row (plant contract, two 15-minute steps); then its turn ends and the other group runs.
    _, trace = _run(cfg, 8)
    per_step = [_shed(plan) for _, plan, _, _, _ in trace]
    assert per_step == [[FIRST], [FIRST], [SECOND], [SECOND], [FIRST], [FIRST], [SECOND], [SECOND]]
    for _, _, result, _, _ in trace:
        for counter in result.state["curtailment"].values():
            assert counter["curtailed_continuous_min"] <= 30
            assert counter["curtailed_min_today"] <= 90


def test_group_stretch_never_exceeds_the_roster_limit(cfg):
    # The per-circuit plant limit is lifted for this test so that the roster's two-hour stretch is the
    # constraint that binds. A group's continuous shed time must stay at or under 120 min.
    loadset, _ = crafted()
    loads = {
        f.id: dataclasses.replace(f, max_curtail_continuous_min=600.0, max_curtail_daily_min=1440.0)
        for f in loadset.flex_loads
    }
    limit = float(value(cfg, "events.roster_max_stretch_h")) * 60.0
    assert limit == 120.0
    _, trace = _run(cfg, 40, loads=loads)
    peak = max(max(stretch) for _, _, _, _, stretch in trace)
    assert peak <= limit + 1e-9
    assert peak >= limit - 1e-9  # the limit is reached, so the constraint is not vacuous
    # The turn moves on at the stretch limit: the first circuit runs 8 steps (120 min), then the second.
    per_step = [_shed(plan) for _, plan, _, _, _ in trace]
    assert per_step[:8] == [[FIRST]] * 8
    assert per_step[8] == [SECOND]


def test_rotation_does_not_act_below_its_limit_or_without_supply(cfg):
    _, below = _run(cfg, 2, kva=100.0)
    assert all(not plan.actions and not plan.escalations for _, plan, _, _, _ in below)
    _, no_supply = _run(cfg, 2, supply=False)
    assert all(not plan.actions for _, plan, _, _, _ in no_supply)


def test_rotation_escalates_when_the_roster_cannot_meet_the_limit(cfg):
    _, trace = _run(cfg, 1, kva=1e6)
    _, plan, _, _, _ = trace[0]
    assert set(_shed(plan)) == {FIRST, SECOND}
    assert [e.code for e in plan.escalations] == ["INSUFFICIENT_FLEX"]


def test_rotation_settings_come_from_config(cfg):
    cfg["baselines"]["rotation"]["groups"]["value"] = 1
    loadset, plant = crafted()
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg)
    controller = Rotation(cfg, plant, loadset, params, criterion, pd.Series(38.0, index=INDEX))
    assert controller.groups == [[FIRST, SECOND]]
    assert controller.limit_kva == pytest.approx(
        float(value(cfg, "baselines.rotation.limit_pu")) * params.rated_kva
    )
    assert controller.max_stretch_min == 120.0
    assert controller.name == "rotation"
    assert controller.needs_headroom is False
    assert controller.uses_optimiser is False
    cfg["baselines"]["rotation"]["groups"]["value"] = 0
    with pytest.raises(ValueError):
        Rotation(cfg, plant, loadset, params, criterion, pd.Series(38.0, index=INDEX))
