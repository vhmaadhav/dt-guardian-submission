"""Ambient temperature and irradiance signals for the scenario simulator (#23).

Real data: hourly Lucknow weather from the Open-Meteo archive (ERA5 reanalysis, not station
measurements), committed as ``data/weather/lucknow_summer.csv`` by ``scripts/fetch_weather.py``.
It covers 1 April to 30 June of 2024 and 2025. Reanalysis is spatially smoothed, so these maxima may
understate local station peaks.

Synthetic: :func:`synthetic_day` and :func:`ambient_forecast` produce labelled synthetic
signals. They are for Monte Carlo variety beyond the two observed summers. Do not present their
output as field data.

Units: temperature in degC, irradiance in W/m2, timestamps tz-aware ``Asia/Kolkata``.
Parameters (thresholds, diurnal times, AR(1) coefficient, noise sizes) come from
``config/assumptions.yaml`` under ``weather``.
"""

from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd

from dtg.config import load_assumptions, repo_root, value
from dtg.rng import rng
from dtg.schema import STEP, TZ

WEATHER_RELPATH = Path("data") / "weather" / "lucknow_summer.csv"
HOURLY_COLUMNS = ("temperature_c", "shortwave_wm2", "cloud_cover_pct")
DAY_KINDS = ("design_hot", "typical", "heatwave_run", "hottest_contiguous")
DayKind = Literal["design_hot", "typical", "heatwave_run", "hottest_contiguous"]
DEFAULT_SYNTHETIC_DAY = "2025-05-15"


def _cfg(cfg: dict[str, Any] | None) -> dict[str, Any]:
    return load_assumptions() if cfg is None else cfg


def _hours(hhmm: str) -> float:
    hours, minutes = hhmm.split(":")
    return int(hours) + int(minutes) / 60.0


def _ar1(n: int, phi: float, sd: float, gen: np.random.Generator) -> np.ndarray:
    """Stationary AR(1) noise with standard deviation ``sd`` and coefficient ``phi``."""
    eps = gen.standard_normal(n)
    out = np.empty(n)
    out[0] = sd * eps[0]
    scale = sd * np.sqrt(1.0 - phi * phi)
    for i in range(1, n):
        out[i] = phi * out[i - 1] + scale * eps[i]
    return out


def load_weather(path: str | Path | None = None) -> pd.DataFrame:
    """Load the hourly weather file as a tz-aware ``Asia/Kolkata`` frame.

    Columns: ``temperature_c``, ``shortwave_wm2``, ``cloud_cover_pct``. ``path`` defaults to
    ``data/weather/lucknow_summer.csv`` in the repository.
    """
    resolved = repo_root() / WEATHER_RELPATH if path is None else Path(path)
    raw = pd.read_csv(resolved)
    stamps = pd.to_datetime(raw.pop("timestamp"), utc=True).dt.tz_convert(TZ)
    frame = raw.astype(float)
    frame.index = pd.DatetimeIndex(stamps, name="timestamp")
    frame = frame.sort_index()
    if frame.index.has_duplicates:
        raise ValueError(f"{resolved}: duplicate timestamps")
    if (frame.index.to_series().diff().dropna() < pd.Timedelta("1h")).any():
        raise ValueError(f"{resolved}: timestamps are finer than hourly")
    return frame[list(HOURLY_COLUMNS)]


def _is_hourly(frame: pd.DataFrame) -> bool:
    """True when every step is at least one hour (hourly data, possibly with gaps between seasons)."""
    steps = frame.index.to_series().diff().dropna()
    return len(steps) > 0 and bool((steps >= pd.Timedelta("1h")).all())


def _resample_block(hourly: pd.DataFrame) -> pd.DataFrame:
    """Resample one contiguous hourly block onto the 15-minute grid."""
    grid = pd.date_range(hourly.index[0], hourly.index[-1] + pd.Timedelta("45min"), freq=STEP, tz=TZ)
    combined = hourly.reindex(hourly.index.union(grid))
    interp = combined.interpolate(method="time").ffill().reindex(grid)
    out = pd.DataFrame(index=grid)
    out.index.name = "timestamp"
    out["temperature_c"] = interp["temperature_c"]
    out["shortwave_wm2"] = interp["shortwave_wm2"].clip(lower=0.0)
    out["cloud_cover_pct"] = interp["cloud_cover_pct"].clip(lower=0.0, upper=100.0)
    return out


