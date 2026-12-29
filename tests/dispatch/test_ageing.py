"""Economic ageing cost in DTGuardian: replacement-cost basis, convex fit, and decisions it changes.

The cost per step is (replacement cost / design life) x V(loading) x step hours, with V from the steady-state
hot spot at each step's ambient (see ``DTGuardian.ageing_lines``). The tests use the crafted day with an
uncontrolled bulk load of about 1.2 pu and no headroom constraint, so any curtailment is an economic choice.
"""

import copy

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, crafted

from dtg.config import load_assumptions
from dtg.dispatch.assets import ControlLevel
from dtg.dispatch.optimizer import DTGuardian, economic_step_cost_inr
from dtg.dispatch.types import ActionKind, Observation, Signals
from dtg.forecasting.base import QuantileForecast
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state

AMBIENT_C = 36.0
BULK_KW = 210.0  # gives about 1.19 to 1.23 pu on the crafted day
PROFILES = ("is1180_eel2_200kva", "iec_example_onan")


def _cfg(profile):
    cfg = copy.deepcopy(load_assumptions())
    cfg["transformer"]["thermal_profile"]["value"] = profile
    # The crafted loadset puts its 210 kW bulk load on one feeder (F1). The LV voltage proxy (#96) would then
    # bind, which is a feeder-allocation artefact of this fixture, not an ageing decision. These tests isolate
    # the economic ageing term, so the voltage floor is widened here. Feeder limits: test_network_constraints.
    cfg["network"]["voltage"]["v_min_pu"]["value"] = 0.5
    return cfg


def _controller(cfg, base_kw=BULK_KW, **options):
    loadset, plant = crafted(base_kw=base_kw)
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg)
    ambient = pd.Series(AMBIENT_C, index=INDEX)
    controller = DTGuardian(cfg, plant, loadset, params, criterion, ambient, **options)
    return controller, loadset, plant, params, criterion


def _solve_ac(cfg, **options):
    """Solve the day with the opt-in AC circuits as the only decision variables, no headroom cap."""
    controller, loadset, _, params, criterion = _controller(cfg, **options)
    kva = loadset.totals().dt_kva.to_numpy()
    flex = {f.id: f for f in loadset.flex_loads if f.control is ControlLevel.OPT_IN and f.consent}
    obs = Observation(
        INDEX[0],
        float(kva[0]),
        AMBIENT_C,
        steady_state(float(kva[0]), AMBIENT_C, params),
        None,
        {key: True for key in flex},
    )
    forecast = QuantileForecast(INDEX, {0.1: 0.9 * kva, 0.5: kva, 0.9: kva})
    signals = Signals(np.full(96, 7.0), np.ones(96, dtype=bool), np.zeros(96))
    plans, _, _ = controller.solve(obs, forecast, np.full(96, 1e6), flex, signals)
    return plans, kva, params, criterion


def _curtailed(plans):
    return [a.load_id for step in plans.values() for a in step if a.kind is ActionKind.CURTAIL]


def test_default_mode_is_economic():
    controller, *_ = _controller(_cfg("is1180_eel2_200kva"))
    assert controller.ageing_mode == "economic"


def test_unknown_ageing_mode_is_rejected():
    with pytest.raises(ValueError, match="dispatch.ageing.mode"):
        _controller(_cfg("is1180_eel2_200kva"), ageing_mode="bogus")


def test_is1180_at_1_2_pu_is_thermally_safe_and_not_curtailed():
    cfg = _cfg("is1180_eel2_200kva")
    plans, kva, params, criterion = _solve_ac(cfg)
    assert 1.15 < kva.max() / params.rated_kva < 1.25
    # The DT stays inside the hot-spot limit at this loading, so the economic ageing cost is small.
    assert steady_state(float(kva.max()), AMBIENT_C, params).hot_spot_c < criterion.hot_spot_max_c
    assert _curtailed(plans) == []


def test_legacy_profile_at_the_same_load_is_curtailed():
    cfg = _cfg("iec_example_onan")
    plans, kva, params, criterion = _solve_ac(cfg)
    assert 1.15 < kva.max() / params.rated_kva < 1.25
    # Same loading, but the legacy asset is past its hot-spot limit, so ageing cost outweighs comfort.
    assert steady_state(float(kva.max()), AMBIENT_C, params).hot_spot_c > criterion.hot_spot_max_c
    assert _curtailed(plans), "the economic ageing cost should justify curtailing AC at this loading"


@pytest.mark.parametrize("profile", PROFILES)
def test_piecewise_fit_is_exact_at_breakpoints_and_an_upper_bound_between(profile):
    cfg = _cfg(profile)
    controller, loadset, _, params, _ = _controller(cfg)
    pf = np.full(96, 0.9)
    lines = controller.ageing_lines(INDEX, pf)
    breakpoints = np.asarray(cfg["dispatch"]["ageing"]["breakpoints_pu"]["value"], dtype=float)

    def piecewise(kva, k=0):
        power = kva * 0.9  # net kW at kVA = P / pf
        return max(slope * power + intercept for slope, intercept in lines[k])

    for pu in breakpoints:
        exact = economic_step_cost_inr(cfg, params, pu * params.rated_kva, AMBIENT_C)
        assert piecewise(pu * params.rated_kva) == pytest.approx(exact, rel=1e-6, abs=1e-9)
    # Between breakpoints the convex fit lies on or above the exact convex cost (conservative).
    for pu in np.linspace(breakpoints[0], breakpoints[-1], 25):
        exact = economic_step_cost_inr(cfg, params, pu * params.rated_kva, AMBIENT_C)
        assert piecewise(pu * params.rated_kva) >= exact - 1e-9


def test_economic_cost_levels_per_step_for_both_profiles():
    """The levels the report quotes: INR per 15-minute step at 36 C, for 1.0, 1.2 and 1.4 pu."""
    levels = {}
    for profile in PROFILES:
        cfg = _cfg(profile)
        params = ThermalParams.from_config(cfg)
        levels[profile] = [
            economic_step_cost_inr(cfg, params, pu * 200.0, AMBIENT_C) for pu in (1.0, 1.2, 1.4)
        ]
        assert levels[profile] == sorted(levels[profile])  # rises with loading
    # The legacy asset costs far more to load than the IS 1180 asset at every level tested.
    assert all(
        legacy > standard for legacy, standard in zip(levels[PROFILES[1]], levels[PROFILES[0]], strict=True)
    )
    # IS 1180 at 1.2 pu is a few rupees per step; the legacy profile is one or two orders of magnitude more.
    assert levels[PROFILES[0]][1] < 5.0
    assert levels[PROFILES[1]][1] > 20.0
