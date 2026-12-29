"""Protect tuning holdouts without real fits or simulator runs."""

import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions
from dtg.forecasting import evaluation as E
from dtg.schema import STEP, TZ


def test_explicit_fit_cutoff_excludes_all_protected_targets_and_features(monkeypatch):
    index = pd.date_range("2024-05-01", periods=40 * 96, freq=STEP, tz=TZ)
    data = pd.DataFrame({"kva": np.arange(len(index), dtype=float), "ambient_c": 35.0}, index=index)
    cutoff = pd.Timestamp("2024-05-28", tz=TZ)
    seen = []

    class RecordingModel:
        def __init__(self, history, cfg):
            seen.append(("history", history.index.max()))

        def fit(self, frame):
            seen.append(("fit", frame.index.max()))

        def calibrate(self, frame):
            seen.append(("calibrate", frame.index.max()))

    monkeypatch.setattr(E, "synthetic_history", lambda cfg: data)
    monkeypatch.setattr(E, "QuantileGBM", RecordingModel)
    monkeypatch.setattr(E, "examples", lambda history, section, stride: section)
    E.fitted_before(pd.Timestamp("2025-06-12", tz=TZ), load_assumptions(), fit_before=cutoff)
    assert [name for name, _ in seen] == ["history", "fit", "calibrate"]
    assert all(last < cutoff for _, last in seen)


def test_fit_cutoff_cannot_be_after_the_prediction_origin(monkeypatch):
    monkeypatch.setattr(E, "synthetic_history", lambda cfg: pytest.fail("must reject before loading data"))
    with pytest.raises(ValueError, match="cutoff"):
        E.fitted_before(pd.Timestamp("2024-05-28", tz=TZ), load_assumptions(), fit_before="2024-05-29")
