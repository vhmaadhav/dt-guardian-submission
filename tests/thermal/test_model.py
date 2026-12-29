import copy

import numpy as np
import pytest

from dtg.config import load_assumptions, value
from dtg.thermal.model import (
    ThermalParams,
    headroom,
    relative_ageing,
    simulate,
    steady_state,
    step,
)

RATED_KVA = 200.0


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions()


@pytest.fixture(scope="module")
def params(cfg):
    """Default asset profile (``transformer.thermal_profile``, IS 1180 EEL-2 200 kVA)."""
    return ThermalParams.from_config(cfg)


@pytest.fixture(scope="module")
def iec_params(cfg):
    """IEC 60076-7 Annex E example profile, kept as a sensitivity case (98 degC rated hot spot at 20 degC)."""
    return ThermalParams.from_config(cfg, profile="iec_example_onan")


def test_steady_state_at_rated_load_and_20c_gives_98c_hot_spot(iec_params):
    state = steady_state(RATED_KVA, 20.0, iec_params)
    assert state.hot_spot_c == pytest.approx(98.0, abs=0.01)
    assert state.top_oil_c == pytest.approx(75.0, abs=0.01)
    assert state.dtheta_h2 == pytest.approx(0.0, abs=1e-12)
    assert relative_ageing(state.hot_spot_c) == pytest.approx(1.0)


