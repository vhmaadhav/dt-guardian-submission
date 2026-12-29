"""Tests for the no-control baseline (#25, part A)."""

import numpy as np
import pandas as pd

from dtg.dispatch.baselines import NoControl
from dtg.dispatch.types import Observation, Plan, Signals
from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP, TZ
from dtg.thermal.model import ThermalState


def _inputs():
    index = pd.date_range("2025-05-10 18:00", periods=96, freq=STEP, tz=TZ)
    values = np.full(96, 200.0)
    forecast = QuantileForecast(index=index, quantiles={0.1: values, 0.5: values, 0.9: values})
    obs = Observation(
        t=index[0],
        dt_kva=200.0,
        ambient_c=38.0,
        thermal=ThermalState(
            top_oil_c=70.0, hot_spot_c=90.0, loss_of_life_h=0.0, dtheta_h1=0.0, dtheta_h2=0.0
        ),
        bess_soc=None,
        endpoint_online={},
    )
    signals = Signals(tod_price=np.full(96, 7.0), supply_available=np.ones(96, bool), pv_fc_kw=np.zeros(96))
    return obs, forecast, signals


def test_no_control_returns_an_empty_optimal_plan():
    obs, forecast, signals = _inputs()
    plan = NoControl().plan(obs, forecast, np.full(96, 200.0), {}, signals)
    assert isinstance(plan, Plan)
    assert plan.actions == []
    assert plan.escalations == []
    assert plan.solver_status == "optimal"
    assert plan.solve_time_s == 0
    assert plan.t0 == obs.t


def test_no_control_declares_its_name_and_skips_headroom():
    controller = NoControl()
    assert controller.name == "no_control"
    assert controller.needs_headroom is False
