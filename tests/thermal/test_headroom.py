import dataclasses
import time

import numpy as np
import pytest

from dtg.config import load_assumptions
from dtg.thermal.headroom import (
    SUBSTEP_MIN,
    ProfileCheck,
    check_profile,
    headroom,
    readout,
    substep_peaks,
    time_to_limit,
)
from dtg.thermal.model import ThermalCriterion, ThermalParams, ThermalState, simulate, steady_state, step

RATED = 200.0
HORIZON = 96
TOL = 0.5


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions()


@pytest.fixture(scope="module")
def params(cfg):
    # These tests were written against the IEC 60076-7 example profile (98 degC rated hot spot at 20 degC).
    # The default profile is IS 1180 EEL-2 200 kVA (see docs/thermal-method.md, "Asset profiles").
    return ThermalParams.from_config(cfg, profile="iec_example_onan")


@pytest.fixture(scope="module")
def criterion(cfg):
    return ThermalCriterion.from_config(cfg)


def test_criterion_from_config_normal_and_emergency(cfg):
    normal = ThermalCriterion.from_config(cfg)
    assert normal == ThermalCriterion(120.0, 105.0, 1.5, 1.0, "normal")
    emergency = ThermalCriterion.from_config(cfg, mode="emergency")
    assert emergency == ThermalCriterion(140.0, 115.0, 1.8, 1.0, "emergency")
    with pytest.raises(ValueError, match="mode"):
        ThermalCriterion.from_config(cfg, mode="cruise")


def test_cold_transformer_headroom_is_capped_by_current(params, criterion):
    state = steady_state(0.3 * RATED, 20.0, params)
    h = headroom(
        state, np.full(HORIZON, 20.0), params, criterion, HORIZON, base_kva=np.full(HORIZON, 0.3 * RATED)
    )
    assert h.shape == (HORIZON,)
    assert h[0] == pytest.approx(criterion.current_max_pu * RATED, abs=TOL)


def test_hotter_ambient_never_raises_headroom(params, criterion):
    state = steady_state(0.9 * RATED, 30.0, params)
    base = np.full(HORIZON, 0.9 * RATED)
    cool = headroom(state, np.full(HORIZON, 20.0), params, criterion, HORIZON, base_kva=base)
    hot = headroom(state, np.full(HORIZON, 40.0), params, criterion, HORIZON, base_kva=base)
    assert np.all(hot <= cool + 1e-9)
    assert np.any(hot < cool - 1.0)


def test_hotter_initial_state_lowers_headroom_at_step_zero(params, criterion):
    amb = np.full(HORIZON, 30.0)
    base = np.full(HORIZON, 0.6 * RATED)
    cold = headroom(steady_state(0.3 * RATED, 30.0, params), amb, params, criterion, HORIZON, base_kva=base)
    hot = headroom(steady_state(1.0 * RATED, 30.0, params), amb, params, criterion, HORIZON, base_kva=base)
    assert hot[0] < cold[0] - 1.0


def test_headroom_requires_base_kva(params, criterion):
    state = steady_state(0.3 * RATED, 20.0, params)
    with pytest.raises(ValueError, match="base_kva"):
        headroom(state, np.full(4, 20.0), params, criterion, 4)


def test_headroom_holds_limits_and_five_kva_more_violates(params, criterion):
    hold = 4
    state = steady_state(0.9 * RATED, 30.0, params)
    amb = np.full(HORIZON, 40.0)
    base = np.full(HORIZON, 0.9 * RATED)
    h = headroom(state, amb, params, criterion, HORIZON, base_kva=base, hold_steps=hold)
    cap = criterion.current_max_pu * RATED

    for k in (0, 10, 40):
        predicted = state  # expected state at the start of step k, rolled out with the public step()
        for i in range(k):
            predicted = step(predicted, base[i], amb[i], 15.0, params, SUBSTEP_MIN)
        window = amb[k : k + hold]

        hot, top = _worst_limits(predicted, h[k], window, params)
        assert hot <= criterion.hot_spot_max_c + 1e-9
        assert top <= criterion.top_oil_max_c + 1e-9
        if h[k] < cap - TOL:
            hot, top = _worst_limits(predicted, h[k] + 5.0, window, params)
            assert hot > criterion.hot_spot_max_c or top > criterion.top_oil_max_c


