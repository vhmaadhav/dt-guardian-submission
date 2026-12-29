"""Tests for the measured eMARC loader and fit helpers (#94).

The fixtures are tiny, hand-built copies of the committed summary; they are NOT the real data. The real
files under ``data/real_optional/`` are measured aggregates written by ``scripts/fetch_emarc.py``.
"""

import numpy as np
import pandas as pd
import pytest

from dtg.config import repo_root
from dtg.simulator.emarc import (
    ac_night_threshold,
    cohort_profile,
    fit_hinge,
    load_ac_night,
    load_household_shape,
    normalise,
    summer_winter_uplift,
)

FIXTURES = repo_root() / "tests" / "fixtures"
SHAPE = FIXTURES / "emarc_household_shape.csv"
AC_NIGHT = FIXTURES / "emarc_pune_ac_night.csv"


def test_shape_loader_returns_all_96_blocks_per_cohort_season():
    frame = load_household_shape(SHAPE)
    assert list(frame.columns) == [
        "cohort",
        "season",
        "block",
        "mean_kw",
        "n_households",
        "n_household_days",
    ]
    counts = frame.groupby(["cohort", "season"]).size()
    assert (counts == 96).all()
    assert frame["block"].between(0, 95).all()


def test_shape_loader_rejects_incomplete_or_unknown_input(tmp_path):
    frame = pd.read_csv(SHAPE)
    truncated = frame[~((frame["cohort"] == "up") & (frame["season"] == "summer") & (frame["block"] == 5))]
    path = tmp_path / "short.csv"
    truncated.to_csv(path, index=False)
    with pytest.raises(ValueError, match="96 blocks"):
        load_household_shape(path)

    unknown = frame.copy()
    unknown.loc[unknown.index[0], "cohort"] = "atlantis"
    path = tmp_path / "unknown.csv"
    unknown.to_csv(path, index=False)
    with pytest.raises(ValueError, match="unknown cohorts"):
        load_household_shape(path)


def test_cohort_profile_and_normalisation():
    frame = load_household_shape(SHAPE)
    profile = cohort_profile(frame, "up", "summer")
    assert len(profile) == 96
    assert profile.max() == pytest.approx(profile.loc[88], rel=1e-9)
    scaled = normalise(profile)
    assert scaled.max() == pytest.approx(1.0)
    with pytest.raises(KeyError):
        cohort_profile(frame, "gonda", "summer")


def test_summer_winter_uplift_matches_the_fixture_ratio():
    frame = load_household_shape(SHAPE)
    uplift = summer_winter_uplift(frame, "up")
    # The fixture scales every winter block by exactly 0.5, so every ratio is 2.
    assert uplift["mean"] == pytest.approx(2.0, rel=1e-3)
    assert uplift["night"] == pytest.approx(2.0, rel=1e-3)
    assert uplift["summer_night_kw"] == pytest.approx(uplift["winter_night_kw"] * 2, rel=1e-3)


def test_hinge_fit_recovers_a_known_kink():
    frame = load_ac_night(AC_NIGHT)
    fit = fit_hinge(frame["night_mean_c"], frame["night_kw"])
    assert fit.t0_c == pytest.approx(22.0, abs=0.3)
    assert fit.slope_kw_per_c == pytest.approx(0.1, abs=0.02)
    assert fit.rmse_kw < 0.01
    assert fit.n_days == 40


def test_hinge_fit_needs_enough_days_and_range():
    with pytest.raises(ValueError, match="30 days"):
        fit_hinge(np.arange(10.0), np.arange(10.0))
    constant = np.full(40, 25.0)
    with pytest.raises(ValueError, match="narrow"):
        fit_hinge(constant, np.full(40, 0.3), t_lo=26.0, t_hi=28.0)


def test_ac_night_threshold_reports_bands():
    result = ac_night_threshold(AC_NIGHT)
    assert result["t0_c"] == pytest.approx(22.0, abs=0.3)
    assert result["days"] == 40
    assert set(result["bands"]) == {"<18", "18-22", "22-24", "24-26", ">26"}
    assert result["bands"]["<18"] < result["bands"][">26"]
