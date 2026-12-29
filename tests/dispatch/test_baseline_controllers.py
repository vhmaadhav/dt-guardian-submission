"""Tests for the rule-based baselines (#54): tier rules, fixed threshold, tariff schedule, battery.

Each test uses a small hand-built loadset (one day, a few loads) so that it runs in well under a second.
"""

import copy

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, PROTECTED, STEP_H, _ts, crafted

from dtg.config import load_assumptions, value
from dtg.dispatch.assets import Bess, Tier
from dtg.dispatch.baselines import BatteryOnly, FixedThreshold, MaxMinFair, Rotation, TariffDR
from dtg.dispatch.types import ActionKind, Observation, Signals, check_actions
from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP
from dtg.simulator.renewable import tod_price
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state


@pytest.fixture
def cfg():
    return copy.deepcopy(load_assumptions())


def _params_criterion(cfg):
    return ThermalParams.from_config(cfg), ThermalCriterion.from_config(cfg)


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


def _obs(t, kva, loadset, params, bess_soc=None):
    return Observation(
        t=t,
        dt_kva=float(kva),
        ambient_c=38.0,
        thermal=steady_state(180.0, 38.0, params),
        bess_soc=bess_soc,
        endpoint_online={f.id: True for f in loadset.flex_loads},
    )


def _controller(cls, cfg, plant, loadset):
    params, criterion = _params_criterion(cfg)
    return cls(cfg, plant, loadset, params, criterion, pd.Series(38.0, index=INDEX))


def _simulate(controller, loadset, plant, params, cfg, start=0, steps=96, kva_of=None):
    """Drive the plant with the controller. ``kva_of(t, measured)`` may override the measured kVA."""
    flex = {f.id: f for f in loadset.flex_loads}
    measured = float(np.hypot(*(loadset.totals()[["dt_p_kw", "dt_q_kvar"]].iloc[start])))
    results = []
    for k in range(start, start + steps):
        t = INDEX[k]
        obs_kva = measured if kva_of is None else kva_of(t, measured)
        obs = _obs(t, obs_kva, loadset, params, bess_soc=None if plant.bess is None else plant.bess.soc)
        plan = controller.plan(obs, _forecast(t), np.full(96, np.nan), flex, _signals(t, cfg))
        check_actions(plan.actions, flex)
        result = plant.step(t, plan.actions, True)
        controller.record(t, result)
        measured = float(np.hypot(result.dt_p_kw, result.dt_q_kvar))
        results.append((plan, result))
    return results


def _plan_at(controller, loadset, plant, params, cfg, t, kva):
    flex = {f.id: f for f in loadset.flex_loads}
    return controller.plan(
        _obs(t, kva, loadset, params), _forecast(t), np.full(96, np.nan), flex, _signals(t, cfg)
    )


# ----------------------------------------------------------------------------- tier rules, all baselines


@pytest.mark.parametrize("cls", [FixedThreshold, TariffDR, BatteryOnly, Rotation, MaxMinFair])
def test_baselines_never_act_on_t0_t1_or_non_consenting_loads(cls, cfg):
    bess = Bess("BESS", 100.0, 50.0, 0.1, 0.95, 0.95, 0.95, 0.9)
    loadset, plant = crafted(bess=bess)
    params, _ = _params_criterion(cfg)
    if cls is FixedThreshold:
        cfg["baselines"]["fixed_threshold"]["limit_pu"]["value"] = 0.01  # force action every step
    controller = _controller(cls, cfg, plant, loadset)
    results = _simulate(controller, loadset, plant, params, cfg, kva_of=lambda t, measured: 1e6)
    flex = {f.id: f for f in loadset.flex_loads}
    targeted = set()
    for plan, _ in results:
        for action in plan.actions:
            if action.kind in (ActionKind.BESS_CHARGE, ActionKind.BESS_DISCHARGE):
                continue
            load = flex[action.load_id]
            assert load.tier in (Tier.T2, Tier.T3), action.load_id
            assert load.controllable, action.load_id
            assert action.load_id not in PROTECTED
            targeted.add(action.load_id)
    assert not targeted & PROTECTED
    expected = {
        FixedThreshold: {"EV-01/2025-05-15", "EV-02/2025-05-15", "HH-002-AC", "HH-003-AC"},
        TariffDR: {"EV-01/2025-05-15", "EV-02/2025-05-15", "PUMP-1"},
        BatteryOnly: set(),
        Rotation: {"HH-002-AC", "HH-003-AC"},
        MaxMinFair: {"HH-002-AC", "HH-003-AC"},
    }[cls]
    assert targeted == expected


# ----------------------------------------------------------------------------- fixed threshold


