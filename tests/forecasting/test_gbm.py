import time

import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions
from dtg.forecasting import evaluation
from dtg.forecasting.evaluation import examples, synthetic_history, train_evaluate
from dtg.forecasting.quantile_gbm import QuantileGBM
from dtg.schema import STEP, TZ


def test_holdout_skill_and_calibration():
    start = time.perf_counter()
    scores, details, _, band = train_evaluate()
    assert scores["quantile_gbm_raw"]["pinball"] < scores["persistence"]["pinball"]
    assert scores["quantile_gbm_cqr"]["pinball"] < scores["persistence"]["pinball"]
    assert abs(scores["quantile_gbm_cqr"]["coverage"] - 0.8) <= 0.03
    assert details["train_end"] < details["cal_start"] < details["test_start"]
    assert np.all(band[:, 0] <= band[:, 1]) and np.all(band[:, 1] <= band[:, 2])
    assert time.perf_counter() - start < 60


def test_deterministic_model_and_split_targets():
    cfg = load_assumptions()
    cfg["forecasting"]["num_boost_round"]["value"] = 10
    h = synthetic_history(cfg).iloc[: 96 * 10]
    training = examples(h, h.iloc[: 96 * 7], 96)
    assert training.index.max() < h.index[96 * 7]
    models = [QuantileGBM(h, cfg), QuantileGBM(h, cfg)]
    for m in models:
        m.fit(training)
    np.testing.assert_array_equal(models[0].raw(training), models[1].raw(training))
    with pytest.raises(ValueError):
        QuantileGBM().raw(training)


def test_headline_forecaster_fits_only_on_rows_before_the_scenario_window(monkeypatch):
    # The headline grid's DT Guardian cells use fitted_before(window start): fit and calibration rows (their
    # target times) must all lie before the window, and the 80/20 split of pre-window days must hold.
    t0 = pd.Timestamp("2024-06-07", tz=TZ)
    seen: list[tuple[str, pd.Timestamp]] = []
    real_fit, real_calibrate = QuantileGBM.fit, QuantileGBM.calibrate

    def fit(self, df):
        seen.append(("fit", df.index.max()))
        real_fit(self, df)

    def calibrate(self, table):
        seen.append(("calibrate", table.index.max()))
        return real_calibrate(self, table)

    monkeypatch.setattr(QuantileGBM, "fit", fit)
    monkeypatch.setattr(QuantileGBM, "calibrate", calibrate)
    model = evaluation.fitted_before(t0, load_assumptions())
    assert [name for name, _ in seen] == ["fit", "calibrate"]
    assert all(last < t0 for _, last in seen)
    assert model.calibrator is not None


def test_prediction_at_the_origin_ignores_history_from_the_origin_onwards():
    # The runner swaps in realised BAU history. A forecast at t0 may use only rows before t0.
    t0 = pd.Timestamp("2024-06-07", tz=TZ)
    cfg = load_assumptions()
    model = evaluation.fitted_before(t0, cfg)
    future = pd.date_range(t0, periods=96, freq=STEP)
    features = pd.DataFrame({"ambient_fc_c": 38.0, "pv_fc_kw": 10.0, "ev_request_count": 0.0}, index=future)
    history = synthetic_history(cfg)
    model.history = history
    original = model.predict(t0, 96, features).p50
    corrupted = history.copy()
    after = corrupted.index >= t0
    corrupted.loc[after, "kva"] = 0.0
    corrupted.loc[after, "ambient_c"] = 55.0
    model.history = corrupted
    np.testing.assert_array_equal(original, model.predict(t0, 96, features).p50)
