"""Heat-resilience mode in DT Guardian (#97): margin, reserve, vulnerable protection, why-records."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, crafted

from dtg.config import iter_leaves, load_assumptions, value
from dtg.dispatch.assets import Bess, ControlLevel
from dtg.dispatch.battery import heat_reserve_extra, reserve_soc
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.types import ActionKind, Signals, check_actions
from dtg.forecasting.base import QuantileForecast
from dtg.simulator.plant import Plant
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state

CFG = load_assumptions()
PARAMS = ThermalParams.from_config(CFG)
CRITERION = ThermalCriterion.from_config(CFG)


def _loads_and_plant(vulnerable: tuple[str, ...] = ()):
    loadset, plant = crafted()
    loadset.flex_loads = [
        replace(flex, vulnerable=True) if flex.id in vulnerable else flex for flex in loadset.flex_loads
    ]
    return loadset, plant


def _controller(loadset, plant) -> DTGuardian:
    return DTGuardian(CFG, plant, loadset, PARAMS, CRITERION, pd.Series(38.0, index=INDEX))


def _signals(alert: np.ndarray | None = None, price=None) -> Signals:
    prices = np.full(96, 7.0) if price is None else np.asarray(price, dtype=float)
    return Signals(prices, np.ones(96, dtype=bool), np.zeros(96), heat_alert=alert)


def _solve(controller, loadset, signals, cap, p90_factor=1.6):
    kva = loadset.totals().dt_kva.to_numpy()
    obs = _obs(controller, kva)
    forecast = QuantileForecast(INDEX, {0.1: 0.9 * kva, 0.5: kva, 0.9: p90_factor * kva})
    flex = {f.id: f for f in loadset.flex_loads if f.control is ControlLevel.OPT_IN and f.consent}
    plans, _, _ = controller.solve(obs, forecast, cap, flex, signals)
    return plans, flex


def _obs(controller, kva):
    from dtg.dispatch.types import Observation

    return Observation(
        INDEX[0],
        float(kva[0]),
        38.0,
        steady_state(180.0, 38.0, PARAMS),
        None if controller.plant.bess is None else controller.plant.bess.soc,
        {f.id: True for f in controller.all_flex.values()},
    )


def _curtailed(plans) -> list[tuple[str, str]]:
    return [
        (step.isoformat(), action.load_id)
        for step, actions in plans.items()
        for action in actions
        if action.kind is ActionKind.CURTAIL
    ]


def test_headroom_factor_applies_only_to_alert_steps():
    loadset, plant = _loads_and_plant()
    controller = _controller(loadset, plant)
    raw = np.full(96, 200.0)
    alert = np.zeros(96, dtype=bool)
    alert[10:20] = True
    cap = controller._headroom_cap(raw, _signals(alert))
    assert cap[0] == pytest.approx(200.0)
    assert cap[10] == pytest.approx(200.0 * value(CFG, "heat_resilience.headroom_factor"))
    assert cap[20] == pytest.approx(200.0)
    # No alert at all: the returned array is exactly the input, which is the default-off contract.
    untouched = controller._headroom_cap(raw, _signals(None))
    np.testing.assert_array_equal(untouched, raw)


def test_heat_reserve_extra_is_added_only_on_alert_steps():
    alert = np.zeros(96, dtype=bool)
    alert[30:40] = True
    extra = heat_reserve_extra(CFG, _signals(alert))
    assert extra.shape == (96,)
    assert np.allclose(extra[30:40], value(CFG, "heat_resilience.bess_reserve_extra"))
    assert np.all(extra[:30] == 0) and np.all(extra[40:] == 0)
    np.testing.assert_array_equal(heat_reserve_extra(CFG, _signals(None)), np.zeros(96))


def test_safe_actions_drops_vulnerable_curtailment_on_alert_steps():
    loadset, plant = _loads_and_plant(vulnerable=("HH-002-AC",))
    controller = _controller(loadset, plant)
    flex = {f.id: f for f in loadset.flex_loads}
    action = controller.make_action(_obs(controller, [0.0]), "HH-002-AC", ActionKind.CURTAIL, 1.0)
    kept = controller.safe_actions([action], _obs(controller, [0.0]), flex)
    assert [a.load_id for a in kept] == ["HH-002-AC"]
    dropped = controller.safe_actions([action], _obs(controller, [0.0]), flex, heat_alert=True)
    assert dropped == []


def test_alert_assumptions_are_in_the_register():
    assert 0.8 <= value(CFG, "heat_resilience.headroom_factor") <= 1.0
    assert 0.0 <= value(CFG, "heat_resilience.bess_reserve_extra") <= 0.3
    assert value(CFG, "heat_resilience.cooling_centre_kw") == 0
    leaves = dict(iter_leaves(CFG))
    for dotted in (
        "heat_resilience.headroom_factor",
        "heat_resilience.bess_reserve_extra",
        "heat_resilience.cooling_centre_kw",
        "heat_resilience.cooling_centre_pf",
    ):
        assert leaves[dotted]["tier"] == "none"
        assert leaves[dotted]["calibrated"] is False


def test_solve_protects_vulnerable_cooling_and_explains_the_alert():
    loadset, plant = _loads_and_plant(vulnerable=("HH-002-AC",))
    controller = _controller(loadset, plant)
    kva = loadset.totals().dt_kva.to_numpy()
    plans, flex = _solve(controller, loadset, _signals(np.ones(96, dtype=bool)), 1.3 * kva)
    curtailed = _curtailed(plans)
    assert curtailed, "the stress cap should force some curtailment"
    assert all(load_id != "HH-002-AC" for _, load_id in curtailed)
    actions = [a for step in plans.values() for a in step]
    check_actions(actions, flex)
    assert all(a.load_id != "CLINIC" for a in actions)
    assert all("heat alert:" in a.why.reason for a in actions)
    # The cheaper non-vulnerable circuit carries the relief that the protected circuit cannot.
    assert any(load_id == "HH-003-AC" for _, load_id in curtailed)


def test_without_alert_the_same_stress_curtails_the_vulnerable_cheapest_circuit():
    loadset, plant = _loads_and_plant(vulnerable=("HH-002-AC",))
    controller = _controller(loadset, plant)
    kva = loadset.totals().dt_kva.to_numpy()
    plans, _ = _solve(controller, loadset, _signals(None), 1.3 * kva)
    assert any(load_id == "HH-002-AC" for _, load_id in _curtailed(plans))
    assert all("heat alert:" not in a.why.reason for step in plans.values() for a in step)


def test_zero_alert_mask_is_identical_to_no_alert_signal():
    loadset, plant = _loads_and_plant(vulnerable=("HH-002-AC",))
    kva = loadset.totals().dt_kva.to_numpy()
    quiet = _solve(*_pair(loadset, plant), _signals(np.zeros(96, dtype=bool)), 1.3 * kva)[0]
    absent = _solve(*_pair(loadset, plant), _signals(None), 1.3 * kva)[0]
    assert [
        (step, a.load_id, a.kind, round(a.kw, 9), a.why.reason)
        for step, actions in quiet.items()
        for a in actions
    ] == [
        (step, a.load_id, a.kind, round(a.kw, 9), a.why.reason)
        for step, actions in absent.items()
        for a in actions
    ]


def _pair(loadset, plant):
    return _controller(loadset, plant), loadset


def test_alert_reserve_limits_discharge_below_the_raised_floor():
    """With a price spike, the alert run must keep more energy for the outage reserve."""
    bess = Bess(
        id="BESS",
        energy_kwh=20.0,
        p_max_kw=5.0,
        soc_min=0.1,
        soc_max=0.95,
        eta_charge=0.95,
        eta_discharge=0.95,
        soc=0.9,
    )
    loadset, plant = crafted(bess=bess)
    price = np.full(96, 7.0)
    price[:12] = 3.0
    price[40:60] = 12.0
    cap = np.full(96, 1e6)  # no thermal stress: only the reserve and price shape the battery

    def soc_floor(signal):
        controller = _controller(loadset, plant)
        plans, _ = _solve(controller, loadset, _signals(signal, price), cap, p90_factor=1.0)
        probe = Plant(loadset, bess)
        floor = 1.0
        for step, actions in plans.items():
            probe.step(step, actions, True)
            floor = min(floor, probe.bess.soc)
        return floor

    no_alert = soc_floor(None)
    alert_mask = np.ones(96, dtype=bool)
    with_alert = soc_floor(alert_mask)
    assert with_alert >= no_alert
    kva = loadset.totals().dt_kva.to_numpy()
    forecast = QuantileForecast(INDEX, {0.1: 0.9 * kva, 0.5: kva, 0.9: kva})
    base_reserve = reserve_soc(plant.bess, forecast, _signals(alert_mask), CFG)
    target = base_reserve + value(CFG, "heat_resilience.bess_reserve_extra")
    assert with_alert >= min(target, bess.soc) - 1e-6
