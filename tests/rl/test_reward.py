"""Reward accounting on crafted one-step inputs, with no Gymnasium or episode simulation."""

from types import SimpleNamespace

import pandas as pd
import pytest

from dtg.config import load_assumptions, value
from dtg.rl.reward import RewardModel
from dtg.simulator.renewable import tod_price
from dtg.thermal.model import ThermalCriterion, ThermalParams

T = pd.Timestamp("2025-05-15 12:00", tz="Asia/Kolkata")


def _cost(*, essential=0.0, shortfall=0.0, pump_shortfall=0.0, net=10.0, ev=2.0, supply=True):
    cfg = load_assumptions()
    cfg["dispatch"]["weights"]["unmet"]["value"] = 56.0
    cfg["dispatch"]["weights"]["unmet_essential"]["value"] = 123456.0
    model = RewardModel(cfg, ThermalParams.from_config(cfg), ThermalCriterion.from_config(cfg), {})
    result = SimpleNamespace(
        dt_p_kw=20.0,
        curtailed_kw=0.0,
        realised_kw={},
        bess_p_kw=0.0,
        critical_unserved_kw=essential,
    )
    row = {
        "dt_p_kw": net,
        "ev_kw": ev,
        "dt_kva": 20.0,
        "ambient_c": 30.0,
        "hot_spot_c": 65.0,
        "top_oil_c": 55.0,
    }
    reward, terms = model.evaluate(
        t=T,
        result=result,
        row=row,
        supply=supply,
        headroom_now=300.0,
        eligible_ac=[],
        ev_shortfall_kwh=shortfall,
        pump_shortfall_kwh=pump_shortfall,
    )
    return cfg, reward, terms


def test_essential_shortfall_uses_the_distinct_essential_weight():
    cfg, reward, terms = _cost(essential=2.0, shortfall=3.0, net=0, ev=0, supply=False)
    assert terms["unserved_essential_inr"] == pytest.approx(123456.0 * 2.0 * 0.25)
    assert terms["ev_shortfall_inr"] == pytest.approx(56.0 * 3.0)
    assert reward == pytest.approx(-sum(terms.values()))
    assert terms["unserved_essential_inr"] > value(cfg, "dispatch.weights.slack")


def test_pump_shortfall_uses_the_nonessential_energy_price():
    _, _, terms = _cost(pump_shortfall=2.5)
    assert terms["pump_shortfall_inr"] == pytest.approx(56.0 * 2.5)


@pytest.mark.parametrize("net, ev", [(10.0, 2.0), (-5.0, 0.0), (1.0, 2.0)])
def test_reward_energy_uses_logged_net_import_with_the_metrics_tariff_split(net, ev):
    cfg, _, terms = _cost(net=net, ev=ev)
    grid_price = tod_price(pd.DatetimeIndex([T]), cfg, "grid").iloc[0]
    ev_price = tod_price(pd.DatetimeIndex([T]), cfg, "ev").iloc[0]
    expected = 0.25 * (max(net - ev, 0.0) * grid_price + ev * ev_price)
    assert terms["energy_inr"] == pytest.approx(expected)
