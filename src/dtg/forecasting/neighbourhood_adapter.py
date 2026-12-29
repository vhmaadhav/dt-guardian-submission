"""Adapter exposing :class:`NeighbourhoodForecaster` through the :class:`Forecaster` protocol.

Keeps ``NeighbourhoodForecaster`` and ``ScenarioRun`` untouched while allowing causal day-ahead
load forecasts (with optional :class:`OnlineConformalBand` calibration) to plug into
``ScenarioRun(..., forecaster_override=adapter)``.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from dtg.forecasting import neighbourhood as nb
from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP, TZ

DEFAULT_VALUE_COLUMNS: tuple[str, ...] = (
    "kva",
    "bau_kva",
    "target_kva",
    "dt_kva",
    "load_kw",
    "kw",
    "y",
)


def _resolve_value_column(df: pd.DataFrame, explicit: str | None) -> str:
    if explicit is not None:
        if explicit not in df.columns:
            raise ValueError(f"value_col {explicit!r} not found in columns {list(df.columns)}")
        return explicit
    for candidate in DEFAULT_VALUE_COLUMNS:
        if candidate in df.columns:
            return candidate
    raise ValueError(
        f"no load column found in {list(df.columns)}; expected one of {DEFAULT_VALUE_COLUMNS} "
        "or pass value_col explicitly"
    )


def _to_local_naive(index: pd.DatetimeIndex, tz_name: str | None) -> pd.DatetimeIndex:
    """Convert to wall-clock naive timestamps in ``tz_name`` so clock features match local time."""
    if index.tz is None:
        return index
    target = tz_name if tz_name is not None else str(index.tz)
    return index.tz_convert(target).tz_localize(None)


def _stamp_to_local_naive(ts: pd.Timestamp, tz_name: str | None) -> pd.Timestamp:
    if ts.tzinfo is None:
        if tz_name is not None:
            raise ValueError(f"t0 must be tz-aware to match fitted history ({tz_name})")
        return ts
    if tz_name is None:
        raise ValueError("t0 is tz-aware but fitted history index is naive")
    return ts.tz_convert(tz_name).tz_localize(None)


def _regularize_history(history: pd.Series, end_exclusive: pd.Timestamp) -> tuple[np.ndarray, pd.Timestamp]:
    """Align strictly ``< end_exclusive`` history onto a gap-free 15-minute array."""
    sliced = history.loc[history.index < end_exclusive]
    if sliced.empty:
        return np.empty(0, dtype=float), end_exclusive
    first = sliced.index[0]
    last = end_exclusive - STEP
    if last < first:
        return np.empty(0, dtype=float), end_exclusive
    grid = pd.date_range(first, last, freq=STEP)
    aligned = sliced.reindex(grid)
    return aligned.to_numpy(dtype=float), first


def _causal_fallback(
    hist: pd.Series,
    future_local: pd.DatetimeIndex,
    spread_frac: float,
) -> tuple[np.ndarray, bool]:
    """Finite causal same-clock persistence band from strictly past observations."""
    finite = hist.dropna()
    finite = finite.loc[np.isfinite(finite.to_numpy(dtype=float))]
    n = len(future_local)
    if finite.empty:
        return np.zeros((n, 3), dtype=float), False

    allows_negative = bool((finite.to_numpy(dtype=float) < 0.0).any())
    # Keep the most recent finite observation for each (hour, minute) slot.
    slot_keys = finite.index.hour * 60 + finite.index.minute
    by_slot: dict[int, float] = {}
    for slot, val in zip(slot_keys.to_numpy(), finite.to_numpy(dtype=float), strict=True):
        by_slot[int(slot)] = float(val)
    last_val = float(finite.iloc[-1])

    future_slots = (future_local.hour * 60 + future_local.minute).to_numpy()
    p50 = np.array([by_slot.get(int(s), last_val) for s in future_slots], dtype=float)
    half = np.abs(p50) * spread_frac
    return np.column_stack([p50 - half, p50, p50 + half]), allows_negative


class NeighbourhoodForecasterAdapter:
    """Wraps :class:`dtg.forecasting.neighbourhood.NeighbourhoodForecaster` as a ``Forecaster``.

    Parameters
    ----------
    model:
        Optional pre-fitted :class:`NeighbourhoodForecaster`. When supplied, :meth:`fit` stores the
        history DataFrame without refitting ``model``. When ``None``, :meth:`fit` trains a new model
        if the provided history contains valid origins.
    value_col:
        Column in ``df`` passed to :meth:`fit` holding the load series (kW or kVA). When ``None``,
        matches the first present name in ``DEFAULT_VALUE_COLUMNS``.
    use_aci:
        If ``True``, apply causal :class:`OnlineConformalBand` calibration built strictly from past
        origin residuals whose target timestamps are ``< t0``.
    fit_before:
        Optional cutoff timestamp applied during :meth:`fit` when training a model internally; only
        training origins whose full target horizon ends at or before ``fit_before`` are used.
    """

    name = "neighbourhood"

    def __init__(
        self,
        *,
        model: nb.NeighbourhoodForecaster | None = None,
        value_col: str | None = None,
        use_aci: bool = True,
        tree_share: float = 0.5,
        rounds: int = 200,
        threads: int = 1,
        seeds: int = 1,
        version: int = 2,
        train_every: int = 24,
        min_history_frac: float = 0.9,
        fallback_spread_frac: float = 0.10,
        aci_alpha: float = 0.20,
        aci_gamma: float = 0.05,
        aci_window: int = 256,
        aci_min_offset: float = -1e6,
        aci_max_offset: float = 1e6,
        aci_every: int = 24,
        aci_max_origins: int = 12,
        fit_before: pd.Timestamp | None = None,
    ) -> None:
        if not 0.0 <= fallback_spread_frac < 1.0:
            raise ValueError(f"fallback_spread_frac must be in [0, 1), got {fallback_spread_frac}")
        if train_every < 1:
            raise ValueError(f"train_every must be >= 1, got {train_every}")
        if aci_every < 1:
            raise ValueError(f"aci_every must be >= 1, got {aci_every}")
        if aci_max_origins < 1:
            raise ValueError(f"aci_max_origins must be >= 1, got {aci_max_origins}")
        if not 0.0 <= min_history_frac <= 1.0:
            raise ValueError(f"min_history_frac must be in [0, 1], got {min_history_frac}")

        self._pretrained = model is not None
        self._model: nb.NeighbourhoodForecaster | None = model
        self.value_col = value_col
        self.use_aci = bool(use_aci)
        self.tree_share = tree_share
        self.rounds = rounds
        self.threads = threads
        self.seeds = seeds
        self.version = version
        self.train_every = train_every
        self.min_history_frac = min_history_frac
        self.fallback_spread_frac = float(fallback_spread_frac)
        self.aci_alpha = aci_alpha
        self.aci_gamma = aci_gamma
        self.aci_window = aci_window
        self.aci_min_offset = aci_min_offset
        self.aci_max_offset = aci_max_offset
        self.aci_every = aci_every
        self.aci_max_origins = aci_max_origins
        self.fit_before = fit_before

        self._history: pd.Series | None = None
        self._tz_name: str | None = None
        self._output_tz: str | None = None

    def fit(self, df: pd.DataFrame) -> None:
        """Store load history from ``df`` and, unless pre-fitted, train ``NeighbourhoodForecaster``."""
        if not isinstance(df.index, pd.DatetimeIndex):
            raise ValueError("df must have a DatetimeIndex")
        col = _resolve_value_column(df, self.value_col)
        values = df[col].astype(float)
        if df.index.tz is not None:
            self._tz_name = str(df.index.tz)
            self._output_tz = TZ
        else:
            self._tz_name = None
            self._output_tz = None

        local_index = _to_local_naive(df.index, self._tz_name)
        series = pd.Series(values.to_numpy(dtype=float), index=local_index, name=col).sort_index()
        if series.index.has_duplicates:
            series = series.groupby(level=0).last()
        self._history = series

        if self._pretrained:
            return

        self._model = None
        if len(series) < nb.HISTORY + nb.HORIZON:
            return

        end_exclusive = series.index[-1] + STEP
        kw, start = _regularize_history(series, end_exclusive)
        if len(kw) < nb.HISTORY + nb.HORIZON:
            return

        s = nb.Series(kw, start)
        at = nb.origins(s, every=self.train_every)
        if self.fit_before is not None:
            cutoff = _stamp_to_local_naive(pd.Timestamp(self.fit_before), self._tz_name)
            at = at[s.time(at + nb.HORIZON) <= cutoff]
        if len(at) == 0:
            return

        # Skip fitting if every origin has zero or sub-MIN_SCALE history; NeighbourhoodForecaster.fit
        # raises ValueError("need at least one array to concatenate") when no valid origins remain.
        _, _, scale = nb.table(s, at)
        at = at[np.isfinite(scale[:, 0]) & (scale[:, 0] >= nb.MIN_SCALE)]
        if len(at) == 0:
            return

        model = nb.NeighbourhoodForecaster(
            tree_share=self.tree_share,
            rounds=self.rounds,
            threads=self.threads,
            seeds=self.seeds,
            version=self.version,
        )
        model.fit([(s, at)])
        self._model = model

    def _horizon_index(
        self, t0: pd.Timestamp, horizon_steps: int
    ) -> tuple[pd.DatetimeIndex, pd.DatetimeIndex]:
        if horizon_steps <= 0:
            raise ValueError(f"horizon_steps must be positive, got {horizon_steps}")
        ts = pd.Timestamp(t0)
        local_t0 = _stamp_to_local_naive(ts, self._tz_name)
        local_index = pd.date_range(local_t0, periods=horizon_steps, freq=STEP)
        if ts.tzinfo is not None:
            out_tz = self._output_tz or TZ
            out_index = pd.date_range(ts.tz_convert(out_tz), periods=horizon_steps, freq=STEP)
        else:
            out_index = local_index
        return out_index, local_index

    def _calibrate_causally(
        self,
        model: nb.NeighbourhoodForecaster,
        s: nb.Series,
        origin_pos: int,
        raw_now: np.ndarray,
    ) -> np.ndarray:
        """Fit a causal :class:`OnlineConformalBand` on origins whose realized steps are ``< origin_pos``."""
        ok = np.isfinite(s.kw[:origin_pos])
        seen = np.concatenate([[0], np.cumsum(ok)])
        offset = (s.start.hour * 60 + s.start.minute) // 15
        candidates = np.arange(nb.HISTORY, origin_pos)
        candidates = candidates[(candidates + offset) % self.aci_every == 0]
        if len(candidates):
            enough_past = (
                seen[candidates] - seen[candidates - nb.HISTORY] >= self.min_history_frac * nb.HISTORY
            )
            candidates = candidates[enough_past]
        if len(candidates) == 0:
            return raw_now

        past_at = candidates[-self.aci_max_origins :]
        past_preds = model.predict(s, past_at)

        cal = nb.OnlineConformalBand(
            alpha=self.aci_alpha,
            gamma=self.aci_gamma,
            window=self.aci_window,
            min_offset=self.aci_min_offset,
            max_offset=self.aci_max_offset,
        )
        for idx, pos in enumerate(past_at):
            end_pos = min(int(pos) + nb.HORIZON, origin_pos)
            k = end_pos - int(pos)
            if k <= 0:
                continue
            y_slice = s.kw[int(pos) : end_pos]
            cal.update(past_preds[idx, :k, :], y_slice)
        return cal.calibrate(raw_now)

    @staticmethod
    def _tile_horizon(day_quantiles: np.ndarray, horizon_steps: int) -> np.ndarray:
        if horizon_steps <= nb.HORIZON:
            return day_quantiles[:horizon_steps, :]
        idx = np.arange(horizon_steps) % nb.HORIZON
        return day_quantiles[idx, :]

    @staticmethod
    def _enforce_invariants(
        values: np.ndarray,
        horizon_steps: int,
        allows_negative: bool,
    ) -> np.ndarray:
        arr = np.asarray(values, dtype=float)
        if arr.shape != (horizon_steps, 3):
            raise ValueError(f"expected shape ({horizon_steps}, 3), got {arr.shape}")
        if not np.isfinite(arr).all():
            raise ValueError("forecast contains non-finite values")
        arr = np.sort(arr, axis=1)
        if not allows_negative:
            arr = np.maximum(arr, 0.0)
        return arr

    def predict(
        self,
        t0: pd.Timestamp,
        horizon_steps: int,
        features: pd.DataFrame | None = None,
    ) -> QuantileForecast:
        """Predict strictly causal P10/P50/P90 load quantiles starting at ``t0``."""
        del features
        if self._history is None:
            raise RuntimeError("NeighbourhoodForecasterAdapter must be fitted before predict()")

        out_index, local_index = self._horizon_index(t0, horizon_steps)
        local_t0 = local_index[0]

        kw, start = _regularize_history(self._history, local_t0)
        use_full = (
            self._model is not None
            and len(kw) >= nb.HISTORY
            and int(np.isfinite(kw[-nb.HISTORY :]).sum()) >= self.min_history_frac * nb.HISTORY
        )

        if not use_full:
            hist_before = self._history.loc[self._history.index < local_t0]
            raw, allows_negative = _causal_fallback(hist_before, local_index, self.fallback_spread_frac)
            band = self._enforce_invariants(raw, horizon_steps, allows_negative)
            return QuantileForecast(out_index, {q: band[:, i] for i, q in enumerate(nb.LEVELS)})

        assert self._model is not None
        # Keep strictly the window ending at local_t0 - STEP; never touch >= local_t0.
        s = nb.Series(kw, start)
        origin_pos = len(kw)
        # Ensure future calendar stamps in nb.table match local_index by verifying alignment.
        raw_now = self._model.predict(s, np.array([origin_pos]))[0]
        if self.use_aci:
            raw_now = self._calibrate_causally(self._model, s, origin_pos, raw_now)

        recent_week = kw[origin_pos - 7 * nb.DAY : origin_pos]
        allows_negative = bool((np.nan_to_num(recent_week) < 0.0).any())
        tiled = self._tile_horizon(raw_now, horizon_steps)
        band = self._enforce_invariants(tiled, horizon_steps, allows_negative)
        return QuantileForecast(out_index, {q: band[:, i] for i, q in enumerate(nb.LEVELS)})


__all__: Sequence[str] = (
    "DEFAULT_VALUE_COLUMNS",
    "NeighbourhoodForecasterAdapter",
)
