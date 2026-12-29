"""The continuous tuning quantile must work in thermal headroom and in the MILP (#121)."""

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, crafted

from dtg.config import load_assumptions
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.types import Observation, Signals, check_actions
from dtg.experiments.tuning import load_spaces, trial_plan
from dtg.forecasting.base import QuantileForecast
from dtg.thermal.headroom import headroom
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state


def test_every_default_tuning_quantile_is_evaluable():
    spaces = load_spaces()
    forecast = QuantileForecast(INDEX, {q: np.full(96, q * 10) for q in (0.1, 0.5, 0.9)})
    for trial in trial_plan(spaces, ("dt_guardian",), spaces.trials)["dt_guardian"]:
        q = trial["use_quantile"]
        np.testing.assert_allclose(forecast.at(q), q * 10)


def test_non_knot_quantile_runs_through_headroom_and_optimizer():
    cfg = load_assumptions()
    loads, plant = crafted()
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg)
    ambient = pd.Series(30.0, index=INDEX)
    controller = DTGuardian(cfg, plant, loads, params, criterion, ambient, use_quantile=0.658422)
    forecast = QuantileForecast(INDEX, {q: np.full(96, 20 + 10 * q) for q in (0.1, 0.5, 0.9)})
    state = steady_state(25.0, 30.0, params)
    cap = headroom(
        state, ambient.to_numpy(), params, criterion, 96, forecast.at(controller.headroom_quantile)
    )
    observation = Observation(INDEX[0], 25.0, 30.0, state, None, {})
    flex = {f.id: f for f in loads.flex_loads}
    signals = Signals(np.full(96, 7.0), np.ones(96, dtype=bool), np.zeros(96))
    plan = controller.plan(observation, forecast, cap, flex, signals)
    assert plan.solver_status == "optimal"
    assert controller.last_diagnostics["thermal_ok"]
    check_actions(plan.actions, flex)


@pytest.mark.parametrize("q", [0.05, 0.95, float("nan")])
def test_controller_rejects_quantiles_outside_the_shipped_forecast(q):
    cfg = load_assumptions()
    loads, plant = crafted()
    with pytest.raises(ValueError, match="quantile"):
        DTGuardian(
            cfg,
            plant,
            loads,
            ThermalParams.from_config(cfg),
            ThermalCriterion.from_config(cfg),
            pd.Series(30.0, index=INDEX),
            use_quantile=q,
        )