def test_fixed_threshold_acts_only_above_its_limit(cfg):
    loadset, plant = crafted()
    params, _ = _params_criterion(cfg)
    controller = _controller(FixedThreshold, cfg, plant, loadset)
    t = _ts("2025-05-15 19:30")
    below = _plan_at(controller, loadset, plant, params, cfg, t, controller.limit_kva - 0.5)
    assert below.actions == []
    assert below.escalations == []
    above = _plan_at(controller, loadset, plant, params, cfg, t, controller.limit_kva + 1.0)
    # EV-02 has the most slack to departure, and deferring it alone brings the estimate under the limit.
    assert [(a.load_id, a.kind, a.kw) for a in above.actions] == [("EV-02/2025-05-15", ActionKind.SHIFT, 0.0)]


def test_fixed_threshold_does_not_defer_an_ev_that_cannot_still_charge_in_time(cfg):
    loadset, plant = crafted()
    params, _ = _params_criterion(cfg)
    controller = _controller(FixedThreshold, cfg, plant, loadset)
    t = _ts("2025-05-16 04:00")  # 3 h before EV-01 departs, 4 h before EV-02: neither can wait
    plan = _plan_at(controller, loadset, plant, params, cfg, t, controller.limit_kva + 5.0)
    assert not [a for a in plan.actions if a.kind is ActionKind.SHIFT]
    curtailed = [a.load_id for a in plan.actions if a.kind is ActionKind.CURTAIL]
    assert curtailed == ["HH-002-AC", "HH-003-AC"]  # lowest burden first, tier T1 and non-consenting excluded
    assert [e.code for e in plan.escalations] == ["INSUFFICIENT_FLEX"]


def test_fixed_threshold_respects_curtailment_limits_under_stress(cfg):
    loadset, plant = crafted()
    params, _ = _params_criterion(cfg)
    cfg["baselines"]["fixed_threshold"]["limit_pu"]["value"] = 0.01
    controller = _controller(FixedThreshold, cfg, plant, loadset)
    results = _simulate(controller, loadset, plant, params, cfg, steps=40, kva_of=lambda t, measured: 1e6)
    for _, result in results:
        for counter in result.state["curtailment"].values():
            assert counter["curtailed_continuous_min"] <= 30
            assert counter["curtailed_min_today"] <= 90


# ----------------------------------------------------------------------------- tariff schedule


def test_tariff_dr_meets_energy_and_charges_in_cheap_windows(cfg):
    loadset, plant = crafted(ev2_need=1.0)
    params, _ = _params_criterion(cfg)
    controller = _controller(TariffDR, cfg, plant, loadset)
    results = _simulate(controller, loadset, plant, params, cfg, start=0, steps=96)
    ev = plant.device_states()["ev"]
    assert ev["EV-02/2025-05-15"]["energy_delivered_kwh"] == pytest.approx(1.0)
    # The 1 kWh need fits in the off-peak band (05:00-10:00 on 16 May), so every charging step is in it.
    charged = [r.t for _, r in results if r.p_kw["EV-02"] > 1e-9]
    assert charged and all(_ts("2025-05-16 05:00") <= t < _ts("2025-05-16 10:00") for t in charged)
    # EV-01 needs more than the cheap steps before 07:00 can give, so it must take other steps too.
    assert ev["EV-01/2025-05-15"]["energy_delivered_kwh"] == pytest.approx(5.0)


def test_tariff_dr_pumps_run_only_in_the_off_peak_window(cfg):
    loadset, plant = crafted()
    params, _ = _params_criterion(cfg)
    controller = _controller(TariffDR, cfg, plant, loadset)
    results = _simulate(controller, loadset, plant, params, cfg, start=0, steps=96)
    pump = [(r.t, r.p_kw["PUMP-1"]) for _, r in results if r.p_kw["PUMP-1"] > 1e-9]
    assert pump, "pump should run in the window"
    assert all(_ts("2025-05-16 05:00") <= t < _ts("2025-05-16 10:00") for t, _ in pump)
    assert sum(kw for _, kw in pump) * STEP_H == pytest.approx(4.0 * 3.7)  # daily_run_h at rated kW
    # The 18:00-22:00 BAU run on 15 May is suppressed: no pump energy before the window opens.
    assert all(r.p_kw["PUMP-1"] == 0 for _, r in results if r.t < _ts("2025-05-16 05:00"))


def test_tariff_dr_cannot_run_a_pump_outside_its_physical_window(cfg):
    cfg["baselines"]["tariff_dr"]["pump_window"]["value"] = "00:00-05:00"
    loadset, plant = crafted()
    params, _ = _params_criterion(cfg)
    controller = _controller(TariffDR, cfg, plant, loadset)
    plan = _plan_at(controller, loadset, plant, params, cfg, _ts("2025-05-16 03:00"), 10.0)
    pump_actions = [a for a in plan.actions if a.load_id == "PUMP-1"]
    assert len(pump_actions) == 1
    assert pump_actions[0].kind is ActionKind.SHIFT
    assert pump_actions[0].kw == 0.0  # an explicit hold prevents BAU leaking through


