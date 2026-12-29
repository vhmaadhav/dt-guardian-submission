"""Quantile forecast container and the forecaster interface.

The container and ``Forecaster`` protocol are defined in #11. Quantile model (P10/P50/P90) is
implemented by #35; conformal recalibration (CQR) by #36. The dispatcher depends only on the
``QuantileForecast`` invariants checked here.
"""

from dataclasses import dataclass
from typing import Protocol

import numpy as np
import pandas as pd

REQUIRED_QUANTILES = (0.1, 0.5, 0.9)


@dataclass(frozen=True, eq=False)
class QuantileForecast:
    """DT kVA forecast per 15-minute step, one array per quantile level.

    ``eq=False`` because the arrays are compared with numpy, not with ``==``.
    """

    index: pd.DatetimeIndex
    quantiles: dict[float, np.ndarray]

    def __post_init__(self) -> None:
        missing = [q for q in REQUIRED_QUANTILES if q not in self.quantiles]
        if missing:
            raise ValueError(f"missing quantile levels: {missing}")
        levels = sorted(self.quantiles)
        if not all(0 < q < 1 for q in levels):
            raise ValueError(f"quantile levels must be in (0, 1), got {levels}")
        for q in levels:
            if np.shape(self.quantiles[q]) != (len(self.index),):
                raise ValueError(f"quantile {q}: expected {len(self.index)} values")
        for lower, upper in zip(levels, levels[1:], strict=False):
            if np.any(self.quantiles[lower] > self.quantiles[upper]):
                raise ValueError(f"quantile {lower} exceeds quantile {upper} at some step")

    @property
    def p10(self) -> np.ndarray:
        return self.quantiles[0.1]

    @property
    def p50(self) -> np.ndarray:
        return self.quantiles[0.5]

    @property
    def p90(self) -> np.ndarray:
        return self.quantiles[0.9]

    def width(self) -> np.ndarray:
        """P90 minus P10 per step, in kVA. Controllers use it to scale conservativeness (#38)."""
        return self.p90 - self.p10

    def at(self, level: float) -> np.ndarray:
        """Evaluate a planning quantile by linear interpolation between supplied levels.

        Supplied knots are returned unchanged. Interpolated levels are a planning approximation,
        not separately fitted or conformally calibrated quantiles. Unmodelled tails are refused.
        """
        levels = sorted(self.quantiles)
        if not np.isfinite(level) or not levels[0] <= level <= levels[-1]:
            raise ValueError(f"planning quantile must lie in [{levels[0]}, {levels[-1]}], got {level}")
        if level in self.quantiles:
            return self.quantiles[level]
        upper = int(np.searchsorted(levels, level))
        lo, hi = levels[upper - 1], levels[upper]
        fraction = (level - lo) / (hi - lo)
        return self.quantiles[lo] + fraction * (self.quantiles[hi] - self.quantiles[lo])


class Forecaster(Protocol):
    """Fit on history, then predict quantiles for ``horizon_steps`` steps starting at ``t0``."""

    def fit(self, df: pd.DataFrame) -> None: ...

    def predict(self, t0: pd.Timestamp, horizon_steps: int, features: pd.DataFrame) -> QuantileForecast: ...
