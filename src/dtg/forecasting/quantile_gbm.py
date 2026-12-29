"""Deterministic pooled direct multi-horizon LightGBM quantile model (#35).

A single model per quantile shares statistical strength across horizon steps;
lead time is a feature. No recursive use of predicted loads or future actuals.
"""

import numpy as np
import pandas as pd

from dtg.config import load_assumptions, value
from dtg.forecasting.base import QuantileForecast
from dtg.forecasting.conformal import AdaptiveConformalCalibrator, ConformalCalibrator
from dtg.forecasting.features import origin_features
from dtg.schema import STEP

DEFAULT_LEVELS = (0.1, 0.5, 0.9)


def make_calibrator(cfg, aci_gamma=None):
    """Rolling CQR calibrator from config; opt-in ACI wrapper when ``aci_gamma`` is given (B5).

    The default (``aci_gamma=None``) is the fixed-level CQR the pipeline has always used.
    """
    alpha = value(cfg, "forecasting.interval_alpha")
    window = int(value(cfg, "forecasting.calibration_window_steps"))
    if aci_gamma is None:
        return ConformalCalibrator(alpha, window)
    return AdaptiveConformalCalibrator(alpha, window, gamma=aci_gamma)


class QuantileGBM:
    """One LightGBM quantile regression per level. The dispatcher uses the default P10/P50/P90 levels.

    ``levels`` and ``num_boost_round`` are optional so that the GEFCom2014 benchmark (#117) can train the same
    class on 99 levels. ``calibrate`` and ``predict`` are defined only for the default three levels.
    ``aci_gamma`` (default None = fixed-level CQR) opts in to the adaptive conformal wrapper.
    """

    name = "quantile_gbm"

    def __init__(self, history=None, cfg=None, levels=DEFAULT_LEVELS, num_boost_round=None, aci_gamma=None):
        self.cfg = load_assumptions() if cfg is None else cfg
        self.history = history
        self.levels = tuple(float(q) for q in levels)
        if (
            not self.levels
            or any(not 0 < q < 1 for q in self.levels)
            or list(self.levels) != sorted(set(self.levels))
        ):
            raise ValueError(f"levels must be strictly increasing values in (0, 1), got {levels}")
        self.num_boost_round = num_boost_round
        self.models = {}
        self.calibrator = None
        self.aci_gamma = aci_gamma

    def fit(self, df):
        """Training table: origin-safe feature columns plus target_kva."""
        import lightgbm as lgb

        features = df.drop(columns="target_kva")
        self.columns = list(features)
        rounds = self.num_boost_round
        if rounds is None:
            rounds = int(value(self.cfg, "forecasting.num_boost_round"))
        self.models = {}
        for q in self.levels:
            self.models[q] = lgb.train(
                {
                    "objective": "quantile",
                    "alpha": q,
                    "verbosity": -1,
                    "learning_rate": value(self.cfg, "forecasting.learning_rate"),
                    "num_leaves": value(self.cfg, "forecasting.num_leaves"),
                    "seed": value(self.cfg, "forecasting.seed"),
                    "deterministic": True,
                    "num_threads": 1,
                    "force_col_wise": True,
                },
                lgb.Dataset(features, label=df.target_kva),
                num_boost_round=rounds,
            )
        return self

    def raw(self, features):
        if not self.models:
            raise ValueError("fit quantile_gbm before prediction")
        values = np.column_stack(
            [self.models[q].predict(features[self.columns], num_threads=1) for q in self.levels]
        )
        # Rearrangement prevents quantile crossing without using outcomes.
        return np.maximum(0.0, np.sort(values, axis=1))

    def _require_default_levels(self):
        if self.levels != DEFAULT_LEVELS:
            raise ValueError("calibrate and predict are defined for the P10/P50/P90 levels only")

    def calibrate(self, table):
        self._require_default_levels()
        band = self.raw(table.drop(columns="target_kva"))
        self.calibrator = make_calibrator(self.cfg, self.aci_gamma)
        self.calibrator.update(table.target_kva.to_numpy(), band[:, 0], band[:, 2])
        return self

    def predict(self, t0, horizon_steps, features):
        self._require_default_levels()
        index = pd.date_range(t0, periods=horizon_steps, freq=STEP)
        if not features.index.equals(index):
            raise ValueError("future covariates must cover the requested horizon exactly")
        x = origin_features(self.history, t0, features)
        band = self.raw(x)
        if self.calibrator is not None:
            band = self.calibrator.apply(band[:, 0], band[:, 1], band[:, 2])
        return QuantileForecast(index, {q: band[:, i] for i, q in enumerate((0.1, 0.5, 0.9))})
