import numpy as np
import pandas as pd
import pytest

from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP, TZ

INDEX = pd.date_range("2026-10-21 18:00", periods=4, freq=STEP, tz=TZ)


def _quantiles(p10=None, p50=None, p90=None) -> dict[float, np.ndarray]:
    return {
        0.1: np.array([1.0, 2.0, 3.0, 4.0]) if p10 is None else p10,
        0.5: np.array([2.0, 3.0, 4.0, 5.0]) if p50 is None else p50,
        0.9: np.array([3.0, 4.0, 5.0, 6.0]) if p90 is None else p90,
    }


def test_valid_forecast_exposes_quantiles_and_width():
    fc = QuantileForecast(index=INDEX, quantiles=_quantiles())
    np.testing.assert_array_equal(fc.p10, [1.0, 2.0, 3.0, 4.0])
    np.testing.assert_array_equal(fc.p50, [2.0, 3.0, 4.0, 5.0])
    np.testing.assert_array_equal(fc.p90, [3.0, 4.0, 5.0, 6.0])
    np.testing.assert_array_equal(fc.width(), [2.0, 2.0, 2.0, 2.0])


def test_equal_quantiles_are_allowed():
    same = np.ones(4)
    QuantileForecast(index=INDEX, quantiles=_quantiles(p10=same, p50=same, p90=same))


def test_p10_above_p50_raises():
    with pytest.raises(ValueError, match="exceeds"):
        QuantileForecast(index=INDEX, quantiles=_quantiles(p10=np.array([2.5, 2.0, 3.0, 4.0])))


def test_p50_above_p90_raises():
    with pytest.raises(ValueError, match="exceeds"):
        QuantileForecast(index=INDEX, quantiles=_quantiles(p90=np.array([3.0, 4.0, 3.5, 6.0])))


def test_missing_p90_raises():
    quantiles = _quantiles()
    del quantiles[0.9]
    with pytest.raises(ValueError, match="missing"):
        QuantileForecast(index=INDEX, quantiles=quantiles)


def test_length_mismatch_raises():
    with pytest.raises(ValueError, match="expected 4"):
        QuantileForecast(index=INDEX, quantiles=_quantiles(p10=np.ones(3)))


def test_planning_quantile_interpolates_without_changing_forecast_knots():
    fc = QuantileForecast(index=INDEX, quantiles=_quantiles())
    for q, array in fc.quantiles.items():
        assert fc.at(q) is array  # default plans retain their exact original arrays
    np.testing.assert_allclose(fc.at(0.7), (fc.p50 + fc.p90) / 2)
    np.testing.assert_allclose(fc.at(0.3), (fc.p10 + fc.p50) / 2)
    np.testing.assert_allclose(fc.at(0.658422), fc.p50 + 0.396055 * (fc.p90 - fc.p50))


@pytest.mark.parametrize("level", [0.05, 0.95, float("nan"), float("inf")])
def test_planning_quantile_refuses_unmodelled_tails(level):
    fc = QuantileForecast(index=INDEX, quantiles=_quantiles())
    with pytest.raises(ValueError, match="quantile"):
        fc.at(level)
