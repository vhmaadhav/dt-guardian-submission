import numpy as np
import pandas as pd
import pytest

from dtg.forecasting.conformal import ConformalCalibrator
from dtg.forecasting.features import chronological_split, origin_features


def test_future_load_mutation_cannot_leak_into_features():
    index = pd.date_range("2024-05-01", periods=96 * 5, freq="15min", tz="Asia/Kolkata")
    history = pd.DataFrame({"kva": np.arange(len(index)), "ambient_c": 30.0}, index=index)
    t0 = index[96 * 3]
    future = pd.DataFrame(
        {"ambient_fc_c": 31.0, "pv_fc_kw": 2.0, "ev_request_count": 4.0}, index=index[96 * 3 :]
    )
    before = origin_features(history, t0, future)
    history.loc[t0:, ["kva", "ambient_c"]] = 1e9
    after = origin_features(history, t0, future)
    pd.testing.assert_frame_equal(before, after)
    assert before.lag_1_day.iloc[96:].isna().all()
    assert before.lag_1_step.iloc[0] == 287
    assert before.lag_1_day.iloc[0] == 192


def test_chronological_split_keeps_days_together():
    index = pd.date_range("2024-05-01", periods=96 * 10, freq="15min", tz="Asia/Kolkata")
    parts = chronological_split(pd.DataFrame({"kva": 1.0}, index=index))
    assert [len(x) for x in parts] == [576, 192, 192]
    assert parts[0].index[-1] < parts[1].index[0] < parts[2].index[0]
    with pytest.raises(ValueError):
        chronological_split(parts[0].iloc[::-1])


def test_cqr_finite_sample_rank_and_rolling_eviction():
    c = ConformalCalibrator(alpha=0.2, window=10)
    c.update(np.arange(10), np.zeros(10), np.zeros(10))
    assert c.correction == 8  # ceil(11*.8)=9, ninth ordered score
    c.update(np.ones(10), np.zeros(10), np.zeros(10))
    assert c.correction == 1
    band = c.apply([0], [0], [0])
    np.testing.assert_array_equal(band, [[0, 0, 1]])
    with pytest.raises(ValueError):
        ConformalCalibrator().apply([0], [1], [2])


def test_cqr_negative_correction_preserves_order():
    c = ConformalCalibrator().update(np.ones(100), np.zeros(100), np.full(100, 2.0))
    assert c.correction == -1
    np.testing.assert_array_equal(c.apply([0], [1], [2]), [[1, 1, 1]])
