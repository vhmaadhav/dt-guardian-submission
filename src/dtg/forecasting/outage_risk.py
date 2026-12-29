"""Chance of a power cut in each quarter hour of the next day, learned from when past cuts happened.

Load shedding keeps to a timetable for days or weeks and then changes. The model sees only the line's own
past cuts and the clock. Voltage gave no useful warning on the development city.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

DAY, HORIZON, BACK = 96, 96, 28
DARK_VOLTS, SHARED = 50.0, 0.7

NAMES = (
    "day1", "day2", "day3", "day7", "day14", "near1", "near2", "near3", "near7", "week",
    "near_week", "fortnight", "month", "near_month", "hours_1d", "hours_3d", "hours_7d", "hours_28d",
    "out_now", "out_last_hour", "since_last", "lead", "sin1", "cos1", "sin2", "cos2", "sunday",
    "month_of_year",
)  # fmt: skip


def lines(dark: pd.DataFrame, minimum: int = 3, alike: float = 0.6) -> list[list[str]]:
    """Homes that lose power together, by correlation. Pass only the period you are allowed to learn from."""
    c = dark.astype("float32").corr(min_periods=30 * 480).fillna(0)
    left, groups = sorted(c.columns), []
    while left:
        seed = max(left, key=lambda m: ((c.loc[m, left] > alike).sum(), m))
        near = [m for m in left if m == seed or c.loc[seed, m] > alike]
        groups.append(near)
        left = [m for m in left if m not in near]
    return [g for g in groups if len(g) >= minimum]


def line_state(dark: pd.DataFrame, homes: list[str]) -> pd.Series:
    """Share of each quarter hour a line is out: at least 70 % of its reporting homes dark together."""
    seen = dark[homes].notna().sum(axis=1)
    out = (dark[homes].sum(axis=1) / seen.where(seen >= 2) >= SHARED).astype("float32").where(seen >= 2)
    return out.resample("15min").mean()


def origins(out: np.ndarray, start: pd.Timestamp, every: int = 24) -> np.ndarray:
    """Forecast starts (00, 06, 12, 18 h) with a full day ahead and 80 % of the last 28 days known."""
    ok = np.concatenate([[0], np.cumsum(np.isfinite(out))])
    at = np.arange(BACK * DAY, len(out) - HORIZON + 1)
    at = at[(at + (start.hour * 60 + start.minute) // 15) % every == 0]
    return at[(ok[at + HORIZON] - ok[at] == HORIZON) & (ok[at] - ok[at - BACK * DAY] >= 0.8 * BACK * DAY)]


def _mean(x: np.ndarray, axis) -> np.ndarray:
    n = np.isfinite(x).sum(axis=axis)
    return np.where(n > 0, np.nansum(x, axis=axis) / np.maximum(n, 1), np.nan)


def table(out: np.ndarray, start: pd.Timestamp, at: np.ndarray) -> np.ndarray:
    """(n, HORIZON, features). Only values before each origin are read."""
    past = np.stack([out[a - BACK * DAY : a] for a in at]).reshape(len(at), BACK, DAY)[:, ::-1]  # day 1 first
    wrapped = np.concatenate([past[..., -4:], past, past[..., :4]], axis=2)
    near = _mean(
        np.stack([wrapped[..., i : i + DAY] for i in range(9)]), 0
    )  # within an hour of the same time
    recent = past[:, 0]
    seen = np.where(np.isfinite(recent), recent, 0)
    last = np.where((seen > 0.5).any(axis=1), DAY - 1 - (seen[:, ::-1] > 0.5).argmax(axis=1), -1)
    since = np.where(last >= 0, DAY - 1 - last, 2 * DAY) / 4
    lead = np.arange(1, HORIZON + 1)
    when = start + pd.to_timedelta((at[:, None] + np.arange(HORIZON)).ravel() * 15, unit="min")
    clock = (2 * np.pi * (when.hour + when.minute / 60) / 24).to_numpy(float).reshape(len(at), HORIZON)

    def wide(x: np.ndarray) -> np.ndarray:
        return np.broadcast_to(np.asarray(x, float)[:, None], (len(at), HORIZON))

    columns = [
        past[:, 0], past[:, 1], past[:, 2], past[:, 6], past[:, 13],
        near[:, 0], near[:, 1], near[:, 2], near[:, 6],
        _mean(past[:, :7], 1), _mean(near[:, :7], 1), _mean(past[:, :14], 1), _mean(past, 1), _mean(near, 1),
        wide(24 * _mean(past[:, 0], 1)), wide(24 * _mean(past[:, :3], (1, 2))),
        wide(24 * _mean(past[:, :7], (1, 2))), wide(24 * _mean(past, (1, 2))),
        wide(seen[:, -1]), wide(seen[:, -4:].mean(axis=1)), wide(since),
        np.broadcast_to(lead, (len(at), HORIZON)),
        np.sin(clock), np.cos(clock), np.sin(2 * clock), np.cos(2 * clock),
        (when.day_of_week == 6).astype(float).reshape(len(at), HORIZON),
        when.month.to_numpy(float).reshape(len(at), HORIZON),
    ]  # fmt: skip
    return np.stack(columns, axis=2)


def truth(out: np.ndarray, at: np.ndarray) -> np.ndarray:
    """1 where the line is out for at least half of the quarter hour."""
    return (out[at[:, None] + np.arange(HORIZON)] >= 0.5).astype(float)


class OutageRisk:
    def __init__(self, rounds: int = 200, threads: int = 4) -> None:
        self.rounds, self.threads = rounds, threads

    def fit(self, x: np.ndarray, y: np.ndarray) -> OutageRisk:
        import lightgbm as lgb

        params = {"objective": "binary", "learning_rate": 0.03, "num_leaves": 15, "min_data_in_leaf": 1000}
        params |= {"feature_fraction": 0.6, "bagging_fraction": 0.7, "bagging_freq": 1, "lambda_l2": 10.0}
        params |= {"seed": 0, "deterministic": True, "force_row_wise": True, "num_threads": self.threads}
        data = lgb.Dataset(x.reshape(-1, x.shape[2]), y.ravel())
        self.model = lgb.train(params | {"verbose": -1}, data, self.rounds)
        return self

    def predict(self, x: np.ndarray) -> np.ndarray:
        return self.model.predict(x.reshape(-1, x.shape[2])).reshape(x.shape[:2])


def simple(x: np.ndarray, base: float) -> dict[str, np.ndarray]:
    """Rules anyone could use. Missing history falls back to the base rate."""
    get = lambda n: np.where(np.isfinite(x[..., NAMES.index(n)]), x[..., NAMES.index(n)], base)  # noqa: E731
    return {
        "always the average": np.full(x.shape[:2], base),
        "same as yesterday": get("day1"),
        "how often at this time, last 7 days": get("week"),
        "how often near this time, last 7 days": get("near_week"),
        "how often near this time, last 28 days": get("near_month"),
    }


def auc(y: np.ndarray, p: np.ndarray) -> float:
    """Chance that a random cut quarter hour is ranked above a random normal one."""
    y = np.asarray(y, float).ravel()
    if not len(y):
        return float("nan")
    rank = pd.Series(np.asarray(p, float).ravel()).rank().to_numpy()
    n1 = float(y.sum())
    n0 = len(y) - n1
    return float((rank[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)) if n1 and n0 else float("nan")


def block_bootstrap_ci(
    diff: np.ndarray,
    when: pd.DatetimeIndex,
    block_days: int = 7,
    draws: int = 10_000,
    seed: int = 0,
) -> tuple[float, float, float]:
    """Paired calendar-block bootstrap 95% interval over forecast-level differences."""
    diff = np.asarray(diff, float)
    days = (when.normalize() - when.normalize().min()).days // block_days
    grouped = pd.Series(diff).groupby(days)
    total, count = grouped.sum().to_numpy(float), grouped.count().to_numpy(float)
    pick = np.random.default_rng(seed).integers(0, len(total), (draws, len(total)))
    boot = total[pick].sum(axis=1) / count[pick].sum(axis=1)
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return float(diff.mean()), float(lo), float(hi)


def block_ratio_diff_ci(
    num_a: np.ndarray,
    num_b: np.ndarray,
    denom: np.ndarray,
    when: pd.DatetimeIndex,
    block_days: int = 7,
    draws: int = 10_000,
    seed: int = 0,
) -> tuple[float, float, float]:
    """Paired calendar-block bootstrap 95% interval for sum(num_a)/sum(denom) - sum(num_b)/sum(denom)."""
    delta = np.asarray(num_a, float) - np.asarray(num_b, float)
    denom = np.asarray(denom, float)
    total_d = float(denom.sum())
    if total_d <= 0:
        return float("nan"), float("nan"), float("nan")
    blocks = (when.normalize() - when.normalize().min()).days // block_days
    num_g = pd.Series(delta).groupby(blocks).sum().to_numpy(float)
    den_g = pd.Series(denom).groupby(blocks).sum().to_numpy(float)
    pick = np.random.default_rng(seed).integers(0, len(num_g), (draws, len(num_g)))
    ds = den_g[pick].sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        boot = np.where(ds > 0, num_g[pick].sum(axis=1) / ds, np.nan)
    lo, hi = np.nanpercentile(boot, [2.5, 97.5])
    return float(delta.sum() / total_d), float(lo), float(hi)
