"""Two-tier value of lost load (2026-10-22): essential unserved energy outranks thermal slack, which outranks
a non-essential shortfall. Each case is a small MILP on the crafted day.

The forecast is a flat kVA and the thermal cap equals it, so any kW drawn above the base is thermal slack.
The essential case has a battery at its floor and one outage step. The EV case has one EV session whose
uncontrolled draw is already in the base; its cap sits one BAU draw below the base, so the EV can be served
only by paying slack. The price that decides each case is overridden in a copy of the config.
"""

import copy

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, crafted

from dtg.config import load_assumptions
from dtg.dispatch.assets import Bess
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.types import ActionKind, Observation, Signals
from dtg.forecasting.base import QuantileForecast
from dtg.simulator.renewable import tod_price
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state

AMBIENT_C = 36.0
BASE_KVA = 20.0
EV_ID = "EV-01/2025-05-15"
OLD_SINGLE_PRICE = 140.0  # #137: one price for both tiers


def _with_weight(cfg, key, price):
    cfg = copy.deepcopy(cfg)
    cfg["dispatch"]["weights"][key]["value"] = price
    return cfg


def _solve(cfg, *, battery=None, flex_ids=(), supply=None, ev_bau_cap=False):
    loadset, plant = crafted(bess=battery)
    params = ThermalParams.from_config(cfg)
    controller = DTGuardian(
        cfg, plant, loadset, params, ThermalCriterion.from_config(cfg), pd.Series(AMBIENT_C, index=INDEX)
    )
    flex = {f.id: f for f in loadset.flex_loads if f.id in flex_ids}
    flat = np.full(len(INDEX), BASE_KVA)
    forecast = QuantileForecast(INDEX, {0.1: flat, 0.5: flat, 0.9: flat})
    obs = Observation(
        INDEX[0],
        BASE_KVA,
        AMBIENT_C,
        steady_state(BASE_KVA, AMBIENT_C, params),
        plant.bess.soc if plant.bess else None,
        {key: True for key in flex},
    )
    cap = flat.copy()
    if ev_bau_cap:
        # The optimiser's pf is from the loadset totals (no PV here); cap_kVA * pf = base_kW - EV BAU draw.
        totals = loadset.totals()
        p, q = totals.dt_p_kw.to_numpy(), totals.dt_q_kvar.to_numpy()
        pf = np.clip(np.abs(p / np.hypot(p, q)), 0.1, 1.0)
        cap = BASE_KVA - loadset.p_kw["EV-01"].to_numpy() / pf
    supply = np.ones(len(INDEX), dtype=bool) if supply is None else supply
    signals = Signals(tod_price(INDEX, cfg).to_numpy(), supply, np.zeros(len(INDEX)))
    plans, _, deficit = controller.solve(obs, forecast, cap, flex, signals)
    return plans, deficit, plant


def _kw(actions, kind):
    return sum(a.kw for a in actions if a.kind is kind)


def test_essential_kwh_is_bought_with_thermal_slack_when_nothing_else_serves_it():
    cfg = load_assumptions()
    # Battery at its floor; the only pre-outage step is 12:00, so the outage at 12:15 is served only by a
    # charge at 12:00, and at the cap that charge is thermal slack.
    battery = Bess("BESS", 100.0, 50.0, 0.1, 0.95, 0.95, 0.95, 0.1)
    plans, deficit, plant = _solve(cfg, battery=battery, supply=np.r_[True, False, np.ones(94, bool)])

    assert _kw(plans[INDEX[0]], ActionKind.BESS_CHARGE) > 0
    assert "thermal slack" in deficit
    assert "unmet requirements" not in deficit
    plant.step(INDEX[0], plans[INDEX[0]], True)
    outage = plant.step(INDEX[1], [], False)
    assert outage.critical_unserved_kw == pytest.approx(0.0, abs=1e-3)
    assert outage.critical_served_kw == pytest.approx(5.0, abs=1e-3)


def test_essential_kwh_is_shed_when_it_is_priced_at_the_old_single_price():
    # With 140 for essential energy, slack (40,000 INR/kWh) is dearer than the load it would serve.
    cfg = _with_weight(load_assumptions(), "unmet_essential", OLD_SINGLE_PRICE)
    battery = Bess("BESS", 100.0, 50.0, 0.1, 0.95, 0.95, 0.95, 0.1)
    plans, deficit, plant = _solve(cfg, battery=battery, supply=np.r_[True, False, np.ones(94, bool)])

    assert _kw(plans[INDEX[0]], ActionKind.BESS_CHARGE) == pytest.approx(0.0, abs=1e-6)
    assert "thermal slack" not in deficit
    plant.step(INDEX[0], plans[INDEX[0]], True)
    outage = plant.step(INDEX[1], [], False)
    assert outage.critical_unserved_kw == pytest.approx(5.0, abs=1e-3)


@pytest.mark.parametrize(
    "price, served",
    [(140.0, False), (100000.0, True)],
    ids=["non_essential_at_140_is_shed", "non_essential_at_100000_buys_slack"],
)
def test_non_essential_ev_shortfall_is_shed_rather_than_bought_with_slack(price, served):
    # Serving the EV at its BAU draw costs slack (about 40,000 INR/kWh) against `unmet` per missing kWh.
    # The price decides which one the plan takes.
    cfg = _with_weight(load_assumptions(), "unmet", price)
    plans, deficit, _ = _solve(cfg, flex_ids={EV_ID}, ev_bau_cap=True)
    energy = sum(_kw(acts, ActionKind.SHIFT) for acts in plans.values())

    # The deficit string reports slack only in the first hour (the EV window starts at 19:00), so the served
    # case is checked on delivered energy: with the cap below the BAU draw, 5 kWh can only come with slack.
    delivered_kwh = energy * 0.25
    if served:
        assert "unmet requirements" not in deficit
        assert delivered_kwh == pytest.approx(5.0, abs=1e-3)
    else:
        assert "thermal slack" not in deficit
        assert "unmet requirements" in deficit and EV_ID in deficit
        assert energy == pytest.approx(0.0, abs=1e-6)
