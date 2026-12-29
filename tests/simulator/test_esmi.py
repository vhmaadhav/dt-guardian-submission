"""Tests for the Prayas ESMI outage detection and fit helpers (#95).

The voltage arrays here are tiny hand-built series, NOT field data. The real measured aggregates are
committed at ``data/real_optional/esmi_outage_fit.json`` and are written by ``scripts/fetch_esmi.py``;
these tests never touch the raw files or the network.
"""

import numpy as np
import pytest

from dtg.simulator.esmi import (
    CLASSES,
    detect_outages,
    expected_snapped_minutes,
    fit_duration_lognormal,
    grid_minutes,
    level_min_per_day,
    load_outage_fit,
    predicted_grid_stats,
    rate_per_day,
    start_hour_weights,
)

LIVE = 230.0


def _series(length: int, zeros) -> np.ndarray:
    values = np.full(length, LIVE)
    for index in zeros:
        values[index] = 0.0
    return values


def test_detects_a_run_at_the_minimum_length():
    values = _series(60, range(10, 15))
    runs = detect_outages(values)
    assert [(run.start_minute, run.duration_min, run.censored) for run in runs] == [(10, 5, False)]


def test_drops_runs_shorter_than_the_minimum():
    values = _series(30, [3, 10, 11, 12])
    assert detect_outages(values, 5) == []
    assert [run.duration_min for run in detect_outages(values, 3)] == [3]
    assert [run.duration_min for run in detect_outages(values, 1)] == [1, 3]


def test_missing_samples_break_and_censor_runs():
    values = _series(40, list(range(10, 15)) + list(range(16, 21)))
    values[15] = np.nan
    runs = detect_outages(values, 5)
    assert [(run.start_minute, run.duration_min, run.censored) for run in runs] == [
        (10, 5, True),
        (16, 5, True),
    ]
    assert detect_outages(np.full(40, np.nan), 5) == []


def test_runs_touching_the_window_edges_are_censored():
    head = detect_outages(_series(40, range(0, 6)), 5)
    tail = detect_outages(_series(40, range(34, 40)), 5)
    assert [run.censored for run in head] == [True]
    assert [run.censored for run in tail] == [True]


def test_whole_day_zero_blocks_are_monitoring_downtime():
    values = _series(2880, range(0, 1440))
    assert detect_outages(values, 5, 1440) == []
    assert [run.duration_min for run in detect_outages(values, 5, None)] == [1440]
    assert [run.duration_min for run in detect_outages(values, 5, 2880)] == [1440]


def test_no_events_returns_an_empty_list():
    assert detect_outages(np.full(100, LIVE), 5) == []
    assert detect_outages(np.array([0.0, 0.0, 0.0]), 5) == []


def test_detector_rejects_invalid_arguments():
    values = _series(10, range(5))
    with pytest.raises(ValueError, match="one-dimensional"):
        detect_outages(np.zeros((2, 5)))
    with pytest.raises(ValueError, match="at least 1"):
        detect_outages(values, 0)
    with pytest.raises(ValueError, match="exceed"):
        detect_outages(values, 5, 5)


def test_start_hour_weights_are_normalised_counts():
    weights = start_hour_weights(np.array([0, 0, 12, 23, 23, 23]))
    assert len(weights) == 24
    assert weights.sum() == pytest.approx(1.0)
    assert weights[23] == pytest.approx(0.5)
    with pytest.raises(ValueError, match="at least one"):
        start_hour_weights(np.array([], dtype=int))
    with pytest.raises(ValueError, match="0 to 23"):
        start_hour_weights(np.array([24]))


def test_grid_minutes_rounds_with_a_one_step_floor():
    assert grid_minutes(np.array([1.0, 7.4, 7.6, 22.5, 29.0])).tolist() == [15, 15, 15, 30, 30]
    with pytest.raises(ValueError, match="positive"):
        grid_minutes(np.array([0.0]))


def test_fit_recovers_a_lognormal_sample_and_predicts_the_grid():
    generator = np.random.default_rng(11)
    durations = generator.lognormal(mean=np.log(30.0), sigma=1.0, size=20_000)
    fit = fit_duration_lognormal(durations)
    assert fit["median_min"] == pytest.approx(30.0, rel=0.05)
    assert fit["sigma"] == pytest.approx(1.0, abs=0.05)
    assert fit["n"] == 20_000
    predicted = predicted_grid_stats(fit["median_min"], fit["sigma"])
    assert predicted["grid_median_min"] == 30.0
    assert predicted["expected_grid_mean_min"] == pytest.approx(
        expected_snapped_minutes(fit["median_min"], fit["sigma"])
    )
    observed = grid_minutes(durations)
    assert predicted["share_gt_3h"] == pytest.approx(np.mean(observed > 180), abs=0.02)


def test_expected_snapped_minutes_matches_a_large_sample():
    generator = np.random.default_rng(5)
    for median, sigma in ((25.0, 1.16), (22.0, 1.78), (23.0, 1.39)):
        durations = generator.lognormal(mean=np.log(median), sigma=sigma, size=200_000)
        snapped = np.maximum(1.0, np.rint(durations / 15.0)) * 15.0
        # The sigma=1.78 fit has a coefficient of variation above 4, so a 200k sample has a ~1 % standard
        # error on the mean; 3 % is a sampling bound, not a fit tolerance.
        assert expected_snapped_minutes(median, sigma) == pytest.approx(float(snapped.mean()), rel=0.03)


def test_level_and_rate_are_inverse_for_the_expected_duration():
    assert level_min_per_day(1440.0, 2880.0) == pytest.approx(720.0)
    level = rate_per_day(36.0, 25.0, 1.16) * expected_snapped_minutes(25.0, 1.16)
    assert level == pytest.approx(36.0, rel=1e-9)
    with pytest.raises(ValueError, match="positive"):
        level_min_per_day(0.0, 0.0)
    with pytest.raises(ValueError, match="non-negative"):
        rate_per_day(-1.0, 25.0, 1.0)


def test_committed_fit_file_has_the_documented_schema():
    fit = load_outage_fit()
    assert set(fit["classes"]) == set(CLASSES)
    assert fit["detection"]["min_minutes"] == 5
    assert fit["detection"]["max_minutes"] == 1440
    assert fit["dataset"]["licence"].startswith("CC0 1.0")
    assert fit["dataset"]["years_used"] == ["2014", "2015"]
    assert fit["dataset"]["window_start"] == "2014-10-22"
    for entry in fit["classes"].values():
        assert len(entry["events"]["start_hour_weights"]) == 24
        assert sum(entry["events"]["start_hour_weights"]) == pytest.approx(1.0)
        anchor = entry["anchor"]["outage_min_per_day"]
        expected = rate_per_day(anchor, entry["fit"]["median_min"], entry["fit"]["sigma"])
        assert entry["rates"]["scaled_per_day"] == pytest.approx(expected, rel=2e-3)
        legacy_level = entry["level_min_per_day"]["raw"]
        expected_legacy = rate_per_day(legacy_level, entry["fit"]["median_min"], entry["fit"]["sigma"])
        assert entry["rates"]["legacy_per_day"] == pytest.approx(expected_legacy, rel=2e-3)
    assert set(fit["sensitivity"]["min_minutes"]) == {"1", "3", "5", "10"}


def test_committed_fit_file_is_small():
    from dtg.config import repo_root
    from dtg.simulator.esmi import FIT_RELPATH

    path = repo_root() / FIT_RELPATH
    assert path.stat().st_size < 200_000