def _worst_limits(state, kva, ambient_window, params):
    """Largest hot spot and top oil over a constant-load hold, checked at step ends."""
    traj = simulate(
        np.full(len(ambient_window), kva), ambient_window, params, init=state, substep_min=SUBSTEP_MIN
    )
    return traj.hot_spot_c.max(), traj.top_oil_c.max()


def test_check_profile_rated_load_at_20c_is_ok(params, criterion):
    state = steady_state(RATED, 20.0, params)
    pc = check_profile(state, np.full(HORIZON, RATED), np.full(HORIZON, 20.0), params, criterion)
    assert isinstance(pc, ProfileCheck)
    assert pc.ok
    assert pc.violations == []
    assert pc.first_violation_step is None
    assert pc.mean_ageing == pytest.approx(1.0, rel=1e-6)
    assert len(pc.trajectory) == HORIZON


def test_check_profile_overload_from_hot_state_violates_hot_spot(params, criterion):
    state = steady_state(RATED, 40.0, params)  # hot state: 98 degC hot spot at rated, 40 degC ambient
    kva = np.full(6 * 4, 1.22 * RATED)  # 6 h at 15-min steps
    pc = check_profile(state, kva, np.full(6 * 4, 40.0), params, criterion)
    assert not pc.ok
    assert "HOT_SPOT" in pc.violations
    assert pc.first_violation_step is not None
    assert pc.max_hot_spot_c > criterion.hot_spot_max_c


def test_check_profile_ageing_budget_violation(params, criterion):
    state = steady_state(RATED, 25.0, params)  # hot spot 103 degC at rated: no limit hit, ageing > 1
    pc = check_profile(state, np.full(HORIZON, RATED), np.full(HORIZON, 25.0), params, criterion)
    assert not pc.ok
    assert pc.violations == ["AGEING_BUDGET"]
    assert pc.mean_ageing > criterion.ageing_budget


def test_check_profile_past_mean_ageing_changes_window_verdict(params, criterion):
    state = steady_state(RATED, 25.0, params)
    kva = np.full(6 * 4, RATED)  # 6 h: window is 18 h of past plus this profile
    alone = check_profile(state, kva, np.full(6 * 4, 25.0), params, criterion)
    assert "AGEING_BUDGET" in alone.violations
    with_past = check_profile(state, kva, np.full(6 * 4, 25.0), params, criterion, past_mean_ageing=0.2)
    assert with_past.ok
    assert with_past.window_mean_ageing == pytest.approx((0.2 * 18 + alone.mean_ageing * 6) / 24)


def test_time_to_limit_is_none_at_rated_load_and_20c(params, criterion):
    state = steady_state(RATED, 20.0, params)
    assert time_to_limit(state, RATED, np.full(HORIZON, 20.0), params, criterion) is None


def test_time_to_limit_overload_is_finite_and_positive(params, criterion):
    state = steady_state(0.7 * RATED, 40.0, params)
    t = time_to_limit(state, 1.4 * RATED, np.full(HORIZON, 40.0), params, criterion)
    assert t is not None
    assert 0.0 < t <= HORIZON * 15.0


def test_readout_returns_all_keys_and_negative_headroom_when_overloaded(params, criterion):
    state = steady_state(RATED, 40.0, params)
    out = readout(state, 1.3 * RATED, np.full(HORIZON, 40.0), np.full(HORIZON, RATED), params, criterion)
    assert set(out) == {
        "current_kva",
        "current_pu",
        "hot_spot_c",
        "top_oil_c",
        "headroom_now_kva",
        "sustainable_min",
        "predicted_max_hot_spot_c",
        "mode",
    }
    assert out["current_pu"] == pytest.approx(1.3)
    assert out["hot_spot_c"] == pytest.approx(118.0)
    assert out["headroom_now_kva"] < 0
    assert out["mode"] == "normal"
    assert out["sustainable_min"] is not None


def test_headroom_substep_guard_rejects_fast_winding(params, criterion):
    fast = dataclasses.replace(params, tau_w_min=0.5)  # smallest constant 1 min, half is 0.5 min
    state = steady_state(0.3 * RATED, 20.0, fast)
    with pytest.raises(ValueError, match="sub-step"):
        headroom(state, np.full(4, 20.0), fast, criterion, 4, base_kva=np.full(4, 0.3 * RATED))


