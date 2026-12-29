"""Fail-closed scoring guards in scripts/up_test.py."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest


def _load_up_test():
    path = Path(__file__).resolve().parents[2] / "scripts" / "up_test.py"
    spec = importlib.util.spec_from_file_location("up_test", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _synthetic_fixture():
    rng = np.random.default_rng(42)
    n_days, h = 20, 96
    y = rng.normal(loc=10.0, scale=1.0, size=(n_days, h))
    # "ours": low error (~0.1), band covers ~80% of points (z_0.90 * 0.1 = 0.128).
    ours_mid = y + rng.normal(0.0, 0.1, size=(n_days, h))
    ours = np.stack([ours_mid - 0.128, ours_mid, ours_mid + 0.128], axis=2)
    # "rival": much worse error (~2.0).
    rival_mid = y + 2.0
    rival = np.stack([rival_mid - 1.0, rival_mid, rival_mid + 1.0], axis=2)
    rules = {"same time yesterday": y + 1.5}
    name = np.array(["StationA"] * (n_days // 2) + ["StationB"] * (n_days - n_days // 2))
    day = pd.date_range("2025-04-01", periods=n_days, freq="D").to_numpy()
    return y, {"ours": ours, "rival": rival}, rules, name, day


def test_finite_forecasts_score_normally():
    up_test = _load_up_test()
    y, q, rules, name, day = _synthetic_fixture()
    res = up_test.score_forecasts("synthetic", y, q, rules, name, day, rival_names=["rival"])

    assert res["finite"] == {"ours": True, "rival": True, "same time yesterday": True}
    assert res["non_finite_count"] == {"ours": 0, "rival": 0, "same time yesterday": 0}
    assert res["verdict"]["rival"] == "more accurate"
    assert res["verdict"]["same time yesterday"] == "more accurate"
    assert res["verdict"]["honest band"] is True
    assert res["error_percent"]["ours"] is not None
    assert res["band_holds"]["ours"] is not None
    # Strictly valid JSON with no NaN/Infinity tokens.
    json.dumps(res, allow_nan=False)


@pytest.mark.parametrize("bad_val,channel", [(np.nan, 1), (np.inf, 1), (-np.inf, 1), (np.nan, 0)])
def test_non_finite_ours_fails_closed(bad_val, channel):
    up_test = _load_up_test()
    y, q, rules, name, day = _synthetic_fixture()
    q["ours"][3, 10, channel] = bad_val

    res = up_test.score_forecasts("synthetic", y, q, rules, name, day, rival_names=["rival"])

    assert res["finite"]["ours"] is False
    assert res["non_finite_count"]["ours"] > 0
    assert res["error_percent"]["ours"] is None
    assert res["band_holds"]["ours"] is None
    assert res["by_place"]["StationA"]["ours"] is None
    assert res["verdict"]["honest band"] is False
    for arm in ("rival", "same time yesterday"):
        assert res["verdict"][arm] == "invalid (non-finite)"
        assert res["verdict"][arm] not in {"more accurate", "as accurate"}
        assert res["ours_minus"][arm] is None
    json.dumps(res, allow_nan=False)


def test_non_finite_rival_fails_closed_for_that_rival():
    up_test = _load_up_test()
    y, q, rules, name, day = _synthetic_fixture()
    q["rival"][0, 0, 1] = np.nan

    res = up_test.score_forecasts("synthetic", y, q, rules, name, day, rival_names=["rival"])

    assert res["finite"]["ours"] is True
    assert res["finite"]["rival"] is False
    assert res["non_finite_count"]["rival"] > 0
    assert res["error_percent"]["rival"] is None
    assert res["verdict"]["rival"] == "invalid (non-finite)"
    assert res["ours_minus"]["rival"] is None
    assert res["verdict"]["same time yesterday"] == "more accurate"
    assert res["verdict"]["honest band"] is True
    json.dumps(res, allow_nan=False)


def test_interval_rejects_non_finite_diff():
    up_test = _load_up_test()
    day = pd.date_range("2025-04-01", periods=5, freq="D").to_numpy()
    low, high = up_test.interval(np.array([1.0, np.nan, -1.0, 0.5, 0.2]), day)
    assert np.isnan(low) and np.isnan(high)
    low, high = up_test.interval(np.array([1.0, np.inf, -1.0, 0.5, 0.2]), day)
    assert np.isnan(low) and np.isnan(high)
