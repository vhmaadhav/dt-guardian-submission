"""Tests for the ETT real-data check (#123). Synthetic fixtures only: no network, no real ETT data."""

import dataclasses
import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions
from dtg.thermal import ett
from dtg.thermal.ett import (
    PhysParams,
    ambient_basis,
    baseline_persistence_free,
    baseline_seasonal_naive_free,
    fit_top_oil,
    load_ett,
    make_windows,
    split_slices,
    topoil_one_step,
    topoil_path,
    verify_manifest,
)
from dtg.thermal.model import ThermalParams, ThermalState, simulate, step


@pytest.fixture(scope="module")
def base():
    """IS 1180 EEL-2 profile: supplies the fixed loss ratio, winding constants and sub-step settings."""
    return ThermalParams.from_config(load_assumptions())


def _with_phys(base, phys: PhysParams) -> ThermalParams:
    return dataclasses.replace(
        base,
        rated_kva=phys.rated_load,
        delta_theta_or_k=phys.dtheta_or_k,
        tau_o_min=phys.tau_o_min,
        x_oil_exp=phys.x_exp,
    )


def _synthetic_year(n_days: int = 360, seed: int = 7):
    """Hourly loads with daily and weekly structure, and a seasonal-plus-daily ambient."""
    dates = pd.date_range("2016-07-01", periods=24 * n_days, freq="h")
    rng = np.random.default_rng(seed)
    hod = (dates.hour + dates.minute / 60.0) / 24.0
    week = (dates.day_of_week + hod) / 7.0
    load = np.abs(6.0 + 2.5 * np.cos(2 * np.pi * (hod - 0.75)) + 1.5 * np.cos(2 * np.pi * week))
    load = load + np.abs(rng.normal(0.0, 0.8, size=load.size))
    return dates, load


# ---------------------------------------------------------------- physics equivalence with the model


def test_topoil_path_matches_model_simulate(base):
    rng = np.random.default_rng(1)
    phys = PhysParams(rated_load=9.0, dtheta_or_k=18.0, tau_o_min=150.0, x_exp=0.85)
    for dt_min in (60.0, 15.0):
        load = np.abs(rng.normal(8.0, 4.0, size=200))
        ambient = 20.0 + 6.0 * np.sin(np.linspace(0, 12, 200))
        theta0 = 30.0
        init = ThermalState(
            top_oil_c=theta0, hot_spot_c=theta0, loss_of_life_h=0.0, dtheta_h1=0.0, dtheta_h2=0.0
        )
        expected = simulate(load, ambient, _with_phys(base, phys), init=init, dt_min=dt_min)["top_oil_c"]
        got = topoil_path(load, ambient, theta0, base, phys, dt_min)
        np.testing.assert_allclose(got, expected.to_numpy(), rtol=0, atol=1e-9)


def test_one_step_matches_model_step_from_observed_state(base):
    rng = np.random.default_rng(2)
    phys = PhysParams(rated_load=9.0, dtheta_or_k=18.0, tau_o_min=150.0, x_exp=0.85)
    params = _with_phys(base, phys)
    prev = rng.uniform(15.0, 45.0, size=50)
    load = np.abs(rng.normal(8.0, 4.0, size=50))
    ambient = rng.uniform(10.0, 35.0, size=50)
    got = topoil_one_step(load, ambient, prev, base, phys, 60.0)
    for i in range(50):
        state = ThermalState(
            top_oil_c=prev[i], hot_spot_c=prev[i], loss_of_life_h=0.0, dtheta_h1=0.0, dtheta_h2=0.0
        )
        expected = step(state, load[i], ambient[i], 60.0, params).top_oil_c
        assert got[i] == pytest.approx(expected, abs=1e-9)


# ---------------------------------------------------------------- split and data checks


def test_informer_split_is_chronological_and_disjoint():
    sl = split_slices(17420, 24)  # ETTh1 length, hourly, Informer 12/4/4 months of 30 days
    assert (sl["train"].start, sl["train"].stop) == (0, 8640)
    assert (sl["val"].start, sl["val"].stop) == (8640, 11520)
    assert (sl["test"].start, sl["test"].stop) == (11520, 14400)
    assert sl["train"].stop <= sl["val"].start and sl["val"].stop <= sl["test"].start


