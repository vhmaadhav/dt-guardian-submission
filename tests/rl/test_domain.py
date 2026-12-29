"""Domain sampling must preserve the calibrated load scale and generate physically constructible days."""

from dtg.config import load_assumptions, value
from dtg.rl.domain import DEFAULT_PATHS, leaf_range, sample_overrides


def test_default_randomisation_uses_the_joint_multiplier_not_a_calibration_output():
    cfg = load_assumptions()
    assert "neighbourhood.household_scale" not in DEFAULT_PATHS
    assert "loads.mc_load_multiplier" in DEFAULT_PATHS
    for path in DEFAULT_PATHS:
        leaf_range(cfg, path)  # every declared default must still be sampleable after integration
    draw = sample_overrides(cfg, DEFAULT_PATHS, 11)
    assert draw == sample_overrides(cfg, DEFAULT_PATHS, 11)
    assert 0.85 <= draw["loads.mc_load_multiplier"] <= 1.15
    assert value(cfg, "neighbourhood.household_scale") > 0


def test_pump_randomisation_fits_the_bau_windows_for_many_seeds():
    cfg = load_assumptions()
    assert leaf_range(cfg, "pumps.daily_run_h") == (2.0, 4.0)
    for seed in range(100):
        draw = sample_overrides(cfg, DEFAULT_PATHS, seed)
        assert 2.0 <= draw["pumps.daily_run_h"] <= 4.0
