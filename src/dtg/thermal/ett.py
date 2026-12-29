"""Real-data check of the IS 2026-7 top-oil structure on ETT-small (#123).

What this can show: the first-order top-oil structure of :mod:`dtg.thermal.model` (ultimate top-oil rise
from load through the exponent ``x``, top-oil time constant, Euler sub-stepping) fitted to the measured oil
temperature ``OT`` of one real transformer.

What it cannot show (ETT has no such columns):
- the hot spot: ETT has no winding sensor, so only top-oil is validated;
- the ambient: ETT has no ambient temperature, so ambient is a fitted seasonal proxy (daily and, when the
  training span allows, annual harmonics), not a measurement;
- the nameplate: ETT has no kVA rating, so ``rated_load`` is a fitted scale of a load magnitude proxy,
  not kVA; the loss ratio R, the winding constants and the sub-step settings are taken from the IS 1180
  profile and held fixed.
The fitted values describe the ETT unit at its own site. They say nothing about the Indian 200 kVA DT
parameters.

Everything here is pure numpy/pandas. Downloaded CSVs are data: read with pandas only, never executed.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.thermal.model import DEFAULT_SUBSTEP_MIN, ThermalParams, _substeps

LOAD_COLS: tuple[str, ...] = ("HUFL", "HULL", "MUFL", "MULL", "LUFL", "LULL")
TARGET_COL = "OT"
# A-priori bounds, fixed before any result was seen (not tuned on data). Fits that end at a bound are flagged.
X_LO, X_HI = 0.5, 1.2  # top-oil exponent x (ONAN distribution values sit at 0.8)
TAU_LO_MIN, TAU_HI_MIN = 15.0, 600.0  # top-oil time constant, min (IS 2026-7 distribution ONAN: 180 min)
DTHETA_LO_K, DTHETA_HI_K = 1.0, 60.0  # top-oil rise at rated load, K (IS 1180 EEL-2 profile: 35 K)
RATED_LO, RATED_HI = 1e-2, 1e3  # scale of the load proxy (units are not kVA; broad on purpose)
PHYS_NAMES = ("rated_load", "dtheta_or_k", "tau_o_min", "x_exp")
DAYS_PER_MONTH = 30  # Informer convention: 12 / 4 / 4 months of 30 days each
ANNUAL_MIN_SPAN_DAYS = 180  # the annual harmonic needs at least half a year of training span


# ---------------------------------------------------------------- data


def verify_manifest(data_dir: Path, names: Sequence[str], manifest_path: Path) -> None:
    """Refuse to use a raw ETT file whose sha256 differs from the committed manifest."""
    manifest = json.loads(manifest_path.read_text())
    expected = {entry["name"]: entry["sha256"] for entry in manifest["files"]}
    for name in names:
        if name not in expected:
            raise ValueError(f"{name} is not in {manifest_path}")
        digest = hashlib.sha256((data_dir / name).read_bytes()).hexdigest()
        if digest != expected[name]:
            raise ValueError(f"{name}: sha256 {digest} does not match the manifest, refusing to use it")


def load_ett(path: Path) -> pd.DataFrame:
    """Read one ETT CSV with pandas and check its shape: required columns, no gaps, regular sampling."""
    df = pd.read_csv(path)
    required = ("date", *LOAD_COLS, TARGET_COL)
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"{path.name}: missing columns {missing}")
    df["date"] = pd.to_datetime(df["date"], format="%Y-%m-%d %H:%M:%S")
    values = df[[*LOAD_COLS, TARGET_COL]]
    if not np.isfinite(values.to_numpy(dtype=float)).all():
        raise ValueError(f"{path.name}: non-finite values")
    steps = df["date"].diff().dropna().unique()
    if len(steps) != 1 or steps[0] <= pd.Timedelta(0):
        raise ValueError(f"{path.name}: sampling is not regular")
    return df


def step_minutes(df: pd.DataFrame) -> float:
    """Sampling interval in minutes (60 for ETTh, 15 for ETTm)."""
    return float((df["date"].iloc[1] - df["date"].iloc[0]).total_seconds() / 60.0)


def load_magnitude(df: pd.DataFrame) -> np.ndarray:
    """Non-negative load proxy: sum of the absolute values of the six load features.

    The ETT load features are signed (up to 35 % of MULL is negative in the training split), so they are not
    loads in kVA. Their absolute sum was chosen over the signed sum and over the high-voltage pair on the
    training split only (correlation with OT, 1 to 12 h trailing means). It is a documented proxy.
    """
    return df[list(LOAD_COLS)].abs().sum(axis=1).to_numpy(dtype=float)


def split_slices(
    n_rows: int, steps_per_day: int, train_days: int = 360, val_days: int = 120, test_days: int = 120
) -> dict[str, slice]:
    """Consecutive, disjoint train / val / test slices. Defaults are the Informer convention (12/4/4 months).

    Rows after the test slice are not used, as in the Informer loader.
    """
    if min(train_days, val_days, test_days, steps_per_day) <= 0:
        raise ValueError("split sizes must be positive")
    train_end = train_days * steps_per_day
    val_end = train_end + val_days * steps_per_day
    test_end = val_end + test_days * steps_per_day
    if test_end > n_rows:
        raise ValueError(f"need {test_end} rows for this split, have {n_rows}")
    slices = {
        "train": slice(0, train_end),
        "val": slice(train_end, val_end),
        "test": slice(val_end, test_end),
    }
    assert slices["train"].stop <= slices["val"].start < slices["val"].stop <= slices["test"].start
    return slices


def ambient_basis(dates: pd.Series | pd.DatetimeIndex, include_annual: bool) -> np.ndarray:
    """Design matrix of the fitted ambient proxy: constant, daily harmonic, optional annual harmonic.

    A deterministic function of the timestamp, so it uses no measured temperature.
    """
    t = pd.DatetimeIndex(dates)
    hod = (t.hour + t.minute / 60.0) / 24.0
    cols = [np.ones(len(t)), np.cos(2 * np.pi * hod), np.sin(2 * np.pi * hod)]
    if include_annual:
        doy = (t.day_of_year - 1 + hod) / 365.25
        cols += [np.cos(2 * np.pi * doy), np.sin(2 * np.pi * doy)]
    return np.column_stack(cols)


def make_windows(
    values: np.ndarray, target_index: int, seq_len: int, pred_len: int, start: int, stop: int
) -> tuple[np.ndarray, np.ndarray]:
    """Sliding windows for a direct multi-step model (used by the deep baseline).

    Window k uses rows ``[s, s+seq_len)`` as input and the target column over
    ``[s+seq_len, s+seq_len+pred_len)``
    as output, for every ``s`` such that the whole output lies inside ``[start, stop)``.
    """
    last_start = stop - seq_len - pred_len
    if last_start < start:
        raise ValueError("slice too short for one window")
    starts = np.arange(start, last_start + 1)
    x = np.stack([values[s : s + seq_len] for s in starts])
    y = np.stack([values[s + seq_len : s + seq_len + pred_len, target_index] for s in starts])
    return x, y


# ---------------------------------------------------------------- physics


@dataclass(frozen=True)
class PhysParams:
    """Fitted top-oil parameters. ``rated_load`` is a scale of the load proxy, not kVA."""

    rated_load: float
    dtheta_or_k: float
    tau_o_min: float
    x_exp: float


def _rise_target(load: np.ndarray, base: ThermalParams, phys: PhysParams) -> np.ndarray:
    """Ultimate top-oil rise over ambient, IEC 60076-7 eq. (form of ``model.steady_state``)."""
    k = load / phys.rated_load
    r = base.r_loss_ratio
    return phys.dtheta_or_k * ((1.0 + k * k * r) / (1.0 + r)) ** phys.x_exp


def _decay(base: ThermalParams, phys: PhysParams, dt_min: float) -> tuple[float, int]:
    """Per-interval decay ``(1-c)**n`` and sub-step count, with the same sub-stepping as ``model.step``."""
    params = dataclasses.replace(base, tau_o_min=phys.tau_o_min)
    n, dt_sub = _substeps(dt_min, DEFAULT_SUBSTEP_MIN, params)
    c = dt_sub / (base.k11 * phys.tau_o_min)
    return (1.0 - c) ** n, n


def topoil_path(
    load: np.ndarray, ambient: np.ndarray, theta0: float, base: ThermalParams, phys: PhysParams, dt_min: float
) -> np.ndarray:
    """Free-run top-oil from ``theta0`` under the given load and ambient (no observations used).

    Closed form of ``n`` forward-Euler sub-steps with constant inputs, which is what ``model.step`` does:
    ``x <- (1-c)**n * x + (1-(1-c)**n) * (rise + ambient)``. Checked against ``model.simulate`` in the tests.
    """
    decay, _ = _decay(base, phys, dt_min)
    target = _rise_target(load, base, phys) + ambient
    out = np.empty(len(load))
    cur = float(theta0)
    tgt = target.tolist()
    for i, v in enumerate(tgt):
        cur = decay * cur + (1.0 - decay) * v
        out[i] = cur
    return out


def topoil_one_step(
    load: np.ndarray,
    ambient: np.ndarray,
    prev_top_oil: np.ndarray,
    base: ThermalParams,
    phys: PhysParams,
    dt_min: float,
) -> np.ndarray:
    """One-step-ahead top-oil from the observed previous value ``prev_top_oil[i]`` (vectorised over i)."""
    decay, _ = _decay(base, phys, dt_min)
    target = _rise_target(load, base, phys) + ambient
    return decay * np.asarray(prev_top_oil, dtype=float) + (1.0 - decay) * target


# ---------------------------------------------------------------- fit


def _sig(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-min(max(z, -30.0), 30.0)))


def _logit(q: float) -> float:
    q = min(max(q, 1e-9), 1.0 - 1e-9)
    return math.log(q / (1.0 - q))


def _log_bounded(lo: float, hi: float, z: float) -> float:
    """Value in (lo, hi) on a log scale, parametrised by the unconstrained z."""
    return math.exp(math.log(lo) + (math.log(hi) - math.log(lo)) * _sig(z))


def _unpack(theta: np.ndarray) -> tuple[PhysParams, np.ndarray]:
    z_s, z_dt, z_tau, z_x = (float(v) for v in theta[:4])
    phys = PhysParams(
        rated_load=_log_bounded(RATED_LO, RATED_HI, z_s),
        dtheta_or_k=_log_bounded(DTHETA_LO_K, DTHETA_HI_K, z_dt),
        tau_o_min=_log_bounded(TAU_LO_MIN, TAU_HI_MIN, z_tau),
        x_exp=X_LO + (X_HI - X_LO) * _sig(z_x),
    )
    return phys, np.asarray(theta[4:], dtype=float)


def _pack_initial(rated_load: float, dtheta: float, tau: float, x: float) -> np.ndarray:
    def inv(value: float, lo: float, hi: float) -> float:
        return _logit((math.log(value) - math.log(lo)) / (math.log(hi) - math.log(lo)))

    return np.array(
        [
            inv(rated_load, RATED_LO, RATED_HI),
            inv(dtheta, DTHETA_LO_K, DTHETA_HI_K),
            inv(tau, TAU_LO_MIN, TAU_HI_MIN),
            _logit((x - X_LO) / (X_HI - X_LO)),
        ]
    )


def _at_bounds(theta: np.ndarray, tol: float = 1e-3) -> tuple[str, ...]:
    """Names of physical parameters within ``tol`` of their bound (in the bounded unit interval)."""
    names = []
    for name, z in zip(PHYS_NAMES, theta[:4], strict=True):
        q = _sig(float(z))
        if q < tol or q > 1.0 - tol:
            names.append(name)
    return tuple(names)


def levenberg_marquardt(fun, p0: np.ndarray, max_iter: int = 200, tol: float = 1e-10):
    """Plain Levenberg-Marquardt with forward-difference Jacobian. Returns (p, cost, n_iter, converged)."""
    p = np.asarray(p0, dtype=float).copy()
    r = fun(p)
    cost = float(r @ r)
    lam = 1e-2
    converged = False
    it = 0
    while it < max_iter:
        it += 1
        jac = np.empty((r.size, p.size))
        for j in range(p.size):
            h = 1e-6 * max(1.0, abs(p[j]))
            pj = p.copy()
            pj[j] += h
            jac[:, j] = (fun(pj) - r) / h
        a = jac.T @ jac
        g = jac.T @ r
        diag = np.maximum(np.diag(a), 1e-12)
        accepted = False
        while lam < 1e12:
            try:
                step = np.linalg.solve(a + lam * np.diag(diag), -g)
            except np.linalg.LinAlgError:
                lam *= 10.0
                continue
            p_new = p + step
            r_new = fun(p_new)
            cost_new = float(r_new @ r_new) if np.all(np.isfinite(r_new)) else math.inf
            if cost_new < cost:
                rel = (cost - cost_new) / max(cost, 1e-300)
                p, r, cost = p_new, r_new, cost_new
                lam = max(lam / 3.0, 1e-9)
                accepted = True
                break
            lam *= 4.0
        if not accepted or rel < tol:
            converged = True
            break
    return p, cost, it, converged


@dataclass(frozen=True)
class FitResult:
    phys: PhysParams
    ambient_coef: np.ndarray
    include_annual: bool
    burn_steps: int
    rmse_fit_c: float
    jacobian_cond: float
    converged: bool
    n_iter: int
    start_costs: tuple[float, ...]
    r_loss_ratio: float  # held fixed at the profile value
    at_bounds: tuple[str, ...]  # physical parameters that ended within 0.1 % of a bound
    steps_per_day: int


def _residuals(theta, load, basis, ot, base, dt_min, burn):
    phys, coef = _unpack(theta)
    ambient = basis @ coef
    path = topoil_path(load, ambient, float(ot[0]), base, phys, dt_min)
    return (ot - path)[burn:]


def fit_top_oil(
    ot: np.ndarray,
    load: np.ndarray,
    dates: pd.Series,
    base: ThermalParams,
    dt_min: float,
    steps_per_day: int,
    burn_days: int = 2,
    tau_starts: Sequence[float] = (30.0, 150.0, 400.0),
    include_annual: bool | None = None,
) -> FitResult:
    """Fit the top-oil model to training data only (``ot``, ``load``, ``dates`` are the train slice).

    Free run from the first observed OT; the first ``burn_days`` of residuals are dropped so the initial
    condition does not drive the fit. Multi-start over ``tau_starts``; the lowest cost wins. The ambient
    proxy is the linear coefficient vector on :func:`ambient_basis`, fitted jointly.
    """
    ot = np.asarray(ot, dtype=float)
    load = np.asarray(load, dtype=float)
    dates = pd.DatetimeIndex(dates)
    if ot.shape != load.shape or ot.ndim != 1 or len(dates) != len(ot):
        raise ValueError("ot, load and dates must be 1-D arrays of the same length")
    if include_annual is None:
        include_annual = (dates[-1] - dates[0]).days >= ANNUAL_MIN_SPAN_DAYS
    basis = ambient_basis(dates, include_annual)
    burn = burn_days * steps_per_day
    if burn >= len(ot) - 1:
        raise ValueError("burn-in leaves no residuals")

    rated0 = float(np.median(load[load > 0])) if np.any(load > 0) else 1.0
    dtheta0, x0 = 15.0, 0.8
    rise0 = _rise_target(load, base, PhysParams(rated0, dtheta0, 180.0, x0))
    coef0 = np.linalg.lstsq(basis, ot - rise0, rcond=None)[0]

    best = None
    start_costs = []
    for tau0 in tau_starts:
        theta0 = np.concatenate([_pack_initial(rated0, dtheta0, tau0, x0), coef0])
        if theta0.size != 4 + basis.shape[1]:
            raise AssertionError("parameter vector size mismatch")

        def fun(th, _load=load, _basis=basis, _ot=ot):
            return _residuals(th, _load, _basis, _ot, base, dt_min, burn)

        p, cost, n_it, conv = levenberg_marquardt(fun, theta0)
        start_costs.append(cost)
        if best is None or cost < best[1]:
            best = (p, cost, n_it, conv, fun)
    p, cost, n_it, conv, fun = best

    jac = np.empty((len(ot) - burn, p.size))
    for j in range(p.size):
        h = 1e-6 * max(1.0, abs(p[j]))
        pj = p.copy()
        pj[j] += h
        jac[:, j] = (fun(pj) - fun(p)) / h
    phys, coef = _unpack(p)
    n_res = len(ot) - burn
    return FitResult(
        phys=phys,
        ambient_coef=coef,
        include_annual=bool(include_annual),
        burn_steps=burn,
        rmse_fit_c=math.sqrt(cost / n_res),
        jacobian_cond=float(np.linalg.cond(jac)),
        converged=bool(conv),
        n_iter=int(n_it),
        start_costs=tuple(float(c) for c in start_costs),
        r_loss_ratio=float(base.r_loss_ratio),
        at_bounds=_at_bounds(p),
        steps_per_day=steps_per_day,
    )


def ambient_proxy(fit: FitResult, dates: pd.Series) -> np.ndarray:
    """Fitted ambient proxy (degC) for the given timestamps."""
    return ambient_basis(dates, fit.include_annual) @ fit.ambient_coef


def run_free(
    fit: FitResult, load: np.ndarray, dates: pd.Series, theta0: float, base: ThermalParams, dt_min: float
):
    """Free run of a fitted model over a load series from ``theta0`` (no observed OT is used)."""
    return topoil_path(load, ambient_proxy(fit, dates), theta0, base, fit.phys, dt_min)


def run_one_step(
    fit: FitResult, load: np.ndarray, dates: pd.Series, prev_ot: np.ndarray, base, dt_min: float
):
    """One-step-ahead prediction from observed previous OT values."""
    return topoil_one_step(load, ambient_proxy(fit, dates), prev_ot, base, fit.phys, dt_min)


# ---------------------------------------------------------------- baselines and metrics


def metrics(y: np.ndarray, yhat: np.ndarray) -> dict[str, float]:
    err = np.asarray(yhat, dtype=float) - np.asarray(y, dtype=float)
    return {
        "mae": float(np.mean(np.abs(err))),
        "rmse": float(math.sqrt(np.mean(err * err))),
        "bias": float(np.mean(err)),
        "n": int(err.size),
    }


def baseline_persistence_free(train_ot: np.ndarray, n: int) -> np.ndarray:
    """Hold the last training OT constant (no test OT used)."""
    return np.full(n, float(train_ot[-1]))


def baseline_seasonal_naive_free(train_ot: np.ndarray, n: int, steps_per_day: int) -> np.ndarray:
    """Repeat the last training day (seasonal naive, 24 h season, applied recursively; no test OT used)."""
    last_day = np.asarray(train_ot[-steps_per_day:], dtype=float)
    return np.tile(last_day, math.ceil(n / steps_per_day))[:n]


def fit_linear(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Ordinary least squares with intercept (``x`` is 1-D or 2-D), fitted on training rows only."""
    return np.linalg.lstsq(np.column_stack([np.ones(len(x)), x]), y, rcond=None)[0]


def predict_linear(coef: np.ndarray, x: np.ndarray) -> np.ndarray:
    return np.column_stack([np.ones(len(x)), x]) @ coef
