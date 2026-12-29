"""Stand-in forecasters until the quantile model (#35) lands.

Both implement the :class:`dtg.forecasting.base.Forecaster` protocol. ``fit`` is a no-op because
neither model learns anything. Both return P10, P50 and P90 DT kVA over ``horizon_steps`` steps from
``t0``.

- :class:`OracleForecaster` returns the true future uncontrolled DT kVA as P50. It is an upper bound
  on forecast skill, useful for checking the dispatcher in isolation.
- :class:`PersistenceForecaster` returns the same clock time on the previous day as P50. It uses only
  history before ``t0`` when the horizon is at most 24 h. On the first day of the history, where no
  previous day exists, it uses the same clock time on that first day.

Both give a symmetric band of ``± spread_frac * P50``. P50 is kVA and therefore non-negative, so
P10 is non-negative for ``spread_frac < 1``.
"""

import numpy as np
import pandas as pd

from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP, TZ


def _horizon_index(t0: pd.Timestamp, horizon_steps: int) -> pd.DatetimeIndex:
    if horizon_steps <= 0:
        raise ValueError(f"horizon_steps must be positive, got {horizon_steps}")
    start = pd.Timestamp(t0)
    if start.tzinfo is None:
        raise ValueError(f"t0 must be tz-aware ({TZ})")
    return pd.date_range(start.tz_convert(TZ), periods=horizon_steps, freq=STEP)


def _check_spread(spread_frac: float) -> float:
    if not 0.0 <= spread_frac < 1.0:
        raise ValueError(f"spread_frac must be in [0, 1), got {spread_frac}")
    return float(spread_frac)


def _quantiles(index: pd.DatetimeIndex, p50: np.ndarray, spread_frac: float) -> QuantileForecast:
    return QuantileForecast(
        index=index,
        quantiles={
            0.1: p50 * (1.0 - spread_frac),
            0.5: p50,
            0.9: p50 * (1.0 + spread_frac),
        },
    )


def _require_no_gaps(values: pd.Series, what: str) -> np.ndarray:
    arr = values.to_numpy(dtype=float)
    if np.isnan(arr).any():
        raise ValueError(f"{what} does not cover every forecast step")
    return arr


class OracleForecaster:
    """P50 is the true future uncontrolled DT kVA. Synthetic upper bound, not a forecast."""

    def __init__(self, true_kva: pd.Series, spread_frac: float = 0.0) -> None:
        index = true_kva.index
        if not isinstance(index, pd.DatetimeIndex) or index.tz is None:
            raise ValueError(f"true_kva must have a tz-aware DatetimeIndex ({TZ})")
        self.true_kva = true_kva
        self.spread_frac = _check_spread(spread_frac)

    def fit(self, df: pd.DataFrame) -> None:
        """No-op. The oracle already knows the truth."""
        del df

    def predict(self, t0: pd.Timestamp, horizon_steps: int, features: pd.DataFrame) -> QuantileForecast:
        del features
        index = _horizon_index(t0, horizon_steps)
        p50 = _require_no_gaps(self.true_kva.reindex(index), "true_kva")
        return _quantiles(index, p50, self.spread_frac)


class PersistenceForecaster:
    """P50 is the same clock time on the previous day, from ``history_kva``."""

    def __init__(self, history_kva: pd.Series, spread_frac: float = 0.10) -> None:
        index = history_kva.index
        if not isinstance(index, pd.DatetimeIndex) or index.tz is None:
            raise ValueError(f"history_kva must have a tz-aware DatetimeIndex ({TZ})")
        if len(index) == 0:
            raise ValueError("history_kva is empty")
        self.history_kva = history_kva
        self.spread_frac = _check_spread(spread_frac)

    def fit(self, df: pd.DataFrame) -> None:
        """No-op. Persistence has no parameters."""
        del df

    def predict(self, t0: pd.Timestamp, horizon_steps: int, features: pd.DataFrame) -> QuantileForecast:
        del features
        index = _horizon_index(t0, horizon_steps)
        first = self.history_kva.index[0]
        previous_day = index - pd.Timedelta(days=1)
        clock_on_first_day = first.normalize() + (index - index.normalize())
        source = previous_day.where(previous_day >= first, clock_on_first_day)
        p50 = _require_no_gaps(self.history_kva.reindex(source), "history_kva")
        return _quantiles(index, p50, self.spread_frac)
