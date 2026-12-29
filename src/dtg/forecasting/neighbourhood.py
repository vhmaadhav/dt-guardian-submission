"""Day-ahead load forecast for a group of homes, made for a small offline controller.

The idea: tomorrow looks like the last few days, so forecast only the difference from them. Everything is
divided by the group's own recent average, which lets a model trained on one neighbourhood run on another.
Inputs are the group's past load and the clock. No weather, no internet, no future value.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np
import pandas as pd

DAY, HORIZON, CONTEXT = 96, 96, 2048  # 15-minute steps
DAYS_BACK = 14
HISTORY = (DAYS_BACK + 1) * DAY  # needed before an origin
LEVELS = (0.1, 0.5, 0.9)
MIN_SCALE = 1e-6


@dataclass(frozen=True)
class Series:
    """Average kW per reporting home on a gap-free 15-minute clock. Steps with too few homes are NaN."""

    kw: np.ndarray
    start: pd.Timestamp

    def time(self, i: np.ndarray) -> pd.DatetimeIndex:
        return self.start + pd.to_timedelta(np.asarray(i) * 15, unit="min")


def group_mean(homes: pd.DataFrame, min_homes: int = 10) -> Series:
    """``homes``: one column of kW per home on a regular 15-minute index, NaN while the meter is silent."""
    enough = homes.notna().sum(axis=1) >= min_homes
    return Series(homes.mean(axis=1).where(enough).to_numpy(float), homes.index[0])


def origins(s: Series, every: int = 6 * 4, first: int = HISTORY) -> np.ndarray:
    """Forecast start positions with a full day ahead and at least 90 % of the past fifteen days."""
    ok = np.isfinite(s.kw)
    seen = np.concatenate([[0], np.cumsum(ok)])
    at = np.arange(first, len(s.kw) - HORIZON + 1)
    offset = (s.start.hour * 60 + s.start.minute) // 15
    at = at[(at + offset) % every == 0]
    full = seen[at + HORIZON] - seen[at] == HORIZON
    past = seen[at] - seen[at - HISTORY] >= 0.9 * HISTORY
    return at[full & past & ok[at - 1]]


def _smooth(x: np.ndarray, half: int) -> np.ndarray:
    """Centred moving average along the last axis, ignoring NaN, edges shortened."""
    ok = np.isfinite(x)
    pad = [(0, 0)] * (x.ndim - 1) + [(1, 0)]
    total = np.cumsum(np.pad(np.where(ok, x, 0.0), pad), axis=-1)
    count = np.cumsum(np.pad(ok.astype(float), pad), axis=-1)
    n = x.shape[-1]
    lo, hi = np.maximum(np.arange(n) - half, 0), np.minimum(np.arange(n) + half + 1, n)
    with np.errstate(invalid="ignore", divide="ignore"):
        return (total[..., hi] - total[..., lo]) / (count[..., hi] - count[..., lo])


NAMES = (
    "day1", "day2", "day3", "day7", "day1_smooth", "week", "week_smooth", "week_spread", "last",
    "last_hour", "last_3h", "gap_hour", "gap_3h", "gap_day", "gap_hour_faded", "trend_1", "trend_3", "lead",
    "sin1", "cos1", "sin2", "cos2", "weekday", "same_kind_of_day",
    "gap_now", "gap_2h", "gap_6h", "gap_now_faded", "gap_3h_faded", "slope", "day14", "fortnight",
    "gap_yesterday",
)  # fmt: skip


def _window_mean(window: np.ndarray) -> np.ndarray:
    """Average available readings per row. Keep silent windows missing for the downstream model."""
    count = np.count_nonzero(~np.isnan(window), axis=1)
    total = np.nansum(window, axis=1)
    return np.divide(total, count, out=np.full_like(total, np.nan), where=count > 0)


def table(s: Series, at: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Features (n, HORIZON, len(NAMES)), reference forecast (n, HORIZON), scale (n, 1). Past values only."""
    past = np.stack([s.kw[at - d * DAY + k] for d in range(1, DAYS_BACK + 2) for k in range(DAY)], axis=1)
    past = past.reshape(len(at), DAYS_BACK + 1, DAY)  # [:, d-1, k] is d days before target step k
    days = past[:, :7]
    with np.errstate(invalid="ignore", divide="ignore"):
        raw_scale = np.nanmean(np.abs(days), axis=(1, 2))[:, None]  # abs: a feeder with solar can export
        valid = np.isfinite(raw_scale) & (raw_scale >= MIN_SCALE)
        denom = np.where(valid, raw_scale, 1.0)
        scale = np.where(valid, raw_scale, 0.0)
        days = np.where(valid[:, :, None], days / denom[:, :, None], 0.0)
        older = np.where(valid[:, :, None], past[:, 7:DAYS_BACK] / denom[:, :, None], 0.0)
        fortnight = np.nanmean(np.concatenate([days, older], axis=1), axis=1)
        week, spread = np.nanmean(days, axis=1), np.nanstd(days, axis=1)
        level = np.nanmean(days, axis=2)  # average of each past day
    smooth1, smooth_week = _smooth(days[:, 0], 4), _smooth(week, 2)
    fill = lambda x: np.where(np.isfinite(x), x, smooth_week)  # noqa: E731
    reference = 0.4 * fill(smooth1) + 0.6 * smooth_week

    recent = days[:, 0]  # the 24 h just before the origin, oldest first
    # How far the last hours sit above or below the usual level for that time of day.
    usual = np.nanmean(days[:, 1:], axis=1)
    gap = recent - usual
    hour_gap = _window_mean(gap[:, -4:])
    three_gap, day_gap = _window_mean(gap[:, -12:]), _window_mean(gap)
    last_hour, last_3h = _window_mean(recent[:, -4:]), _window_mean(recent[:, -12:])
    two_gap, six_gap = _window_mean(gap[:, -8:]), _window_mean(gap[:, -24:])
    before = _window_mean(gap[:, -8:-4])
    # The same gap a day earlier at the coming hours: does a high evening tend to repeat?
    gap_yesterday = _smooth(gap, 8)
    gap_now = np.where(np.isfinite(gap[:, -1]), gap[:, -1], hour_gap)
    lead = np.arange(1, HORIZON + 1)
    when = s.time((at[:, None] + np.arange(HORIZON)).ravel())
    clock = (2 * np.pi * (when.hour + when.minute / 60) / 24).to_numpy(float).reshape(len(at), HORIZON)
    weekday = when.day_of_week.to_numpy(float).reshape(len(at), HORIZON)

    def wide(x: np.ndarray) -> np.ndarray:
        return np.broadcast_to(x[:, None], (len(at), HORIZON))

    # Average of the past week's days of the same kind (Sunday, or not).
    kind = np.stack([(weekday - d) % 7 == 6 for d in range(1, 8)], axis=1) == (weekday == 6)[:, None]
    with np.errstate(invalid="ignore", divide="ignore"):
        alike = np.nansum(np.where(kind, days, np.nan), axis=1) / (kind & np.isfinite(days)).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        # Signed daily means can cross zero on solar-exporting feeders; guard ratio denominators.
        ref_l1 = np.nanmean(level[:, 1:], axis=1)
        ref_l3 = np.nanmean(level[:, 3:], axis=1)
        trend_1 = np.clip(level[:, 0] / np.where(np.abs(ref_l1) >= 0.1, ref_l1, np.nan), -5.0, 5.0)
        trend_3 = np.clip(
            np.nanmean(level[:, :3], axis=1) / np.where(np.abs(ref_l3) >= 0.1, ref_l3, np.nan), -5.0, 5.0
        )
    columns = [
        days[:, 0], days[:, 1], days[:, 2], days[:, 6], smooth1, week, smooth_week, spread,
        wide(recent[:, -1]), wide(last_hour), wide(last_3h), wide(hour_gap), wide(three_gap), wide(day_gap),
        wide(hour_gap) * np.exp(-lead / 16), wide(trend_1), wide(trend_3),
        np.broadcast_to(lead, (len(at), HORIZON)), np.sin(clock), np.cos(clock), np.sin(2 * clock),
        np.cos(2 * clock), weekday, alike,
        wide(gap_now), wide(two_gap), wide(six_gap), wide(gap_now) * np.exp(-lead / 4),
        wide(three_gap) * np.exp(-lead / 32), wide(hour_gap - before), older[:, 6], _smooth(fortnight, 2),
        gap_yesterday,
    ]  # fmt: skip
    return np.stack(columns, axis=2), reference, scale