def test_split_refuses_series_too_short_for_the_test_slice():
    with pytest.raises(ValueError, match="need"):
        split_slices(10000, 24)


def test_fit_does_not_read_test_rows():
    """Corrupting every test-period OT value must leave the fit unchanged (no test leakage)."""
    dates, load = _synthetic_year(360)
    base = ThermalParams.from_config(load_assumptions())
    phys = PhysParams(rated_load=9.0, dtheta_or_k=18.0, tau_o_min=150.0, x_exp=0.85)
    amb = ambient_basis(dates, True) @ np.array([14.0, 2.0, -1.0, 6.0, -4.0])
    ot = topoil_path(load, amb, amb[0] + 5.0, base, phys, 60.0)
    sl = split_slices(len(ot), 24, train_days=240, val_days=60, test_days=60)
    corrupted = ot.copy()
    corrupted[sl["test"]] = 1000.0
    fit_a = fit_top_oil(ot[sl["train"]], load[sl["train"]], dates[sl["train"]], base, 60.0, 24)
    fit_b = fit_top_oil(corrupted[sl["train"]], load[sl["train"]], dates[sl["train"]], base, 60.0, 24)
    assert fit_a.phys == fit_b.phys
    np.testing.assert_array_equal(fit_a.ambient_coef, fit_b.ambient_coef)


def test_load_ett_rejects_missing_column_and_irregular_sampling(tmp_path):
    good = pd.DataFrame(
        {
            "date": pd.date_range("2016-07-01", periods=5, freq="h").strftime("%Y-%m-%d %H:%M:%S"),
            **{c: np.ones(5) for c in ett.LOAD_COLS},
            "OT": np.linspace(20, 21, 5),
        }
    )
    path = tmp_path / "ok.csv"
    good.to_csv(path, index=False)
    assert len(load_ett(path)) == 5

    no_ot = good.drop(columns=["OT"])
    no_ot.to_csv(tmp_path / "no_ot.csv", index=False)
    with pytest.raises(ValueError, match="missing columns"):
        load_ett(tmp_path / "no_ot.csv")

    gap = good.drop(index=2)
    gap.to_csv(tmp_path / "gap.csv", index=False)
    with pytest.raises(ValueError, match="not regular"):
        load_ett(tmp_path / "gap.csv")


def test_manifest_refuses_a_file_whose_sha256_differs(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "ETTh1.csv").write_bytes(b"not the real file")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": [{"name": "ETTh1.csv", "sha256": "0" * 64}]}))
    with pytest.raises(ValueError, match="does not match"):
        verify_manifest(data, ["ETTh1.csv"], manifest)
    real = hashlib.sha256(b"not the real file").hexdigest()
    manifest.write_text(json.dumps({"files": [{"name": "ETTh1.csv", "sha256": real}]}))
    verify_manifest(data, ["ETTh1.csv"], manifest)  # no error


# ---------------------------------------------------------------- basis, baselines, windows


def test_annual_harmonic_is_dropped_when_training_span_is_short(base):
    dates, load = _synthetic_year(30)
    assert ambient_basis(dates, include_annual=False).shape[1] == 3
    assert ambient_basis(dates, include_annual=True).shape[1] == 5
    ot = np.full(len(dates), 25.0) + np.sin(np.arange(len(dates)) / 10.0)
    fit = fit_top_oil(ot, load, dates, base, 60.0, 24, burn_days=1, tau_starts=(180.0,))
    assert fit.include_annual is False


def test_persistence_holds_last_training_value():
    train = np.array([20.0, 21.0, 25.5])
    np.testing.assert_array_equal(baseline_persistence_free(train, 4), np.full(4, 25.5))


def test_seasonal_naive_repeats_last_training_day():
    train = np.arange(48, dtype=float)
    out = baseline_seasonal_naive_free(train, 50, 24)
    np.testing.assert_array_equal(out[:24], train[-24:])
    np.testing.assert_array_equal(out[24:48], train[-24:])
    np.testing.assert_array_equal(out[48:], train[-24:][:2])


