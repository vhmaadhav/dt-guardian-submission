"""Tests for outage-risk prediction and sealed voltage loading."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from dtg.forecasting import outage_risk as risk
from dtg.forecasting.up_meters import load_voltage


def test_mathura_voltage_is_sealed(tmp_path):
    with pytest.raises(PermissionError, match="sealed"):
        load_voltage("Mathura", root=tmp_path)


def test_load_voltage_rejects_off_grid_timestamps(tmp_path):
    csv = tmp_path / "SM Cleaned Data BR2019.csv"
    t = pd.date_range("2019-07-01 00:01:00", periods=20, freq="4min")
    df = pd.DataFrame({"x_Timestamp": t, "z_Avg Voltage (Volt)": 230.0, "meter": "M1"})
    df.to_csv(csv, index=False)
    with pytest.raises(ValueError, match="off 3-minute grid"):
        load_voltage("Bareilly", root=tmp_path)


def test_table_never_reads_future_steps():
    rng = np.random.default_rng(0)
    out = (rng.random(40 * risk.DAY) < 0.1).astype(float)
    start = pd.Timestamp("2020-01-01")
    at = risk.origins(out, start)[[2, 10]]
    x = risk.table(out, start, at)
    for j, a in enumerate(at):
        mut = out.copy()
        mut[a:] = 1.0 - mut[a:]
        x2 = risk.table(mut, start, at[[j]])
        np.testing.assert_allclose(x2[0], x[j], equal_nan=True)


def test_auc_handles_single_class_and_empty():
    assert np.isnan(risk.auc(np.array([]), np.array([])))
    assert np.isnan(risk.auc(np.zeros((4, 96)), np.full((4, 96), 0.2)))
    assert np.isnan(risk.auc(np.ones((4, 96)), np.full((4, 96), 0.2)))


def test_block_bootstrap_ci_is_deterministic_and_signs_shift():
    when = pd.date_range("2020-01-01", periods=120, freq="6h")
    diff = np.full(len(when), -0.02) + np.random.default_rng(1).normal(0, 0.002, len(when))
    r1 = risk.block_bootstrap_ci(diff, when, draws=500, seed=0)
    r2 = risk.block_bootstrap_ci(diff, when, draws=500, seed=0)
    assert r1 == r2
    assert r1[2] < 0.0


def test_outage_risk_beats_flat_average_on_scheduled_cuts():
    rng = np.random.default_rng(7)
    n = 90 * risk.DAY
    out = np.zeros(n, dtype=float)
    # Scheduled morning cut window (08:00-10:00) on ~70% of days
    for d in range(90):
        if rng.random() < 0.7:
            out[d * risk.DAY + 32 : d * risk.DAY + 40] = 1.0
    start = pd.Timestamp("2020-01-01")
    at = risk.origins(out, start)
    x = risk.table(out, start, at)
    y = risk.truth(out, at)
    split = len(at) // 2
    model = risk.OutageRisk(rounds=40, threads=2).fit(x[:split], y[:split])
    p = model.predict(x[split:])
    b_ours = ((p - y[split:]) ** 2).mean()
    b_avg = ((y[:split].mean() - y[split:]) ** 2).mean()
    assert b_ours < b_avg
    assert risk.auc(y[split:], p) > 0.8