def target(s: Series, at: np.ndarray) -> np.ndarray:
    return s.kw[at[:, None] + np.arange(HORIZON)]


class NeighbourhoodForecaster:
    """Boosted trees and a linear model on the difference from the last few days, averaged."""

    def __init__(
        self, tree_share: float = 0.5, rounds: int = 250, threads: int = 4, seeds: int = 1, version: int = 2
    ) -> None:
        """``version`` 1 keeps to the first design's inputs, for comparison."""
        self.tree_share, self.rounds, self.threads, self.seeds = tree_share, rounds, threads, seeds
        self.version = version
        self.used = NAMES if version > 1 else NAMES[: NAMES.index("gap_now")]

    def _linear_inputs(self, x: np.ndarray, reference: np.ndarray) -> np.ndarray:
        """Gaps from the reference, each allowed a different weight early and late in the day ahead."""
        lead = x[..., NAMES.index("lead")]
        early = np.exp(-lead / 12)
        shape = [NAMES.index(n) for n in ("day1", "day2", "day3", "day7", "day1_smooth", "week_smooth")]
        shape.append(NAMES.index("same_kind_of_day"))
        level = [NAMES.index(n) for n in ("gap_hour", "gap_3h", "gap_day")]
        cols = [np.ones_like(lead), early]
        for i in shape:
            d = np.where(np.isfinite(x[..., i]), x[..., i] - reference, 0.0)
            cols += [d, d * early]
        for i in level:
            g = np.nan_to_num(x[..., i])
            cols += [g, g * early, g * reference, g * np.exp(-lead / 48)]
        if self.version > 1:
            for name in ("day14", "fortnight"):
                v = x[..., NAMES.index(name)]
                cols.append(np.where(np.isfinite(v), v - reference, 0.0))
            for name, fade in (("gap_now", 3), ("gap_now", 8), ("gap_2h", 16), ("gap_6h", 48), ("slope", 6)):
                cols.append(np.nan_to_num(x[..., NAMES.index(name)]) * np.exp(-lead / fade))
            cols.append(np.nan_to_num(x[..., NAMES.index("gap_yesterday")]))
        for name in ("trend_1", "trend_3"):
            v = np.nan_to_num(x[..., NAMES.index(name)], nan=1.0, posinf=1.0, neginf=1.0)
            cols.append((v - 1) * reference)
        return np.nan_to_num(np.stack([c.ravel() for c in cols], axis=1), nan=0.0, posinf=0.0, neginf=0.0)

    def fit(self, parts: list[tuple[Series, np.ndarray]]) -> NeighbourhoodForecaster:
        """``parts``: series with the origins to learn from. The caller keeps targets before the test."""
        import lightgbm as lgb

        xs, ls, ys = [], [], []
        for s, at in parts:
            x, reference, scale = table(s, at)
            ok = np.isfinite(scale[:, 0]) & (scale[:, 0] >= MIN_SCALE)
            if not ok.any():
                continue
            x, reference, scale, at = x[ok], reference[ok], scale[ok], at[ok]
            xs.append(x.reshape(-1, x.shape[2])[:, : len(self.used)])
            ls.append(self._linear_inputs(x, reference))
            ys.append((target(s, at) / scale - reference).ravel())
        x, lin, y = np.concatenate(xs), np.concatenate(ls), np.concatenate(ys)
        base = {"learning_rate": 0.04, "num_leaves": 31, "min_data_in_leaf": 400, "feature_fraction": 0.7}
        base |= {"bagging_fraction": 0.7, "bagging_freq": 1, "lambda_l2": 5.0, "seed": 0, "verbose": -1}
        base |= {"deterministic": True, "force_row_wise": True, "num_threads": self.threads}
        data = lgb.Dataset(x, y, free_raw_data=False)
        self.trees = {
            q: [
                lgb.train(base | {"objective": "quantile", "alpha": q, "seed": k}, data, self.rounds)
                for k in range(self.seeds)
            ]
            for q in LEVELS
        }
        # Median regression by reweighted least squares, lightly shrunk.
        self.mean, self.std = lin.mean(0), lin.std(0) + 1e-9
        self.mean[0], self.std[0] = 0.0, 1.0
        z = (lin - self.mean) / self.std
        w = np.ones(len(y))
        for _ in range(12):
            zw = z * w[:, None]
            self.coef = np.linalg.solve(zw.T @ z + 1e-3 * w.sum() * np.eye(z.shape[1]), zw.T @ y)
            w = 1 / np.maximum(np.abs(y - z @ self.coef), 0.02)
        return self

    def parts(self, s: Series, at: np.ndarray) -> dict[str, np.ndarray]:
        x, reference, scale = table(s, at)
        flat = x.reshape(-1, x.shape[2])[:, : len(self.used)]
        trees = [
            np.mean([t.predict(flat, num_threads=self.threads) for t in self.trees[q]], axis=0)
            for q in LEVELS
        ]
        trees = np.stack(trees, axis=1).reshape(len(at), HORIZON, 3)
        z = (self._linear_inputs(x, reference) - self.mean) / self.std
        linear = (z @ self.coef).reshape(len(at), HORIZON)
        return {"reference": reference, "scale": scale, "trees": trees, "linear": linear}

    def predict(self, s: Series, at: np.ndarray) -> np.ndarray:
        """(n, HORIZON, 3): the 10, 50 and 90 % levels in kW per home."""
        p = self.parts(s, at)
        middle = self.tree_share * p["trees"][..., 1] + (1 - self.tree_share) * p["linear"]
        shift = (middle - p["trees"][..., 1])[..., None]
        out = (p["reference"][..., None] + p["trees"] + shift) * p["scale"][..., None]
        out = np.sort(out, axis=2)
        # Load cannot go below zero, unless this feeder has exported in the last week.
        week = np.stack([s.kw[i - 7 * DAY : i] for i in at])
        exports = (np.nan_to_num(week) < 0).any(axis=1)[:, None, None]
        return np.where(exports, out, np.maximum(out, 0.0))


