"""Synthetic BAU histories, leakage-safe examples and forecast metrics (#34–37)."""

import numpy as np
import pandas as pd

from dtg.config import load_assumptions, value
from dtg.forecasting.features import chronological_split, origin_features
from dtg.forecasting.quantile_gbm import QuantileGBM, make_calibrator
from dtg.schema import STEP
from dtg.simulator.loads import generate_loads, net_kva
from dtg.simulator.renewable import pv_kw
from dtg.simulator.weather import ambient_forecast, load_weather, to_15min


def synthetic_history(cfg=None):
    """Both committed weather summers, SYNTHETIC loads; no field measurements."""
    cfg = load_assumptions() if cfg is None else cfg
    seed = int(value(cfg, "forecasting.seed"))
    weather = to_15min(load_weather())
    frames = []
    for year, block in weather.groupby(weather.index.year):
        ambient = block.temperature_c
        pv = pv_kw(block.shortwave_wm2, None, ambient, cfg=cfg)
        loads = generate_loads(block.index, ambient, cfg, seed + int(year))
        requests = np.zeros(len(block))
        for f in loads.flex_loads:
            if f.load_class == "ev_charger":
                requests += (block.index >= f.earliest) & (block.index < f.deadline)
        frames.append(
            pd.DataFrame(
                {
                    "kva": net_kva(loads, pv),
                    "ambient_c": ambient,
                    "ambient_fc_c": ambient_forecast(ambient, seed=seed + int(year), cfg=cfg),
                    "pv_fc_kw": pv,
                    "ev_request_count": requests,
                }
            )
        )
    return pd.concat(frames)


def examples(history, section, stride=24):
    """Build direct targets wholly within section, excluding gaps and first two days.

    History is available for lags, but origin_features masks all future observations.
    Split raw history before calling: no target can overlap a later split.
    """
    tables = []
    for pos in range(0, len(section), stride):
        future = section.iloc[pos : pos + 96]
        if len(future) != 96 or not ((future.index[1:] - future.index[:-1]) == STEP).all():
            continue
        t = future.index[0]
        if t - pd.Timedelta(days=2) not in history.index:
            continue
        x = origin_features(history, t, future)
        x["target_kva"] = future.kva.to_numpy()
        tables.append(x)
    if not tables:
        raise ValueError("not enough contiguous history for forecasting examples")
    return pd.concat(tables)


def metrics(actual, band):
    y = np.asarray(actual)
    b = np.asarray(band)
    errors = y[:, None] - b
    loss = np.maximum(np.array([0.1, 0.5, 0.9]) * errors, (np.array([0.1, 0.5, 0.9]) - 1) * errors)
    return {
        "coverage": float(((y >= b[:, 0]) & (y <= b[:, 2])).mean()),
        "mean_width_kva": float((b[:, 2] - b[:, 0]).mean()),
        "pinball": float(loss.mean()),
        "mae_kva": float(np.abs(y - b[:, 1]).mean()),
        "mape_pct": float((np.abs(y - b[:, 1]) / np.maximum(np.abs(y), 1e-6)).mean() * 100),
    }


def train_evaluate(cfg=None, *, aci_gamma=None):
    """Chronological holdout evaluation of the quantile GBM with rolling CQR.

    ``aci_gamma`` is opt-in (B5): when given, an adaptive conformal (ACI) calibrator with that step size
    is seeded on the same calibration rows and run through the same daily loop as CQR, and an extra
    ``quantile_gbm_aci`` row is reported. The default (None) returns exactly the existing outputs; the
    returned band is always the CQR band. ACI gives online-updated long-run coverage, not a guarantee
    for any finite window.
    """
    cfg = load_assumptions() if cfg is None else cfg
    history = synthetic_history(cfg)
    train, cal, test = chronological_split(
        history, value(cfg, "forecasting.train_fraction"), value(cfg, "forecasting.calibration_fraction")
    )
    stride = int(value(cfg, "forecasting.origin_stride"))
    training = examples(history, train, stride)
    calibration = examples(history, cal, 96)
    testing = examples(history, test, 96)
    model = QuantileGBM(history, cfg)
    model.fit(training)
    model.calibrate(calibration)
    raw = model.raw(testing.drop(columns="target_kva"))
    aci = None
    if aci_gamma is not None:
        cal_band = model.raw(calibration.drop(columns="target_kva"))
        aci = make_calibrator(cfg, aci_gamma).update(
            calibration.target_kva.to_numpy(), cal_band[:, 0], cal_band[:, 2]
        )
    # Rolling recalibration: daily forecast before observing that day's outcomes.
    calibrated, adaptive = [], []
    for pos in range(0, len(testing), 96):
        b = raw[pos : pos + 96]
        actual = testing.target_kva.iloc[pos : pos + 96].to_numpy()
        calibrated.append(model.calibrator.apply(b[:, 0], b[:, 1], b[:, 2]))
        model.calibrator.update(actual, b[:, 0], b[:, 2])
        if aci is not None:
            adaptive.append(aci.apply(b[:, 0], b[:, 1], b[:, 2]))
            aci.update(actual, b[:, 0], b[:, 2])
    band = np.vstack(calibrated)
    persistence = testing.lag_1_day.to_numpy()[:, None] * np.array([0.9, 1.0, 1.1])
    scores = {
        name: metrics(testing.target_kva, pred)
        for name, pred in [
            ("persistence", persistence),
            ("quantile_gbm_raw", raw),
            ("quantile_gbm_cqr", band),
        ]
    }
    if aci is not None:
        scores["quantile_gbm_aci"] = metrics(testing.target_kva, np.vstack(adaptive))
    details = {
        "synthetic": True,
        "train_start": str(train.index[0]),
        "train_end": str(train.index[-1]),
        "cal_start": str(cal.index[0]),
        "cal_end": str(cal.index[-1]),
        "test_start": str(test.index[0]),
        "test_end": str(test.index[-1]),
        "training_rows": len(training),
        "calibration_rows": len(calibration),
        "test_rows": len(testing),
    }
    if aci is not None:
        details["aci"] = {"gamma": aci.gamma, "final_alpha_t": aci.alpha_t, "updates": aci.n_updates}
    return scores, details, testing, band


def fitted_before(t0, cfg, *, fit_before=None):
    """Fit before the origin, optionally bounded by an earlier exclusive holdout cutoff.

    The cutoff is opt-in for tuning; ordinary headline fitting is unchanged. Naive
    cutoff dates mean midnight in the origin's timezone. Protected rows are removed
    from fitting, calibration and their feature history, not just from target rows.
    """
    cutoff = t0
    if fit_before is not None:
        cutoff = pd.Timestamp(fit_before)
        if cutoff.tzinfo is None:
            cutoff = cutoff.tz_localize(t0.tz)
        if pd.isna(cutoff) or cutoff > t0:
            raise ValueError("forecast fitting cutoff must be finite and no later than the origin")
    history = synthetic_history(cfg)
    if fit_before is not None:
        history = history.loc[history.index < cutoff]
    before = history.loc[history.index < cutoff]
    days = before.index.normalize().unique()
    if len(days) < 10:
        raise ValueError("quantile_gbm requires at least ten days of pre-scenario weather history")
    boundary = days[int(len(days) * 0.8)]
    model = QuantileGBM(history, cfg)
    model.fit(
        examples(history, before.loc[before.index < boundary], int(value(cfg, "forecasting.origin_stride")))
    )
    model.calibrate(examples(history, before.loc[before.index >= boundary], 96))
    return model