def test_make_windows_targets_follow_inputs():
    values = np.column_stack([np.arange(100.0), np.arange(100.0) * 10])
    x, y = make_windows(values, target_index=1, seq_len=10, pred_len=5, start=0, stop=100)
    assert x.shape == (86, 10, 2) and y.shape == (86, 5)
    np.testing.assert_array_equal(x[0, :, 0], np.arange(10.0))
    np.testing.assert_array_equal(y[0], np.arange(10, 15) * 10.0)
    np.testing.assert_array_equal(y[-1], np.arange(95, 100) * 10.0)


# ---------------------------------------------------------------- parameter recovery


def _truth_series(base, noise_sd: float, seed: int):
    dates, load = _synthetic_year(360, seed=seed)
    coef = np.array([14.0, 2.0, -1.0, 6.0, -4.0])
    amb = ambient_basis(dates, True) @ coef
    phys = PhysParams(rated_load=9.0, dtheta_or_k=18.0, tau_o_min=150.0, x_exp=0.85)
    ot = topoil_path(load, amb, amb[0] + 5.0, base, phys, 60.0)
    if noise_sd > 0:
        ot = ot + np.random.default_rng(seed + 100).normal(0.0, noise_sd, size=ot.size)
    return dates, load, ot, phys, coef


def test_fit_recovers_known_parameters_from_noise_free_data(base):
    dates, load, ot, phys, coef = _truth_series(base, 0.0, seed=7)
    fit = fit_top_oil(ot, load, dates, base, 60.0, 24)
    assert fit.converged
    assert fit.phys.rated_load == pytest.approx(phys.rated_load, rel=0.01)
    assert fit.phys.dtheta_or_k == pytest.approx(phys.dtheta_or_k, rel=0.01)
    assert fit.phys.tau_o_min == pytest.approx(phys.tau_o_min, rel=0.02)
    assert fit.phys.x_exp == pytest.approx(phys.x_exp, abs=0.02)
    np.testing.assert_allclose(fit.ambient_coef, coef, atol=0.1)
    assert fit.rmse_fit_c < 0.01


def test_fit_recovers_identified_quantities_with_measurement_noise(base):
    """With noise, rated_load and dtheta_or_k trade off along a ridge (condition number ~1e4), so the
    parameter values are not checked individually. Checked instead: tau, the exponent, the residual level,
    and that the fitted noise-free path matches the true path. Measured when the test was written:
    path RMSE 0.006 degC (seeds 3, 7, 11)."""
    dates, load, ot, phys, coef = _truth_series(base, 0.15, seed=11)
    fit = fit_top_oil(ot, load, dates, base, 60.0, 24)
    assert fit.phys.tau_o_min == pytest.approx(phys.tau_o_min, rel=0.15)
    assert fit.phys.x_exp == pytest.approx(phys.x_exp, abs=0.05)
    assert fit.rmse_fit_c == pytest.approx(0.15, rel=0.15)
    true_path = topoil_path(load, ambient_basis(dates, True) @ coef, ot[0], base, phys, 60.0)
    fit_path = topoil_path(load, ambient_basis(dates, True) @ fit.ambient_coef, ot[0], base, fit.phys, 60.0)
    assert float(np.sqrt(np.mean((fit_path - true_path) ** 2))) < 0.02


def test_parameter_transform_stays_inside_the_a_priori_bounds():
    theta = np.array([50.0, -50.0, 50.0, -50.0, 1.0, 2.0, 3.0, 4.0, 5.0])
    phys, coef = ett._unpack(theta)
    assert ett.RATED_LO <= phys.rated_load <= ett.RATED_HI
    assert ett.DTHETA_LO_K <= phys.dtheta_or_k <= ett.DTHETA_HI_K
    assert ett.TAU_LO_MIN <= phys.tau_o_min <= ett.TAU_HI_MIN
    assert ett.X_LO <= phys.x_exp <= ett.X_HI
    assert ett._at_bounds(theta) == ett.PHYS_NAMES
    np.testing.assert_array_equal(coef, [1.0, 2.0, 3.0, 4.0, 5.0])
    init = ett._pack_initial(9.0, 18.0, 150.0, 0.85)
    back, _ = ett._unpack(np.concatenate([init, [0.0]]))
    assert back.tau_o_min == pytest.approx(150.0, rel=1e-9)
    assert back.x_exp == pytest.approx(0.85, rel=1e-9)
