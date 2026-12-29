"""Planned battery offset equals the offset the plant delivers, for DTGuardian and battery_only.

Both BESS topologies, with and without export, on the crafted day with a PV profile. The optimiser's plan is
applied in full (loads and battery) so the realised state follows the plan; the test then compares the planned
and realised battery power step by step.
"""

import copy

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, crafted

from dtg.config import load_assumptions
from dtg.dispatch.assets import Bess
from dtg.dispatch.baselines import BatteryOnly
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.types import ActionKind, Observation, Signals
from dtg.forecasting.base import QuantileForecast
from dtg.schema import TZ
from dtg.simulator.renewable import tod_price
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state

CASES = [("critical_bus", False), ("lv_busbar", False), ("lv_busbar", True)]
AMBIENT_C = 36.0


def _battery(topology, allow_export, soc=0.9):
    return Bess("BESS", 100.0, 50.0, 0.1, 0.95, 0.95, 0.95, soc, topology=topology, allow_export=allow_export)


def _pv(index):
    hours = index.hour + index.minute / 60.0
    return np.where((hours >= 9) & (hours < 16), 10.0, 0.0)


def _net_kva(loadset, pv):
    totals = loadset.totals()
    return np.hypot(totals.dt_p_kw.to_numpy() - pv, totals.dt_q_kvar.to_numpy())


def _battery_power(actions):
    discharge = sum(a.kw for a in actions if a.kind is ActionKind.BESS_DISCHARGE)
    charge = sum(a.kw for a in actions if a.kind is ActionKind.BESS_CHARGE)
    return discharge - charge


@pytest.mark.parametrize("topology,allow_export", CASES)
def test_optimiser_planned_battery_offset_is_what_the_plant_delivers(topology, allow_export):
    cfg = copy.deepcopy(load_assumptions())
    loadset, plant = crafted(bess=_battery(topology, allow_export))
    params = ThermalParams.from_config(cfg)
    controller = DTGuardian(
        cfg, plant, loadset, params, ThermalCriterion.from_config(cfg), pd.Series(AMBIENT_C, index=INDEX)
    )
    pv = _pv(INDEX)
    net = _net_kva(loadset, pv)
    flex = {f.id: f for f in loadset.flex_loads}
    obs = Observation(
        INDEX[0],
        float(net[0]),
        AMBIENT_C,
        steady_state(float(net[0]), AMBIENT_C, params),
        plant.bess.soc,
        {key: True for key in flex},
    )
    forecast = QuantileForecast(INDEX, {0.1: net, 0.5: net, 0.9: net})
    signals = Signals(tod_price(INDEX, cfg).to_numpy(), np.ones(96, dtype=bool), pv)
    plans, _, deficit = controller.solve(obs, forecast, np.full(96, 1e6), flex, signals)
    assert not deficit

    planned, realised, gross = [], [], []
    for k, t in enumerate(INDEX):
        result = plant.step(t, plans[t], True, pv_kw=pv[k])
        planned.append(_battery_power(plans[t]))
        realised.append(result.bess_p_kw)
        gross.append(float(result.p_kw.sum()))
        assert not [note for note in result.notes if note.startswith("BESS") and "clipped" in note]
    planned, realised, gross = np.array(planned), np.array(realised), np.array(gross)
    assert np.allclose(planned, realised, atol=1e-3)
    assert planned.max() > 0, "the battery should discharge in this case"
    if topology == "critical_bus":
        assert planned.max() <= 5.0 + 1e-6  # the critical clinic load is the only limit
    elif not allow_export:
        assert np.all(realised <= gross - pv + 1e-6)  # never takes net DT import below zero


@pytest.mark.parametrize("topology,allow_export", CASES)
def test_battery_only_planned_discharge_is_what_the_plant_delivers(topology, allow_export):
    cfg = copy.deepcopy(load_assumptions())
    loadset, plant = crafted(bess=_battery(topology, allow_export))
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg)
    controller = BatteryOnly(cfg, plant, loadset, params, criterion, pd.Series(AMBIENT_C, index=INDEX))
    planned, realised = [], []
    for t in INDEX[:48]:
        index = pd.date_range(t, periods=96, freq="15min", tz=TZ)
        pv = _pv(index)
        signals = Signals(tod_price(index, cfg).to_numpy(), np.ones(96, dtype=bool), pv)
        obs = Observation(
            t,
            controller.limit_kva + 500.0,  # far above the peak limit: discharge is capped by the topology
            AMBIENT_C,
            steady_state(controller.limit_kva, AMBIENT_C, params),
            plant.bess.soc,
            {},
        )
        forecast = QuantileForecast(index, {0.1: pv * 0, 0.5: pv * 0, 0.9: pv * 0})
        plan = controller.plan(obs, forecast, np.full(96, np.nan), {}, signals)
        result = plant.step(t, plan.actions, True, pv_kw=float(pv[0]))
        planned.append(_battery_power(plan.actions))
        realised.append(result.bess_p_kw)
        assert not [note for note in result.notes if note.startswith("BESS") and "clipped" in note]
    planned, realised = np.array(planned), np.array(realised)
    assert np.allclose(planned, realised, atol=1e-6)
    assert planned.max() > 0
    if topology == "critical_bus":
        assert planned.max() == pytest.approx(5.0)