def test_tariff_dr_does_not_react_to_dt_loading(cfg):
    loadset, plant = crafted()
    params, _ = _params_criterion(cfg)
    controller = _controller(TariffDR, cfg, plant, loadset)
    t = _ts("2025-05-15 19:30")
    quiet = _plan_at(controller, loadset, plant, params, cfg, t, 1.0)
    loaded = _plan_at(controller, loadset, plant, params, cfg, t, 1e6)
    assert [(a.load_id, a.kind, a.kw) for a in quiet.actions] == [
        (a.load_id, a.kind, a.kw) for a in loaded.actions
    ]


# ----------------------------------------------------------------------------- battery only


def _battery(soc=0.9):
    return Bess("BESS", 100.0, 50.0, 0.1, 0.95, 0.95, 0.95, soc)


def test_battery_only_discharges_to_the_reserve_and_no_further(cfg):
    loadset, plant = crafted(bess=_battery())
    params, _ = _params_criterion(cfg)
    controller = _controller(BatteryOnly, cfg, plant, loadset)
    socs = []
    results = []
    for k in range(60):
        t = INDEX[k]
        obs = _obs(t, controller.limit_kva + 20.0, loadset, params, bess_soc=plant.bess.soc)
        plan = controller.plan(obs, _forecast(t), np.full(96, np.nan), {}, _signals(t, cfg))
        assert all(a.kind in (ActionKind.BESS_CHARGE, ActionKind.BESS_DISCHARGE) for a in plan.actions)
        result = plant.step(t, plan.actions, True)
        socs.append(plant.bess.soc)
        results.append(result)
    assert min(socs) >= 0.5 - 1e-9
    assert socs[0] < 0.9  # it did discharge
    assert socs[-1] == pytest.approx(0.5, abs=0.02)  # and stopped at the reserve


def test_battery_only_recharges_only_below_0_8_pu_in_a_cheap_window(cfg):
    loadset, plant = crafted(bess=_battery(soc=0.5))
    params, _ = _params_criterion(cfg)
    controller = _controller(BatteryOnly, cfg, plant, loadset)
    solar_noon = _ts("2025-05-15 12:00")
    low = _obs(solar_noon, 0.5 * 200.0, loadset, params, bess_soc=0.5)
    plan = controller.plan(low, _forecast(solar_noon), np.full(96, np.nan), {}, _signals(solar_noon, cfg))
    assert [a.kind for a in plan.actions] == [ActionKind.BESS_CHARGE]
    assert plan.actions[0].kw <= 200.0 - 0.5 * 200.0 + 1e-9  # never past the peak limit
    # Same low load in the evening (grid peak band 19:00-03:00, not a solar window): no charge.
    evening = _ts("2025-05-15 20:00")
    plan = controller.plan(
        _obs(evening, 0.5 * 200.0, loadset, params, bess_soc=0.5),
        _forecast(evening),
        np.full(96, np.nan),
        {},
        _signals(evening, cfg),
    )
    assert plan.actions == []
    # Between 0.8 and 1.0 pu: neither charge nor discharge.
    mid = _obs(solar_noon, 0.9 * 200.0, loadset, params, bess_soc=0.5)
    plan = controller.plan(mid, _forecast(solar_noon), np.full(96, np.nan), {}, _signals(solar_noon, cfg))
    assert plan.actions == []


def test_battery_only_is_inert_without_a_battery(cfg):
    loadset, plant = crafted(bess=None)
    params, _ = _params_criterion(cfg)
    controller = _controller(BatteryOnly, cfg, plant, loadset)
    obs = _obs(INDEX[0], 1e6, loadset, params)
    assert (
        controller.plan(obs, _forecast(INDEX[0]), np.full(96, np.nan), {}, _signals(INDEX[0], cfg)).actions
        == []
    )


def test_declared_flags_and_names(cfg):
    loadset, plant = crafted()
    for cls, name in [
        (FixedThreshold, "fixed_threshold"),
        (TariffDR, "tariff_dr"),
        (BatteryOnly, "battery_only"),
        (MaxMinFair, "max_min"),
    ]:
        controller = _controller(cls, cfg, plant, loadset)
        assert controller.name == name
        assert controller.needs_headroom is False
        assert controller.uses_optimiser is False


def test_baselines_reject_unknown_options(cfg):
    loadset, plant = crafted()
    params, criterion = _params_criterion(cfg)
    with pytest.raises(ValueError, match="takes no params"):
        FixedThreshold(cfg, plant, loadset, params, criterion, None, use_quantile=0.5)


def test_threshold_and_reserve_values_come_from_config(cfg):
    loadset, plant = crafted()
    controller = _controller(BatteryOnly, cfg, plant, loadset)
    assert controller.reserve_soc == value(cfg, "baselines.battery_only.reserve_soc")
    assert controller.limit_kva == pytest.approx(value(cfg, "baselines.battery_only.peak_pu") * 200.0)
    assert controller.recharge_kva == pytest.approx(0.8 * 200.0)
