import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions, value
from dtg.schema import TZ
from dtg.simulator.weather import (
    ambient_forecast,
    load_weather,
    pick_days,
    synthetic_day,
    to_15min,
)


@pytest.fixture(scope="module")
def hourly():
    return load_weather()


@pytest.fixture(scope="module")
def fifteen(hourly):
    return to_15min(hourly)


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions()


def _daily_max(fifteen_frame):
    return fifteen_frame["temperature_c"].groupby(fifteen_frame.index.normalize()).max()


def test_weather_file_loads_tz_aware_and_hourly(hourly):
    assert str(hourly.index.tz) == TZ
    assert hourly.index.name == "timestamp"
    assert len(hourly) == 2 * 91 * 24
    assert sorted(set(hourly.index.year)) == [2024, 2025]
    assert list(hourly.columns) == ["temperature_c", "shortwave_wm2", "cloud_cover_pct"]
    steps = hourly.index.to_series().diff().dropna()
    assert (steps == pd.Timedelta("1h")).sum() == len(hourly) - 2


def test_weather_has_no_nan(hourly, fifteen):
    assert not hourly.isna().any().any()
    assert not fifteen.isna().any().any()


def test_fifteen_minute_resample_has_96_rows_per_day(fifteen):
    per_day = fifteen.groupby(fifteen.index.normalize()).size()
    assert (per_day == 96).all()
    assert len(per_day) == 2 * 91
    steps = fifteen.index.to_series().diff().dropna()
    within_season = steps[steps < pd.Timedelta("1D")]
    assert set(within_season.unique()) == {pd.Timedelta("15min")}


def test_resample_does_not_interpolate_across_season_gap(fifteen):
    dates = fifteen.index.normalize().unique()
    gap = (dates[1:] - dates[:-1]) > pd.Timedelta("1D")
    assert gap.sum() == 1
    last_2024 = dates[:-1][gap][0]
    assert last_2024.year == 2024 and last_2024.month == 6 and last_2024.day == 30


def test_design_hot_days_reach_43c(hourly, fifteen):
    daily = _daily_max(fifteen)
    count = int((daily >= 43).sum())
    if count == 0:
        pytest.skip("no day with max >= 43 C in the committed weather data")
    picked = pick_days(hourly, "design_hot", n=min(3, count), seed=1)
    picked_daily = _daily_max(picked)
    assert len(picked_daily) == min(3, count)
    assert (picked_daily >= 43).all()


def test_design_hot_raises_when_too_few_days(hourly, fifteen):
    count = int((_daily_max(fifteen) >= 43).sum())
    with pytest.raises(ValueError):
        pick_days(hourly, "design_hot", n=count + 1, seed=1)


def test_heatwave_run_is_consecutive_and_hot(hourly, fifteen):
    daily = _daily_max(fifteen)
    if not (daily >= 42).any():
        pytest.skip("no day with max >= 42 C in the committed weather data")
    picked = pick_days(hourly, "heatwave_run", n=1)
    days = pd.DatetimeIndex(picked.index.normalize().unique())
    assert (days[1:] - days[:-1] == pd.Timedelta("1D")).all()
    assert (_daily_max(picked) >= 42).all()
    assert (picked.groupby(picked.index.normalize()).size() == 96).all()


def test_typical_days_are_seeded(hourly):
    a = pick_days(hourly, "typical", n=5, seed=11)
    b = pick_days(hourly, "typical", n=5, seed=11)
    c = pick_days(hourly, "typical", n=5, seed=12)
    pd.testing.assert_frame_equal(a, b)
    assert not a.index.equals(c.index)


def test_pick_days_rejects_unknown_kind(hourly):
    with pytest.raises(ValueError):
        pick_days(hourly, "monsoon", n=1)


def test_forecast_bias_minus_four_has_mean_error_near_minus_four(fifteen, cfg):
    actual = fifteen["temperature_c"]
    bias = value(cfg, "weather.forecast_miss_bias_c")
    assert bias == -4
    forecast = ambient_forecast(actual, error_bias_c=bias, seed=5)
    mean_error = float((forecast - actual).mean())
    assert abs(mean_error - (-4.0)) < 0.5


def test_forecast_is_identical_for_same_seed_and_differs_by_stream(fifteen):
    actual = fifteen["temperature_c"]
    a = ambient_forecast(actual, error_bias_c=-4, seed=9)
    b = ambient_forecast(actual, error_bias_c=-4, seed=9)
    other = ambient_forecast(actual, error_bias_c=-4, seed=9, stream="other")
    pd.testing.assert_series_equal(a, b)
    assert not np.array_equal(a.to_numpy(), other.to_numpy())


def test_forecast_rejects_nan():
    series = pd.Series([1.0, np.nan], index=pd.date_range("2025-05-01", periods=2, freq="15min", tz=TZ))
    with pytest.raises(ValueError):
        ambient_forecast(series)


def test_synthetic_day_has_morning_minimum_and_afternoon_maximum():
    day = synthetic_day(44.0, 28.0, seed=7)
    assert len(day) == 96
    assert str(day.index.tz) == TZ
    assert day.index.to_series().diff().dropna().unique().tolist() == [pd.Timedelta("15min")]
    assert not day.isna().any()
    minimum_time = day.idxmin().time()
    maximum_time = day.idxmax().time()
    assert pd.Timestamp("04:00").time() <= minimum_time <= pd.Timestamp("07:30").time()
    assert pd.Timestamp("13:00").time() <= maximum_time <= pd.Timestamp("16:30").time()


def test_synthetic_day_is_deterministic_per_seed():
    a = synthetic_day(44.0, 28.0, seed=3)
    b = synthetic_day(44.0, 28.0, seed=3)
    c = synthetic_day(44.0, 28.0, seed=4)
    pd.testing.assert_series_equal(a, b)
    assert not np.array_equal(a.to_numpy(), c.to_numpy())


def test_synthetic_day_rejects_inverted_range():
    with pytest.raises(ValueError):
        synthetic_day(28.0, 44.0, seed=1)


def test_hottest_contiguous_rejects_gaps_and_breaks_ties():
    index = pd.date_range("2025-05-01", periods=5 * 96, freq="15min", tz=TZ)
    frame = pd.DataFrame({"temperature_c": np.repeat([20, 40, 40, 40, 20], 96)}, index=index)
    selected = pick_days(frame, "hottest_contiguous", 3)
    assert selected.index[0] == index[96]
    assert len(selected) == 288
    tied = frame.assign(temperature_c=40)
    assert pick_days(tied, "hottest_contiguous", 3).index[0] == index[0]
    missing = frame.drop(index[2 * 96])
    with pytest.raises(ValueError, match="no complete run"):
        pick_days(missing, "hottest_contiguous", 3)
