"""Loader for the public "Distributed Transformer Monitoring" data.

Source: Kaggle ``sreshta140/ai-transformer-monitoring``. One transformer, about 15-minute readings from
25 Jun 2019 to 14 Apr 2020: phase voltages and currents, and the oil (OTI), winding (WTI) and ambient (ATI)
temperature indicators. No nameplate is published. The licence is "copyright-authors", so no row of it is
committed: only summary numbers leave the Kaggle kernel.

The last 30 % of the calendar span is the holdout. ``load`` leaves its values out unless ``open_holdout`` is
set, and only ``scripts/dtm_holdout.py`` sets it.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import least_squares

TIME = "DeviceTimeStamp"
TRAIN_END, VAL_END = 0.55, 0.70  # fractions of the calendar span: train, validation, holdout
CURRENTS, VOLTAGES = ("IL1", "IL2", "IL3"), ("VL1", "VL2", "VL3")
TEMPS = ("OTI", "WTI", "ATI")


def find_data(root: Path = Path("/kaggle/input")) -> Path:
    hits = sorted(root.rglob("Overview.csv"))
    if not hits:
        raise SystemExit(f"Overview.csv not found under {root}")
    return hits[0].parent


def _read(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df[TIME] = pd.to_datetime(df[TIME])
    return df.sort_values(TIME, kind="stable").drop_duplicates(TIME).set_index(TIME)


def boundaries(index: pd.DatetimeIndex) -> tuple[pd.Timestamp, pd.Timestamp]:
    """End of training and end of validation, by calendar time."""
    span = index[-1] - index[0]
    return index[0] + TRAIN_END * span, index[0] + VAL_END * span


def load(folder: Path, open_holdout: bool = False) -> tuple[pd.DataFrame, tuple[pd.Timestamp, pd.Timestamp]]:
    """Electrical and temperature readings joined on the time stamp, without the holdout by default."""
    df = _read(folder / "CurrentVoltage.csv").join(_read(folder / "Overview.csv"), how="inner")
    train_end, val_end = boundaries(df.index)
    return (df if open_holdout else df[df.index < val_end]), (train_end, val_end)


# ------------------------------------------------------------------ cleaning and 24 h windows
STEP_MIN, HORIZON, ORIGIN_EVERY = 15, 96, 24  # 24 h forecasts, one starting every 6 h
OIL_RANGE, AMBIENT_RANGE = (5.0, 100.0), (5.0, 50.0)  # outside these a reading is a sensor fault
MAX_GAP = 3  # fill at most three missing 15-minute steps


def clean(df: pd.DataFrame) -> pd.DataFrame:
    """15-minute grid of oil, ambient and load (kVA). Faulty readings and long gaps stay missing.

    A reading that differs by more than 8 K from the median of its neighbours (75 minutes) is a spike: oil
    with a time constant of hours cannot do that.
    """
    out = pd.DataFrame(index=df.index)
    for name, col, (lo, hi) in (("oil", "OTI", OIL_RANGE), ("ambient", "ATI", AMBIENT_RANGE)):
        x = df[col].astype(float).where(lambda v, lo=lo, hi=hi: (v >= lo) & (v <= hi))
        out[name] = x.where((x - x.rolling(5, center=True, min_periods=2).median()).abs() <= 8.0)
    live = (df[list(VOLTAGES)] > 100).all(axis=1)
    out["kva"] = sum(df[v] * df[i] for v, i in zip(VOLTAGES, CURRENTS, strict=True)) / 1000
    out["kva"] = out["kva"].where(live)
    return out.resample(f"{STEP_MIN}min").mean().interpolate(limit=MAX_GAP, limit_area="inside")


@dataclass(frozen=True)
class Windows:
    """Forecasts of ``HORIZON`` steps, one row per origin. ``start`` is the oil temperature at the origin."""

    origin: pd.DatetimeIndex
    start: np.ndarray  # (n,)
    yesterday: np.ndarray  # (n, HORIZON) oil 24 h before each target, all read before the origin
    oil: np.ndarray  # (n, HORIZON) target
    ambient: np.ndarray
    kva: np.ndarray
    hour: np.ndarray

    def __len__(self) -> int:
        return len(self.origin)

    def take(self, mask: np.ndarray) -> Windows:
        return Windows(*(getattr(self, f.name)[mask] for f in fields(self)))


def windows(grid: pd.DataFrame) -> Windows:
    """Every 6-hourly origin whose previous and next 24 h are complete."""
    v = {c: grid[c].to_numpy(float) for c in ("oil", "ambient", "kva")}
    ok = np.isfinite(np.column_stack(list(v.values()))).all(axis=1)
    hour = (grid.index.hour + grid.index.minute / 60).to_numpy(float)
    quarter = (grid.index.hour * 4 + grid.index.minute // 15).to_numpy()
    at = [
        i
        for i in range(HORIZON, len(grid) - HORIZON)
        if quarter[i] % ORIGIN_EVERY == 0 and ok[i - HORIZON + 1 : i + HORIZON + 1].all()
    ]
    ahead = np.array(at)[:, None] + np.arange(1, HORIZON + 1) if at else np.empty((0, HORIZON), int)
    return Windows(
        origin=grid.index[at],
        start=v["oil"][at],
        yesterday=v["oil"][ahead - HORIZON],
        oil=v["oil"][ahead],
        ambient=v["ambient"][ahead],
        kva=v["kva"][ahead],
        hour=hour[ahead],
    )


# ------------------------------------------------------------------ physics
X_OIL, NOON = (
    0.8,
    12.5,
)  # IEC 60076-7 ONAN distribution oil exponent; solar noon by the clock, fixed not fitted
PARAMS = ("rated_kva", "tau_min", "offset_k", "sun_k", "dtheta_or_k")
LOWER = np.array([20.0, 15.0, -10.0, 0.0, 1.0])
UPPER = np.array([2000.0, 1200.0, 10.0, 40.0, 80.0])
START = np.array([200.0, 180.0, 0.0, 5.0, 35.0])


def sun(hour: np.ndarray) -> np.ndarray:
    """Daylight shape: 1 at solar noon, 0 at night. The site is unknown, so it is not real irradiance."""
    return np.clip(np.cos(2 * np.pi * (hour - NOON) / 24), 0.0, None)


def simulate(p: np.ndarray, w: Windows, r_loss: float) -> np.ndarray:
    """First-order top-oil model of IEC 60076-7 run freely for 24 h from the oil temperature at the origin.

    d(oil)/dt = (ambient + offset + sun gain + rise(load) - oil) / tau, with the standard's
    rise = dtheta_or * ((1 + R K^2) / (1 + R))^x. No oil reading after the origin is used.
    """
    rated, tau, offset, gain, dtheta = p
    k2 = (w.kva / rated) ** 2
    target = w.ambient + offset + gain * sun(w.hour) + dtheta * ((1 + r_loss * k2) / (1 + r_loss)) ** X_OIL
    keep = np.exp(-STEP_MIN / tau)
    out, now = np.empty_like(target), w.start
    for j in range(target.shape[1]):
        now = keep * now + (1 - keep) * target[:, j]
        out[:, j] = now
    return out


@dataclass(frozen=True)
class Fit:
    values: dict[str, float]
    free: tuple[str, ...]
    converged: bool
    at_bounds: tuple[str, ...]
    vector: np.ndarray


def fit_physics(w: Windows, r_loss: float, free: tuple[str, ...], fixed: dict[str, float]) -> Fit:
    """Robust least squares on whole 24 h paths. Parameters not in ``free`` take the value in ``fixed``."""
    base = np.array([fixed.get(n, s) for n, s in zip(PARAMS, START, strict=True)])
    idx = [PARAMS.index(n) for n in free]
    lo, hi = LOWER[idx], UPPER[idx]

    def full(z: np.ndarray) -> np.ndarray:
        p = base.copy()
        p[idx] = z
        return p

    def residual(z: np.ndarray) -> np.ndarray:
        return (simulate(full(z), w, r_loss) - w.oil).ravel()

    best = None
    for tau0 in (60.0, 180.0, 500.0):
        z0 = START[idx].copy()
        if "tau_min" in free:
            z0[free.index("tau_min")] = tau0
        sol = least_squares(residual, z0, bounds=(lo, hi), loss="soft_l1", f_scale=2.0, x_scale=hi - lo)
        if best is None or sol.cost < best.cost:
            best = sol
    edge = 1e-3 * (hi - lo)
    # A gain of zero is a physical answer (no sun effect), not a failed fit.
    hit = tuple(
        n
        for n, z, a, b, e in zip(free, best.x, lo, hi, edge, strict=True)
        if (z - a < e and n != "sun_k") or b - z < e
    )
    p = full(best.x)
    return Fit(dict(zip(PARAMS, map(float, p), strict=True)), free, bool(best.success), hit, p)


# ------------------------------------------------------------------ comparisons with the same inputs
def features(w: Windows, with_hour: bool) -> np.ndarray:
    cols = [np.ones_like(w.kva), w.ambient, w.kva / 100, (w.kva / 100) ** 2]
    if with_hour:
        a = 2 * np.pi * w.hour / 24
        cols += [np.cos(a), np.sin(a), np.cos(2 * a), np.sin(2 * a)]
    return np.stack([c.ravel() for c in cols], axis=1)


def regression(train: Windows, test: Windows, with_hour: bool) -> np.ndarray:
    coef = np.linalg.lstsq(features(train, with_hour), train.oil.ravel(), rcond=None)[0]
    return (features(test, with_hour) @ coef).reshape(test.oil.shape)


def boosted(train: Windows, test: Windows) -> np.ndarray:
    """Gradient boosting that also sees the starting temperature and the lead time. A strong comparator."""
    import lightgbm as lgb

    def x(w: Windows) -> np.ndarray:
        lead = np.broadcast_to(np.arange(1, HORIZON + 1), w.oil.shape)
        start = np.broadcast_to(w.start[:, None], w.oil.shape)
        return np.stack([a.ravel() for a in (w.ambient, w.kva, w.hour, start, lead)], axis=1)

    params = {"objective": "l2", "learning_rate": 0.05, "num_leaves": 15, "min_data_in_leaf": 200}
    params |= {"seed": 0, "deterministic": True, "force_row_wise": True, "verbose": -1}
    model = lgb.train(params, lgb.Dataset(x(train), train.oil.ravel()), num_boost_round=300)
    return model.predict(x(test)).reshape(test.oil.shape)