@pytest.mark.slow
def test_headroom_96_steps_runs_within_two_seconds(params, criterion):
    state = steady_state(0.8 * RATED, 30.0, params)
    amb = 30.0 + 5.0 * np.sin(np.linspace(0.0, np.pi, HORIZON))
    base = np.full(HORIZON, 0.8 * RATED)
    start = time.perf_counter()
    h = headroom(state, amb, params, criterion, HORIZON, base_kva=base)
    elapsed = time.perf_counter() - start
    assert h.shape == (HORIZON,)
    assert np.all(np.isfinite(h))
    assert elapsed < 2.0, f"96-step headroom took {elapsed:.3f} s"


def test_substep_peaks_matches_step_ends_on_steady_ramp(params):
    state = steady_state(0.5 * RATED, 30.0, params)
    kva = np.linspace(0.6 * RATED, 1.1 * RATED, 8)
    amb = np.full(8, 35.0)
    peaks = substep_peaks(state, kva, amb, params)
    assert peaks["max_hot_spot_c"] >= peaks["step_end_max_hot_spot_c"]
    assert peaks["max_top_oil_c"] >= peaks["step_end_max_top_oil_c"]
    assert peaks["intra_step_hot_spot_overshoot_c"] >= 0.0


def test_check_profile_substep_mode_catches_intra_step_excursion(params):
    # Hot oil cooling at 20 °C ambient while winding gradient rises from 15 K causes hot spot to peak
    # at an intermediate 3-min sub-step above the criterion before cooling below it by step end.
    state = ThermalState(
        top_oil_c=115.0,
        hot_spot_c=130.0,
        loss_of_life_h=0.0,
        dtheta_h1=15.0,
        dtheta_h2=0.0,
    )
    kva = np.array([1.0 * RATED])
    amb = np.array([20.0])
    peaks = substep_peaks(state, kva, amb, params)
    assert peaks["intra_step_hot_spot_overshoot_c"] > 0.0
    mid_limit = 0.5 * (peaks["step_end_max_hot_spot_c"] + peaks["max_hot_spot_c"])
    tight = ThermalCriterion(
        hot_spot_max_c=mid_limit,
        top_oil_max_c=120.0,
        current_max_pu=1.5,
        ageing_budget=100.0,
        mode="normal",
    )
    default_check = check_profile(state, kva, amb, params, tight)
    substep_check = check_profile(state, kva, amb, params, tight, check_substeps=True)
    assert default_check.ok is True
    assert substep_check.ok is False
    assert "HOT_SPOT" in substep_check.violations
    assert substep_check.max_hot_spot_c == pytest.approx(peaks["max_hot_spot_c"])


def test_substep_1min_vs_3min_gap_is_bounded(cfg):
    # Audit #7: default profile (is1180_eel2_200kva) 1-min runner vs 3-min planner gap stays small.
    default_params = ThermalParams.from_config(cfg)
    state = steady_state(0.5 * RATED, 42.0, default_params)
    step_1m = simulate([0.9 * RATED], [42.0], default_params, init=state, dt_min=15.0, substep_min=1.0)
    step_3m = simulate([0.9 * RATED], [42.0], default_params, init=state, dt_min=15.0, substep_min=3.0)
    assert abs(float(step_1m["hot_spot_c"].iloc[-1]) - float(step_3m["hot_spot_c"].iloc[-1])) < 0.5

    n = 3 * HORIZON
    kva = RATED * (0.7 + 0.4 * np.sin(np.linspace(0.0, 6.0 * np.pi, n)))
    amb = 35.0 + 6.0 * np.sin(np.linspace(0.0, 6.0 * np.pi, n))
    init_sin = steady_state(0.7 * RATED, 35.0, default_params)
    run_1m = simulate(kva, amb, default_params, init=init_sin, dt_min=15.0, substep_min=1.0)
    run_3m = simulate(kva, amb, default_params, init=init_sin, dt_min=15.0, substep_min=3.0)
    assert float(np.abs(run_1m["hot_spot_c"] - run_3m["hot_spot_c"]).max()) < 0.1