class OnlineConformalBand:
    """Adaptive conformal calibration (ACI + rolling residual shift) for a 10–90 % forecast band.

    Strictly causal: call :meth:`calibrate` before calling :meth:`update` with the observed values
    for that step.
    """

    def __init__(
        self,
        alpha: float = 0.20,
        gamma: float = 0.05,
        window: int = 256,
        min_offset: float = -1e6,
        max_offset: float = 1e6,
    ) -> None:
        if not 0.0 < alpha < 1.0:
            raise ValueError(f"alpha must be in (0, 1), got {alpha}")
        if gamma < 0.0:
            raise ValueError(f"gamma must be non-negative, got {gamma}")
        if window < 1:
            raise ValueError(f"window must be >= 1, got {window}")
        if min_offset > max_offset:
            raise ValueError(f"min_offset ({min_offset}) must be <= max_offset ({max_offset})")
        self.alpha = float(alpha)
        self.gamma = float(gamma)
        self.window = int(window)
        self.min_offset = float(min_offset)
        self.max_offset = float(max_offset)
        self.alpha_t = float(alpha)
        self._scores: deque[float] = deque(maxlen=self.window)

    def offset(self) -> float:
        """Current symmetric band adjustment estimated from past nonconformity scores."""
        if not self._scores:
            return float(np.clip(0.0, self.min_offset, self.max_offset))
        arr = np.asarray(self._scores, dtype=float)
        n = len(arr)
        level = float(np.clip(np.ceil((n + 1) * (1.0 - self.alpha_t)) / n, 0.0, 1.0))
        q = float(np.quantile(arr, level, method="higher"))
        if not np.isfinite(q):
            return float(np.clip(0.0, self.min_offset, self.max_offset))
        return float(np.clip(q, self.min_offset, self.max_offset))

    def calibrate(self, quantiles: np.ndarray) -> np.ndarray:
        """Apply the current causal offset to ``(..., 3)`` quantile predictions without crossing."""
        out = np.asarray(quantiles, dtype=float).copy()
        if out.ndim < 1 or out.shape[-1] != 3:
            raise ValueError(f"Expected quantiles with last dimension 3, got shape {out.shape}")
        offset = self.offset()
        lo, mid, hi = out[..., 0] - offset, out[..., 1], out[..., 2] + offset
        # Preserve non-finite entries so downstream fail-closed checks still catch them.
        finite = np.isfinite(lo) & np.isfinite(mid) & np.isfinite(hi)
        out[..., 0] = np.where(finite, np.minimum(lo, mid), out[..., 0])
        out[..., 2] = np.where(finite, np.maximum(hi, mid), out[..., 2])
        return out

    def update(self, quantiles: np.ndarray, y: np.ndarray) -> float:
        """Observe realized target ``y`` for raw ``quantiles`` and return the updated offset."""
        q = np.asarray(quantiles, dtype=float)
        if q.ndim < 1 or q.shape[-1] != 3:
            raise ValueError(f"Expected quantiles with last dimension 3, got shape {q.shape}")
        yt = np.asarray(y, dtype=float)
        lo, mid, hi = q[..., 0], q[..., 1], q[..., 2]
        finite = np.isfinite(lo) & np.isfinite(mid) & np.isfinite(hi) & np.isfinite(yt)
        if not finite.any():
            return self.offset()
        lo_f, mid_f, hi_f, y_f = lo[finite], mid[finite], hi[finite], yt[finite]
        current = self.offset()
        cal_lo = np.minimum(lo_f - current, mid_f)
        cal_hi = np.maximum(hi_f + current, mid_f)
        miss_rate = float(((y_f < cal_lo) | (y_f > cal_hi)).mean())
        self.alpha_t = float(np.clip(self.alpha_t + self.gamma * (self.alpha - miss_rate), 0.0, 1.0))
        scores = np.maximum(lo_f - y_f, y_f - hi_f)
        self._scores.extend(float(s) for s in scores.ravel())
        return self.offset()


# ------------------------------------------------------------------ simple rivals
def simple(s: Series, at: np.ndarray) -> dict[str, np.ndarray]:
    x, reference, scale = table(s, at)
    get = lambda n: x[..., NAMES.index(n)]  # noqa: E731
    week = get("week")
    out = {
        "same time yesterday": get("day1"),
        "same time last week": get("day7"),
        "average of last 7 days": week,
    }
    return {k: np.where(np.isfinite(v), v, week) * scale for k, v in out.items()} | {
        "blend of recent days": reference * scale
    }
