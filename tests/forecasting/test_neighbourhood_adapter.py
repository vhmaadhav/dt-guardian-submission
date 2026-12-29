"""Tests for NeighbourhoodForecasterAdapter: fallback, ACI, causality, zeros, and ScenarioRun."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dtg.forecasting import neighbourhood as nb
from dtg.forecasting.base import Forecaster, QuantileForecast
from dtg.forecasting.neighbourhood_adapter import NeighbourhoodForecasterAdapter
from dtg.schema import STEP, TZ
from dtg.simulator.run import ScenarioRun


def _synthetic_df(
    days: int,
    start: str = "2024-04-12",
    tz: str | None = TZ,
    col: str = "bau_kva",
    seed: int = 0,
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=days * nb.DAY, freq=STEP, tz=tz)
    hour = (idx.hour + idx.minute / 60.0).to_numpy(dtype=float)
    shape = 60.0 + 45.0 * np.exp(-(((hour - 20.0) / 2.2) ** 2)) + 20.0 * np.exp(-(((hour - 8.0) / 1.5) ** 2))
    level = np.repeat(np.exp(np.cumsum(rng.normal(0.0, 0.05, days))), nb.DAY)
    noise = np.exp(rng.normal(0.0, 0.08, len(idx)))
    return pd.DataFrame({col: shape * level * noise}, index=idx)


def _assert_valid_forecast(
    fc: QuantileForecast,
    expected_len: int,
    expected_start: pd.Timestamp,
    allow_negative: bool = False,
) -> None:
    assert isinstance(fc, QuantileForecast)
    assert len(fc.index) == expected_len
    assert fc.index[0] == expected_start
    for q in (0.1, 0.5, 0.9):
        arr = fc.quantiles[q]
        assert arr.shape == (expected_len,)
        assert np.isfinite(arr).all()
    assert np.all(fc.p10 <= fc.p50)
    assert np.all(fc.p50 <= fc.p90)
    if not allow_negative:
        assert np.all(fc.p10 >= 0.0)


def test_short_history_fallback_and_before_history_are_finite():
    df = _synthetic_df(days=3)
    adapter: Forecaster = NeighbourhoodForecasterAdapter(fallback_spread_frac=0.15)
    adapter.fit(df)
    assert adapter._model is None

    # 2 days of history (< 15 days) -> causal same-clock persistence fallback.
    t0 = df.index[2 * nb.DAY]
    fc = adapter.predict(t0, 96, pd.DataFrame())
    _assert_valid_forecast(fc, 96, t0)
    expected_p50 = df["bau_kva"].iloc[nb.DAY : 2 * nb.DAY].to_numpy(dtype=float)
    np.testing.assert_allclose(fc.p50, expected_p50)
    np.testing.assert_allclose(fc.p10, 0.85 * expected_p50)
    np.testing.assert_allclose(fc.p90, 1.15 * expected_p50)

    # Predicting before any observed history returns finite zeros.
    early = df.index[0]
    fc_early = adapter.predict(early, 24, pd.DataFrame())
    _assert_valid_forecast(fc_early, 24, early)
    np.testing.assert_array_equal(fc_early.p50, 0.0)


def test_full_model_and_aci_path_over_twenty_days():
    df = _synthetic_df(days=24, col="load_kw")
    t0 = df.index[22 * nb.DAY]

    adapter_raw = NeighbourhoodForecasterAdapter(rounds=30, threads=1, use_aci=False)
    adapter_raw.fit(df)
    assert adapter_raw._model is not None
    fc_raw = adapter_raw.predict(t0, 96, pd.DataFrame())
    _assert_valid_forecast(fc_raw, 96, t0)

    adapter_aci = NeighbourhoodForecasterAdapter(rounds=30, threads=1, use_aci=True, aci_max_origins=6)
    adapter_aci.fit(df)
    assert adapter_aci._model is not None
    fc_aci = adapter_aci.predict(t0, 96, pd.DataFrame())
    _assert_valid_forecast(fc_aci, 96, t0)

    # ACI adjusts width around the same P50.
    np.testing.assert_allclose(fc_aci.p50, fc_raw.p50)

    # Horizons shorter and longer than 96 steps both preserve invariants.
    _assert_valid_forecast(adapter_aci.predict(t0, 16, pd.DataFrame()), 16, t0)
    _assert_valid_forecast(adapter_aci.predict(t0, 120, pd.DataFrame()), 120, t0)


def test_strict_causality_mutating_at_or_after_t0_is_bit_identical():
    df = _synthetic_df(days=24, col="y")
    t0 = df.index[20 * nb.DAY]

    # Fit with explicit cutoff <= t0 so refitting on mutated future data is also strictly causal.
    for use_aci in (False, True):
        adapter_a = NeighbourhoodForecasterAdapter(
            rounds=25, threads=1, use_aci=use_aci, fit_before=t0, aci_max_origins=6
        )
        adapter_a.fit(df)
        fc_a = adapter_a.predict(t0, 96, pd.DataFrame())

        # Mutate both at t0 and strictly after t0 via re-fit.
        df_mut = df.copy()
        df_mut.loc[df_mut.index >= t0, "y"] = 999999.0
        adapter_b = NeighbourhoodForecasterAdapter(
            rounds=25, threads=1, use_aci=use_aci, fit_before=t0, aci_max_origins=6
        )
        adapter_b.fit(df_mut)
        fc_b = adapter_b.predict(t0, 96, pd.DataFrame())

        for q in (0.1, 0.5, 0.9):
            np.testing.assert_array_equal(fc_a.quantiles[q], fc_b.quantiles[q])

        # Also mutate backing _history in-place at/after t0 (naive local timestamp).
        local_t0 = t0.tz_convert(TZ).tz_localize(None)
        adapter_a._history.loc[adapter_a._history.index >= local_t0] = -12345.0
        fc_c = adapter_a.predict(t0, 96, pd.DataFrame())
        for q in (0.1, 0.5, 0.9):
            np.testing.assert_array_equal(fc_a.quantiles[q], fc_c.quantiles[q])

    # Short-history fallback path is also strictly causal.
    short_df = _synthetic_df(days=3, col="kva")
    short_t0 = short_df.index[2 * nb.DAY]
    short_adapter = NeighbourhoodForecasterAdapter()
    short_adapter.fit(short_df)
    fc_short_a = short_adapter.predict(short_t0, 96, pd.DataFrame())
    short_local_t0 = short_t0.tz_convert(TZ).tz_localize(None)
    short_adapter._history.loc[short_adapter._history.index >= short_local_t0] = 77777.0
    fc_short_b = short_adapter.predict(short_t0, 96, pd.DataFrame())
    for q in (0.1, 0.5, 0.9):
        np.testing.assert_array_equal(fc_short_a.quantiles[q], fc_short_b.quantiles[q])


def test_zero_load_and_all_zero_outage_week_stay_finite():
    # Case 1: entire 20-day history is zero.
    idx = pd.date_range("2025-01-01", periods=20 * nb.DAY, freq=STEP, tz=TZ)
    zero_df = pd.DataFrame({"bau_kva": np.zeros(len(idx))}, index=idx)
    t0_zero = idx[18 * nb.DAY]
    for use_aci in (False, True):
        adapter = NeighbourhoodForecasterAdapter(rounds=20, threads=1, use_aci=use_aci)
        adapter.fit(zero_df)
        fc = adapter.predict(t0_zero, 96, pd.DataFrame())
        _assert_valid_forecast(fc, 96, t0_zero)
        np.testing.assert_array_equal(fc.p50, 0.0)

    # Case 2: normal load followed by a 7-day all-zero outage week before t0.
    outage_df = _synthetic_df(days=26, start="2025-01-01", col="bau_kva")
    t0_outage = outage_df.index[24 * nb.DAY]
    outage_df.iloc[17 * nb.DAY : 24 * nb.DAY, 0] = 0.0
    for use_aci in (False, True):
        adapter = NeighbourhoodForecasterAdapter(rounds=20, threads=1, use_aci=use_aci, fit_before=t0_outage)
        adapter.fit(outage_df)
        fc = adapter.predict(t0_outage, 96, pd.DataFrame())
        _assert_valid_forecast(fc, 96, t0_outage)
        np.testing.assert_array_equal(fc.p50, 0.0)


def test_timezone_handling_and_mismatch_errors():
    # UTC input converts returned forecast index to Asia/Kolkata while keeping instant alignment.
    df_utc = _synthetic_df(days=3, start="2025-05-01", tz="UTC", col="kw")
    adapter_utc = NeighbourhoodForecasterAdapter()
    adapter_utc.fit(df_utc)
    t0_utc = df_utc.index[2 * nb.DAY]
    fc_utc = adapter_utc.predict(t0_utc, 12, pd.DataFrame())
    assert str(fc_utc.index.tz) == TZ
    assert fc_utc.index[0] == t0_utc.tz_convert(TZ)
    _assert_valid_forecast(fc_utc, 12, t0_utc.tz_convert(TZ))

    # Naive input with naive t0 works cleanly.
    df_naive = _synthetic_df(days=3, start="2025-05-01", tz=None, col="kw")
    adapter_naive = NeighbourhoodForecasterAdapter()
    adapter_naive.fit(df_naive)
    t0_naive = df_naive.index[2 * nb.DAY]
    fc_naive = adapter_naive.predict(t0_naive, 12, pd.DataFrame())
    assert fc_naive.index.tz is None
    _assert_valid_forecast(fc_naive, 12, t0_naive)

    # Mismatched tz awareness raises ValueError.
    with pytest.raises(ValueError, match="tz-aware"):
        adapter_utc.predict(pd.Timestamp("2025-05-03 00:00"), 12, pd.DataFrame())
    with pytest.raises(ValueError, match="naive"):
        adapter_naive.predict(pd.Timestamp("2025-05-03 00:00", tz=TZ), 12, pd.DataFrame())

    # Predicting before fit raises RuntimeError.
    with pytest.raises(RuntimeError, match="fitted"):
        NeighbourhoodForecasterAdapter().predict(t0_utc, 12, pd.DataFrame())


def test_scenario_run_integration_full_and_fallback():
    repo = Path(__file__).resolve().parents[2]

    # Full NeighbourhoodForecaster + OnlineConformalBand path inside 1-day re_cloud_ramp.yaml.
    history_df = _synthetic_df(days=25, start="2024-04-12", tz=TZ, col="bau_kva", seed=3)
    adapter = NeighbourhoodForecasterAdapter(
        rounds=20, threads=1, use_aci=True, aci_max_origins=6, fit_before=pd.Timestamp("2024-05-07", tz=TZ)
    )
    adapter.fit(history_df)
    assert adapter._model is not None

    run = ScenarioRun(
        repo / "scenarios" / "re_cloud_ramp.yaml",
        forecaster_override=adapter,
        hide_future_outages=True,
    )
    for i in range(run.n_steps):
        ctx = run.begin_step(i)
        plan = run.plan_with(run.controller, ctx)
        run.apply(ctx, plan)
    result = run.finish(write=False)

    ts = result.timeseries
    assert len(ts) == 96
    assert np.isfinite(ts[["fc_p10_kva", "fc_p50_kva", "fc_p90_kva"]].to_numpy()).all()
    assert (ts["fc_p10_kva"] <= ts["fc_p50_kva"]).all()
    assert (ts["fc_p50_kva"] <= ts["fc_p90_kva"]).all()
    assert (ts["fc_p10_kva"] >= 0.0).all()

    # Short-history fallback path inside 1-day smoke.yaml.
    short_hist = _synthetic_df(days=2, start="2025-05-13", tz=TZ, col="bau_kva", seed=5)
    fallback_adapter = NeighbourhoodForecasterAdapter(use_aci=False)
    fallback_adapter.fit(short_hist)
    assert fallback_adapter._model is None

    smoke_run = ScenarioRun(
        repo / "scenarios" / "smoke.yaml",
        forecaster_override=fallback_adapter,
        hide_future_outages=True,
    )
    for i in range(smoke_run.n_steps):
        ctx = smoke_run.begin_step(i)
        plan = smoke_run.plan_with(smoke_run.controller, ctx)
        smoke_run.apply(ctx, plan)
    smoke_res = smoke_run.finish(write=False)
    smoke_ts = smoke_res.timeseries
    assert len(smoke_ts) == 96
    assert np.isfinite(smoke_ts[["fc_p10_kva", "fc_p50_kva", "fc_p90_kva"]].to_numpy()).all()
    assert (smoke_ts["fc_p10_kva"] <= smoke_ts["fc_p50_kva"]).all()
    assert (smoke_ts["fc_p50_kva"] <= smoke_ts["fc_p90_kva"]).all()
