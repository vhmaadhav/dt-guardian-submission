"""Tests for the strict max-min fairness baseline comparator (roadmap B4)."""

from __future__ import annotations

import copy
import dataclasses

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, crafted

from dtg.config import load_assumptions, value
from dtg.dispatch.baselines import MaxMinFair, Rotation
from dtg.dispatch.fairness import indices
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


def _signals(t, cfg, n=96, supply=True):
    index = pd.date_range(t, periods=n, freq=STEP)
    return Signals(
        tod_price=tod_price(index, cfg).to_numpy(),
        supply_available=np.full(n, supply, dtype=bool),
        pv_fc_kw=np.zeros(n),
    )


def _one_circuit_kva(cfg):
    loadset, _ = crafted()
    params = ThermalParams.from_config(cfg)
    flex = {f.id: f for f in loadset.flex_loads}
    kw = float(loadset.p_kw.loc[INDEX[0], FIRST])
    limit = float(value(cfg, "baselines.rotation.limit_pu")) * params.rated_kva
    return limit + 0.5 * kw / flex[FIRST].pf


def _run(
    controller_cls,
    cfg,
    steps,
    *,
    kva=None,
    loads=None,
    supply=True,
    initial_burden: dict[str, tuple[float, float]] | None = None,
):
    loadset, plant = crafted()
    flex = {f.id: f for f in loadset.flex_loads} if loads is None else loads
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg)
    controller = controller_cls(cfg, plant, loadset, params, criterion, pd.Series(38.0, index=INDEX))
    for key, (minutes, kwh) in (initial_burden or {}).items():
        controller.burden.add(INDEX[0] - pd.Timedelta(hours=1), key, minutes, kwh)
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
        sig = _signals(t, cfg, supply=supply)
        plan = controller.plan(obs, _forecast(t), np.full(96, np.nan), flex, sig)
        check_actions(plan.actions, flex)
        result = plant.step(t, plan.actions, supply)
        controller.record(t, result)
        trace.append((t, plan, result))
    return controller, trace


def _shed(plan):
    return [a.load_id for a in plan.actions if a.kind is ActionKind.CURTAIL]


def test_max_min_alternates_lowest_rolling_burden_first(cfg):
    # With equal initial burden, step 0 picks FIRST (by id tie-break); then FIRST has 15 min
    # rolling burden while SECOND has 0 min, so step 1 immediately switches to SECOND.
    controller, trace = _run(MaxMinFair, cfg, 6)
    per_step = [_shed(plan) for _, plan, _ in trace]
    assert per_step == [[FIRST], [SECOND], [FIRST], [SECOND], [FIRST], [SECOND]]
    totals = controller.burden.totals(INDEX[6], [FIRST, SECOND])
    assert totals[FIRST][0] == 45.0
    assert totals[SECOND][0] == 45.0


def test_max_min_tie_breaks_equal_minutes_by_kwh_then_id(cfg):
    # Both circuits have 15 min prior burden, but FIRST already suffered more kWh.
    _, trace = _run(
        MaxMinFair,
        cfg,
        1,
        initial_burden={FIRST: (15.0, 3.0), SECOND: (15.0, 0.5)},
    )
    assert _shed(trace[0][1]) == [SECOND]


def test_max_min_respects_plant_curtailment_caps(cfg):
    _, trace = _run(MaxMinFair, cfg, 14, kva=1e6)
    for _, _, result in trace:
        for counter in result.state["curtailment"].values():
            assert counter["curtailed_continuous_min"] <= 30.0
            assert counter["curtailed_min_today"] <= 90.0


def test_max_min_does_not_act_below_limit_or_without_supply(cfg):
    _, below = _run(MaxMinFair, cfg, 2, kva=100.0)
    assert all(not plan.actions and not plan.escalations for _, plan, _ in below)
    _, no_supply = _run(MaxMinFair, cfg, 2, supply=False)
    assert all(not plan.actions for _, plan, _ in no_supply)


def test_max_min_escalates_when_opt_in_cannot_meet_limit(cfg):
    _, trace = _run(MaxMinFair, cfg, 1, kva=1e6)
    _, plan, _ = trace[0]
    assert set(_shed(plan)) == {FIRST, SECOND}
    assert [e.code for e in plan.escalations] == ["INSUFFICIENT_FLEX"]


def test_max_min_achieves_higher_or_equal_jain_fairness_than_rotation_under_skewed_history(cfg):
    # Lift per-circuit limits slightly so rotation stays on its first group longer while max_min
    # actively catches up the under-burdened circuit first.
    loadset, _ = crafted()
    loads = {
        f.id: dataclasses.replace(f, max_curtail_continuous_min=60.0, max_curtail_daily_min=180.0)
        for f in loadset.flex_loads
    }
    skew = {FIRST: (60.0, 2.0), SECOND: (0.0, 0.0)}
    ctrl_mm, _ = _run(MaxMinFair, cfg, 4, loads=loads, initial_burden=skew)
    ctrl_rot, _ = _run(Rotation, cfg, 4, loads=loads, initial_burden=skew)

    t_end = INDEX[4]
    mm_mins = [ctrl_mm.burden.totals(t_end, [FIRST, SECOND])[k][0] for k in (FIRST, SECOND)]
    rot_mins = [ctrl_rot.burden.totals(t_end, [FIRST, SECOND])[k][0] for k in (FIRST, SECOND)]
    assert indices(mm_mins)["jain"] >= indices(rot_mins)["jain"]
    assert mm_mins == [60.0, 60.0]