def test_step_from_steady_state_holds_for_24h(iec_params):
    state = steady_state(RATED_KVA, 20.0, iec_params)
    for _ in range(24 * 60 // 15):
        state = step(state, RATED_KVA, 20.0, 15.0, iec_params)
    assert state.top_oil_c == pytest.approx(75.0, abs=1e-9)
    assert state.hot_spot_c == pytest.approx(98.0, abs=1e-9)


def test_step_load_0p5_to_1p0_pu_rises_gradually(params):
    start = steady_state(0.5 * RATED_KVA, 20.0, params)
    final = steady_state(RATED_KVA, 20.0, params)
    state = start
    top, hot = [start.top_oil_c], [start.hot_spot_c]
    for _ in range(6 * 60):  # 6 h at 1-min steps
        state = step(state, RATED_KVA, 20.0, 1.0, params)
        top.append(state.top_oil_c)
        hot.append(state.hot_spot_c)
    top = np.array(top)
    hot = np.array(hot)

    # Winding transient: largest one-minute hot-spot jump stays small (about 1.9 K/min at most from the
    # winding term with tau_w = 4 min and k22 = 2, plus top-oil drift).
    assert np.max(np.diff(hot)) < 2.5
    assert np.all(np.diff(hot) >= -1e-9)
    # Gradual: after 15 min the hot spot has moved less than half of its total change.
    assert hot[15] - hot[0] < 0.5 * (final.hot_spot_c - hot[0])

    # Top-oil reaches 1 - 1/e of its change near tau = k11 * tau_o = 180 min (tolerance +/-15 %).
    fraction = (top - top[0]) / (final.top_oil_c - top[0])
    crossing = int(np.argmax(fraction >= 1.0 - np.exp(-1.0)))
    assert 0.85 * 180 <= crossing <= 1.15 * 180


def test_hot_spot_monotone_in_load_and_ambient(params):
    start = steady_state(0.5 * RATED_KVA, 20.0, params)
    minutes = 6 * 4  # 6 h in 15-min steps
    low_load = np.full(minutes, 0.8 * RATED_KVA)
    high_load = np.full(minutes, 1.0 * RATED_KVA)
    hot_low = simulate(low_load, np.full(minutes, 20.0), params, init=start).hot_spot_c.to_numpy()
    hot_high = simulate(high_load, np.full(minutes, 20.0), params, init=start).hot_spot_c.to_numpy()
    assert np.all(hot_high >= hot_low - 1e-9)
    assert np.any(hot_high > hot_low + 1.0)

    hot_cool = simulate(high_load, np.full(minutes, 20.0), params, init=start).hot_spot_c.to_numpy()
    hot_hot = simulate(high_load, np.full(minutes, 30.0), params, init=start).hot_spot_c.to_numpy()
    assert np.all(hot_hot >= hot_cool - 1e-9)
    assert np.any(hot_hot > hot_cool + 1.0)


def test_relative_ageing_doubles_every_6k_for_non_upgraded_paper():
    base = relative_ageing(98.0)
    assert base == pytest.approx(1.0)
    assert relative_ageing(104.0) / base == pytest.approx(2.0, rel=1e-12)
    assert relative_ageing(110.0) / base == pytest.approx(4.0, rel=1e-12)
    values = relative_ageing(np.array([92.0, 98.0, 104.0]))
    assert isinstance(values, np.ndarray)
    assert values == pytest.approx([0.5, 1.0, 2.0])


def test_relative_ageing_upgraded_paper_is_one_at_110c():
    assert relative_ageing(110.0, paper="upgraded") == pytest.approx(1.0, rel=1e-12)
    with pytest.raises(ValueError):
        relative_ageing(98.0, paper="unknown")


def test_loss_of_life_at_rated_24h_is_24h(iec_params):
    df = simulate(np.full(96, RATED_KVA), np.full(96, 20.0), iec_params)
    assert df["loss_of_life_h"].iloc[-1] == pytest.approx(24.0, rel=0.01)
    assert df["rel_ageing"].iloc[-1] == pytest.approx(1.0)


def test_result_independent_of_substep_size_within_half_kelvin(params):
    minutes = 96
    kva = RATED_KVA * (0.9 + 0.35 * np.sin(np.linspace(0, 2 * np.pi, minutes)))
    ambient = 28.0 + 8.0 * np.sin(np.linspace(0, np.pi, minutes))
    coarse = simulate(kva, ambient, params, substep_min=1.0)
    fine = simulate(kva, ambient, params, substep_min=0.5)
    assert np.max(np.abs(coarse.hot_spot_c - fine.hot_spot_c)) <= 0.5
    assert np.max(np.abs(coarse.top_oil_c - fine.top_oil_c)) <= 0.5


def test_overload_1p22_pu_at_36c_after_0p7_pu_exceeds_110c(iec_params):
    init = steady_state(0.7 * RATED_KVA, 36.0, iec_params)
    kva = np.full(16, 1.22 * RATED_KVA)  # 4 h at 15-min steps
    df = simulate(kva, np.full(16, 36.0), iec_params, init=init)
    hot_spot_end = float(df["hot_spot_c"].iloc[-1])
    print(
        f"overload 1.22 pu, 36 degC, 4 h from 0.7 pu steady (IEC example): hot-spot {hot_spot_end:.2f} degC"
    )
    assert hot_spot_end > 110.0


def test_from_config_reads_default_profile(params):
    assert params.rated_kva == RATED_KVA
    assert params.profile == "is1180_eel2_200kva"
    assert params.cooling == "ONAN"
    assert params.paper == "non_upgraded"
    assert params.delta_theta_or_k == pytest.approx(35.0)
    assert params.delta_theta_hr_k == pytest.approx(20.0)
    assert params.r_loss_ratio == pytest.approx(9.862)
    assert params.min_time_constant_min() == pytest.approx(8.0)


def test_from_config_selects_profile_by_name(cfg, iec_params):
    assert iec_params.profile == "iec_example_onan"
    assert iec_params.delta_theta_or_k == pytest.approx(55.0)
    assert iec_params.delta_theta_hr_k == pytest.approx(23.0)
    assert iec_params.r_loss_ratio == pytest.approx(5.0)
    assert ThermalParams.from_config(cfg, profile=None).profile == "is1180_eel2_200kva"


def test_from_config_rejects_unknown_profile(cfg):
    with pytest.raises(ValueError, match="unknown thermal profile"):
        ThermalParams.from_config(cfg, profile="no_such_asset")


def test_both_profiles_have_the_required_leaves(cfg):
    required = {
        "delta_theta_or_k",
        "delta_theta_hr_k",
        "r_loss_ratio",
        "reference_ambient_c",
        "rated_hot_spot_c",
        "cooling",
        "x",
        "y",
        "k11",
        "k21",
        "k22",
        "tau_o",
        "tau_w",
        "paper",
    }
    for name, leaves in cfg["thermal_profiles"].items():
        assert required <= set(leaves), name


def test_profile_rated_hot_spot_is_ambient_plus_rises(cfg):
    # is1180: 40 + 35 + 20 = 95 degC; iec example: 20 + 55 + 23 = 98 degC
    for name in cfg["thermal_profiles"]:
        params = ThermalParams.from_config(cfg, profile=name)
        rated_hot_spot = value(cfg, f"thermal_profiles.{name}.rated_hot_spot_c")
        assert params.delta_theta_or_k + params.delta_theta_hr_k + value(
            cfg, f"thermal_profiles.{name}.reference_ambient_c"
        ) == pytest.approx(rated_hot_spot)


def test_inconsistent_profile_is_rejected(cfg):
    bad = copy.deepcopy(cfg)
    bad["thermal_profiles"]["iec_example_onan"]["rated_hot_spot_c"]["value"] = 95
    with pytest.raises(ValueError, match="rated_hot_spot_c"):
        ThermalParams.from_config(bad, profile="iec_example_onan")


def test_is1180_profile_steady_state_at_rated_is_95c(params):
    state = steady_state(RATED_KVA, 40.0, params)
    print(f"IS 1180 EEL-2 200 kVA, 1.0 pu, 40 degC steady state: hot-spot {state.hot_spot_c:.2f} degC")
    assert state.hot_spot_c == pytest.approx(95.0, abs=0.01)
    assert state.top_oil_c == pytest.approx(75.0, abs=0.01)


def test_profile_contrast_at_1p225_pu_and_36c(params, iec_params):
    # Same case under both profiles (steady state, no ageing budget): the key project finding
    kva = 1.225 * RATED_KVA
    is_hot = steady_state(kva, 36.0, params).hot_spot_c
    iec_hot = steady_state(kva, 36.0, iec_params).hot_spot_c
    print(
        f"steady state at 1.225 pu, 36 degC: IS 1180 EEL-2 200 kVA hot-spot {is_hot:.1f} degC; "
        f"IEC example ONAN hot-spot {iec_hot:.1f} degC"
    )
    assert is_hot < 120.0
    assert iec_hot > 130.0
    assert iec_hot - is_hot > 20.0


def test_relative_ageing_reference_is_unchanged_by_profile(params):
    # The ageing reference stays 98 degC for non-upgraded paper, whichever asset profile is used
    assert relative_ageing(98.0, paper=params.paper) == pytest.approx(1.0)


def test_headroom_is_reexported_from_headroom_module():
    from dtg.thermal import headroom as headroom_module

    assert headroom is headroom_module.headroom