def to_15min(hourly: pd.DataFrame) -> pd.DataFrame:
    """Resample an hourly weather frame onto the 15-minute grid (``STEP``).

    Temperature and cloud cover are linearly interpolated in time. Irradiance is interpolated and
    clipped at zero. Each contiguous block of hours (one summer) is resampled on its own, so no
    values are interpolated across the gap between seasons. Each block runs from its first hour to
    its last hour plus 45 minutes, so every full day has 96 rows. The last quarter-hours of a block
    hold the last hourly value, because the archive has no later hour to interpolate towards.
    """
    if not _is_hourly(hourly):
        raise ValueError("to_15min expects an hourly frame")
    gap_starts = (hourly.index.to_series().diff() != pd.Timedelta("1h")).to_numpy().cumsum()
    blocks = [_resample_block(block) for _, block in hourly.groupby(gap_starts)]
    return pd.concat(blocks)


def _daily_max(fifteen: pd.DataFrame) -> pd.Series:
    return fifteen["temperature_c"].groupby(fifteen.index.normalize()).max()


def _heatwave_runs(daily: pd.Series, threshold_c: float) -> list[list[pd.Timestamp]]:
    """Maximal runs of consecutive calendar days whose daily maximum is at or above the threshold."""
    runs: list[list[pd.Timestamp]] = []
    current: list[pd.Timestamp] = []
    for day, tmax in daily.items():
        if tmax >= threshold_c:
            if current and (day - current[-1]) != pd.Timedelta("1D"):
                runs.append(current)
                current = []
            current.append(day)
        elif current:
            runs.append(current)
            current = []
    if current:
        runs.append(current)
    return runs


