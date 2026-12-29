"""Tests for the stand-in forecasters (#25, part A). Series are synthetic test data."""

import numpy as np
import pandas as pd
import pytest

from dtg.forecasting.base import Forecaster, QuantileForecast
from dtg.forecasting.naive import OracleForecaster, PersistenceForecaster
from dtg.schema import STEP, TZ


@pytest.fixture
def three_days():
    index = pd.date_range("2025-05-10", periods=3 * 96, freq=STEP, tz=TZ)
    # A daily shape plus a day-specific offset, so previous-day lookups are distinguishable.
    clock = np.arange(96)
    values = np.concatenate([20 + 10 * np.sin(clock / 96 * 2 * np.pi) + 3 * d for d in range(3)])
    return pd.Series(values, index=index, name="dt_kva")


def _assert_monotone(fc: QuantileForecast):
    assert np.all(fc.p10 <= fc.p50 + 1e-12)
    assert np.all(fc.p50 <= fc.p90 + 1e-12)
    assert np.all(fc.p10 >= 0)


def test_oracle_returns_true_future_as_p50(three_days):
    forecaster: Forecaster = OracleForecaster(three_days)
    t0 = three_days.index[10]
    fc = forecaster.predict(t0, 96, pd.DataFrame())
    assert len(fc.index) == 96
    assert fc.index[0] == t0
    assert fc.index.tz is not None and str(fc.index.tz) == TZ
    assert np.allclose(fc.p50, three_days.loc[fc.index].to_numpy())
    assert np.allclose(fc.p10, fc.p50) and np.allclose(fc.p90, fc.p50)  # zero spread by default
    _assert_monotone(fc)


def test_oracle_spread_is_symmetric_and_monotone(three_days):
    fc = OracleForecaster(three_days, spread_frac=0.2).predict(three_days.index[0], 96, pd.DataFrame())
    assert np.allclose(fc.p10, 0.8 * fc.p50)
    assert np.allclose(fc.p90, 1.2 * fc.p50)
    assert np.allclose(fc.width(), 0.4 * fc.p50)
    _assert_monotone(fc)


def test_oracle_refuses_a_horizon_it_does_not_cover(three_days):
    with pytest.raises(ValueError, match="does not cover"):
        OracleForecaster(three_days).predict(three_days.index[-10], 96, pd.DataFrame())


def test_persistence_uses_same_time_previous_day(three_days):
    forecaster = PersistenceForecaster(three_days, spread_frac=0.10)
    t0 = three_days.index[2 * 96 + 32]  # day 2, 08:00
    fc = forecaster.predict(t0, 96, pd.DataFrame())
    previous = fc.index - pd.Timedelta(days=1)
    assert np.allclose(fc.p50, three_days.loc[previous].to_numpy())
    assert np.allclose(fc.p10, 0.9 * fc.p50)
    assert np.allclose(fc.p90, 1.1 * fc.p50)
    _assert_monotone(fc)


def test_persistence_falls_back_to_first_day_on_day_zero(three_days):
    forecaster = PersistenceForecaster(three_days)
    t0 = three_days.index[0]  # no previous day in the history
    fc = forecaster.predict(t0, 96, pd.DataFrame())
    assert np.allclose(fc.p50, three_days.iloc[:96].to_numpy())
    _assert_monotone(fc)


def test_persistence_fit_is_a_no_op(three_days):
    forecaster = PersistenceForecaster(three_days)
    before = forecaster.predict(three_days.index[200], 96, pd.DataFrame()).p50.copy()
    forecaster.fit(pd.DataFrame())
    assert np.allclose(forecaster.predict(three_days.index[200], 96, pd.DataFrame()).p50, before)


def test_naive_forecasters_reject_bad_inputs(three_days):
    with pytest.raises(ValueError, match="spread_frac"):
        OracleForecaster(three_days, spread_frac=1.0)
    with pytest.raises(ValueError, match="spread_frac"):
        PersistenceForecaster(three_days, spread_frac=-0.1)
    with pytest.raises(ValueError, match="tz-aware"):
        OracleForecaster(three_days.tz_localize(None))
    with pytest.raises(ValueError, match="tz-aware"):
        PersistenceForecaster(three_days).predict(pd.Timestamp("2025-05-10 00:00"), 4, pd.DataFrame())
    with pytest.raises(ValueError, match="horizon_steps"):
        OracleForecaster(three_days).predict(three_days.index[0], 0, pd.DataFrame())
