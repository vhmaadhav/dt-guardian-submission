"""Origin-safe features for direct, pooled multi-horizon quantile forecasts.

All observed quantities are strictly before the forecast origin. Future covariates
must be explicitly supplied as forecasts; true future loads are never features.
"""

import numpy as np
import pandas as pd

from dtg.schema import STEP


def chronological_split(frame, train_fraction=0.6, calibration_fraction=0.2):
    """Split chronologically by complete origin days, keeping horizons together."""
    if not 0 < train_fraction < 1 or not 0 < calibration_fraction < 1 - train_fraction:
        raise ValueError("split fractions must leave non-empty train, calibration and test")
    if not frame.index.is_monotonic_increasing or frame.index.has_duplicates:
        raise ValueError("split input must have sorted, unique timestamps")
    days = frame.index.normalize().unique()
    a, b = int(len(days) * train_fraction), int(len(days) * (train_fraction + calibration_fraction))
    if not 0 < a < b < len(days):
        raise ValueError("not enough days for three splits")
    return (
        frame.loc[frame.index < days[a]],
        frame.loc[(frame.index >= days[a]) & (frame.index < days[b])],
        frame.loc[frame.index >= days[b]],
    )


def origin_features(history, t0, future):
    """Rows for forecast target times, conditioned only on observations before t0.

    history columns: kva, ambient_c; future columns: ambient_fc_c, pv_fc_kw,
    ev_request_count. Missing lags remain NaN (LightGBM handles missing values).
    One-step lag is relative to origin; day lags are relative to target, masked
    if their timestamp is not strictly before origin (including horizons >24 h).
    """
    t0 = pd.Timestamp(t0)
    if t0.tzinfo is None or future.index.tz is None:
        raise ValueError("features require tz-aware timestamps")
    if len(future) == 0 or (future.index < t0).any():
        raise ValueError("future targets must start at or after origin")
    observed = history.loc[history.index < t0]
    targets = future.index
    x = pd.DataFrame(index=targets)
    x["hour"] = targets.hour + targets.minute / 60
    x["day_of_week"] = targets.day_of_week
    x["horizon_step"] = (targets - t0) / STEP
    kva = observed.kva
    x["lag_1_step"] = kva.get(t0 - STEP, np.nan)
    for days in (1, 2):
        source = targets - pd.Timedelta(days=days)
        x[f"lag_{days}_day"] = kva.reindex(source).to_numpy()
    recent = kva.loc[kva.index >= t0 - pd.Timedelta(days=1)]
    x["rolling_mean"] = recent.mean()
    x["rolling_max"] = recent.max()
    x["ambient_observed_c"] = observed.ambient_c.get(t0 - STEP, np.nan)
    for name in ["ambient_fc_c", "pv_fc_kw", "ev_request_count"]:
        x[name] = future[name].to_numpy()
    return x.astype(float)