def pick_days(
    df: pd.DataFrame,
    kind: DayKind,
    n: int,
    seed: int | None = None,
    cfg: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """Return the 15-minute weather for ``n`` days of the requested kind, in chronological order.

    ``df`` may be the hourly frame from :func:`load_weather` or an existing 15-minute frame.

    - ``design_hot``: ``n`` days drawn at random (seeded) from days whose maximum temperature is at
      least ``weather.design_hot_tmax_c`` (43 degC). Raises ``ValueError`` if there are fewer than ``n``.
    - ``hottest_contiguous``: the n complete consecutive days with the highest mean
      daily maximum temperature; ties choose the earliest start. No season/gap bridging.
    - ``typical``: ``n`` days drawn at random (seeded) from all days.
    - ``heatwave_run``: the ``n`` longest runs of consecutive days with a maximum of at least
      ``weather.heatwave_tmax_c`` (42 degC), longest first. Deterministic; ``seed`` is not used.
      Raises ``ValueError`` if there are fewer than ``n`` runs.
    """
    if kind not in DAY_KINDS:
        raise ValueError(f"unknown kind {kind!r}; expected one of {DAY_KINDS}")
    if n < 1:
        raise ValueError("n must be at least 1")
    fifteen = to_15min(df) if _is_hourly(df) else df
    daily = _daily_max(fifteen)
    c = _cfg(cfg)
    gen = rng(seed, "pick_days", kind)

    if kind == "hottest_contiguous":
        candidates = []
        for start in daily.index:
            grid = pd.date_range(start, periods=n * 96, freq=STEP)
            if grid.isin(fifteen.index).all():
                days = pd.date_range(start, periods=n, freq="D")
                candidates.append((float(daily.reindex(days).mean()), start, days))
        if not candidates:
            raise ValueError(f"no complete run of {n} consecutive days")
        _, _, chosen = min(candidates, key=lambda item: (-item[0], item[1]))
    elif kind == "design_hot":
        threshold = float(value(c, "weather.design_hot_tmax_c"))
        eligible = daily.index[daily.to_numpy() >= threshold]
        if len(eligible) < n:
            raise ValueError(f"only {len(eligible)} day(s) with max >= {threshold} C; asked for {n}")
        chosen = list(eligible[gen.choice(len(eligible), size=n, replace=False)])
    elif kind == "typical":
        if len(daily) < n:
            raise ValueError(f"only {len(daily)} day(s) of data; asked for {n}")
        chosen = list(daily.index[gen.choice(len(daily), size=n, replace=False)])
    else:
        threshold = float(value(c, "weather.heatwave_tmax_c"))
        runs = _heatwave_runs(daily, threshold)
        if len(runs) < n:
            raise ValueError(f"only {len(runs)} heatwave run(s) with max >= {threshold} C; asked for {n}")
        ranked = sorted(runs, key=lambda run: (-len(run), run[0]))[:n]
        chosen = [day for run in ranked for day in run]

    wanted = pd.DatetimeIndex(sorted(chosen))
    mask = fifteen.index.normalize().isin(wanted)
    return fifteen.loc[mask]


def synthetic_day(
    tmax_c: float,
    tmin_c: float,
    seed: int | None = None,
    day: str = DEFAULT_SYNTHETIC_DAY,
    cfg: dict[str, Any] | None = None,
) -> pd.Series:
    """Return one synthetic 15-minute temperature day (96 values, degC), labelled synthetic.

    The diurnal shape is a half-cosine rise from the minimum (``weather.tmin_time``, 05:30) to the
    maximum (``weather.tmax_time``, 15:00), then a half-cosine fall back to the minimum. AR(1) noise
    is added. The same ``seed`` always gives the same day. ``day`` sets the calendar date.
    """
    if tmax_c <= tmin_c:
        raise ValueError("tmax_c must be greater than tmin_c")
    c = _cfg(cfg)
    t_min = _hours(value(c, "weather.tmin_time"))
    t_max = _hours(value(c, "weather.tmax_time"))
    phi = float(value(c, "weather.ar1_phi"))
    sd = float(value(c, "weather.synth_noise_sd_c"))

    index = pd.date_range(pd.Timestamp(day, tz=TZ), periods=96, freq=STEP, name="timestamp")
    hour = np.arange(96) * 0.25
    rising = (hour >= t_min) & (hour < t_max)
    rise_frac = (hour - t_min) / (t_max - t_min)
    fall_len = (t_min - t_max) % 24.0
    fall_frac = ((hour - t_max) % 24.0) / fall_len
    shape = np.where(
        rising,
        (1.0 - np.cos(np.pi * np.clip(rise_frac, 0.0, 1.0))) / 2.0,
        (1.0 + np.cos(np.pi * np.clip(fall_frac, 0.0, 1.0))) / 2.0,
    )
    base = tmin_c + (tmax_c - tmin_c) * shape
    noise = _ar1(96, phi, sd, rng(seed, "synthetic_day"))
    return pd.Series(base + noise, index=index, name="temperature_c")


def ambient_forecast(
    actual: pd.Series,
    error_bias_c: float = 0.0,
    error_sd_c: float | None = None,
    seed: int | None = None,
    stream: str = "ambient_fc",
    cfg: dict[str, Any] | None = None,
) -> pd.Series:
    """Return a day-ahead ambient forecast: ``actual + bias + AR(1) error``, in degC.

    ``error_bias_c`` is a systematic offset. The forecast-miss scenario uses
    ``weather.forecast_miss_bias_c`` (-4 degC, forecast too cool). ``error_sd_c`` is the stationary
    standard deviation of the error (default ``weather.forecast_error_sd_c``). The AR(1) coefficient
    is ``weather.ar1_phi`` per sample of ``actual``, so pass the 15-minute series. The same
    ``seed`` and ``stream`` give the same error.
    """
    if actual.isna().any():
        raise ValueError("actual contains NaN")
    c = _cfg(cfg)
    sd = float(value(c, "weather.forecast_error_sd_c")) if error_sd_c is None else error_sd_c
    phi = float(value(c, "weather.ar1_phi"))
    error = _ar1(len(actual), phi, sd, rng(seed, stream))
    forecast = actual.to_numpy(dtype=float) + error_bias_c + error
    return pd.Series(forecast, index=actual.index, name="ambient_fc_c")
