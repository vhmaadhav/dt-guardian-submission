"""Soft reverse-flow and feeder-voltage constraints in the DT Guardian optimiser (#96).

Each case changes one limit or one signal and checks the escalation and the planned binding label. Thermal
logic is not touched by these tests.
"""

import copy
from dataclasses import replace

import numpy as np
import pandas as pd

from dtg.config import load_assumptions
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.types import Observation, Signals
from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP, TZ
from dtg.simulator.loads import generate_loads, net_kva
from dtg.simulator.plant import Plant, bess_from_config
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state


def _controller(overrides=None):
    cfg = copy.deepcopy(load_assumptions())
    for path, val in (overrides or {}).items():
        node = cfg
        parts = path.split(".")
        for part in parts[:-1]:
            node = node[part]
        node[parts[-1]]["value"] = val
    index = pd.date_range("2025-05-15", periods=192, freq=STEP, tz=TZ)
    ambient = pd.Series(38.0, index=index)
    loads = generate_loads(index, ambient, cfg, 20261207)
    plant = Plant(loads, bess_from_config(cfg))
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg)
    controller = DTGuardian(cfg, plant, loads, params, criterion, ambient)
    for moment in index[:80]:
        plant.step(moment, [], True)
    t = index[80]
    horizon = index[80:176]
    kva = net_kva(loads).loc[horizon].to_numpy()
    forecast = QuantileForecast(horizon, {q: kva.copy() for q in [0.1, 0.5, 0.9]})
    obs = Observation(
        t, kva[0], 38.0, steady_state(180, 38, params), None, {f.id: True for f in loads.flex_loads}
    )
    flex = {f.id: f for f in loads.flex_loads if f.deadline is None or f.deadline > t}
    signals = Signals(np.full(96, 7.0), np.ones(96, dtype=bool), np.zeros(96))
    return controller, obs, forecast, np.full(96, 300.0), flex, signals


def _codes(plan):
    return {e.code for e in plan.escalations}


def test_default_limits_do_not_escalate_a_calm_plan():
    controller, obs, forecast, headroom, flex, signals = _controller()
    plan = controller.plan(obs, forecast, headroom, flex, signals)
    assert "REVERSE_FLOW" not in _codes(plan) and "VOLTAGE" not in _codes(plan)
    assert plan.binding in {"thermal", "ageing", "reverse_flow", "voltage_high", "voltage_low", "none"}
    assert controller.network_flags["reverse_flow"] is False
    assert controller.network_flags["voltage"] is False


def test_voltage_limit_just_below_the_proxy_escalates_voltage_and_labels_it():
    # A 0.9995 pu floor sits below the proxy's drop on any loaded feeder, so the soft voltage slack is used.
    controller, obs, forecast, headroom, flex, signals = _controller({"network.voltage.v_min_pu": 0.9995})
    plan = controller.plan(obs, forecast, headroom, flex, signals)
    assert "VOLTAGE" in _codes(plan)
    assert controller.last_diagnostics["voltage_slack"] is True
    assert plan.binding == "voltage_low"
    assert controller.binding_by_t[obs.t] == "voltage_low"


def test_export_against_a_zero_reverse_flow_cap_escalates_reverse_flow():
    # PV of 400 kW exceeds the BAU gross load, so net P is negative. The sign must survive the planner's base.
    controller, obs, forecast, headroom, flex, signals = _controller({"dispatch.reverse_flow_k": 0.0})
    forecast = QuantileForecast(forecast.index, {q: np.full(96, 150.0) for q in [0.1, 0.5, 0.9]})
    signals = replace(signals, pv_fc_kw=np.full(96, 400.0))
    plan = controller.plan(obs, forecast, headroom, flex, signals)
    assert "REVERSE_FLOW" in _codes(plan)
    assert controller.last_diagnostics["reverse_flow_slack"] is True
    assert plan.binding == "reverse_flow"


def test_cached_hold_reissues_the_planned_binding_without_a_new_solve():
    overrides = {"network.voltage.v_min_pu": 0.9995, "dispatch.replan_every_steps": 4}
    controller, obs, forecast, headroom, flex, signals = _controller(overrides)
    first = controller.plan(obs, forecast, headroom, flex, signals)
    later = replace(obs, t=obs.t + STEP)
    held = controller.plan(later, forecast, headroom, flex, signals)
    assert held.solve_time_s == 0.0
    assert held.binding == controller.binding_by_t.get(later.t)
    assert first.binding == "voltage_low"
