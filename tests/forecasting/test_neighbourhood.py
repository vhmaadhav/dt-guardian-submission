"""Neighbourhood load forecaster on made-up homes: no look-ahead, scale-free, better than simple rules."""

import numpy as np
import pandas as pd
import pytest

from dtg.forecasting import neighbourhood as nb


def homes(days=120, n=20, seed=0, size=1.0):
    rng = np.random.default_rng(seed)
    t = pd.date_range("2020-01-01", periods=days * 96, freq="15min")
    hour = (t.hour + t.minute / 60).to_numpy(float)
    shape = 0.2 + 0.3 * np.exp(-(((hour - 20) / 2) ** 2)) + 0.1 * np.exp(-(((hour - 8) / 1.5) ** 2))
    level = np.repeat(np.exp(np.cumsum(rng.normal(0, 0.08, days)) * 0.7), 96)
    noise = np.exp(rng.normal(0, 0.4, (len(t), n)))
    return pd.DataFrame(size * shape[:, None] * level[:, None] * noise, index=t)


def test_nothing_after_the_origin_is_read():
    s = nb.group_mean(homes(45))
    at = nb.origins(s)[[3, 20]]
    x, ref, scale = nb.table(s, at)
    for j, i in enumerate(at):
        kw = s.kw.copy()
        kw[i:] = 999.0
        x2, ref2, scale2 = nb.table(nb.Series(kw, s.start), at[[j]])
        np.testing.assert_allclose(x2[0], x[j])
        np.testing.assert_allclose(ref2[0], ref[j])
        np.testing.assert_allclose(scale2[0], scale[j])


def test_day_lags_point_at_the_same_time_of_day():
    s = nb.Series(np.arange(40 * 96, dtype=float) + 1, pd.Timestamp("2020-01-01"))
    at = nb.origins(s)[:1]
    x, _, scale = nb.table(s, at)
    np.testing.assert_allclose(x[0, :, nb.NAMES.index("day1")] * scale[0], nb.target(s, at)[0] - 96)
    np.testing.assert_allclose(x[0, :, nb.NAMES.index("day7")] * scale[0], nb.target(s, at)[0] - 7 * 96)


def test_origins_skip_days_with_silent_meters():
    h = homes(45)
    full = len(nb.origins(nb.group_mean(h)))
    h.iloc[30 * 96 : 31 * 96, :15] = np.nan  # only 5 of 20 homes left
    assert len(nb.origins(nb.group_mean(h))) < full


@pytest.fixture(scope="module")
def fitted():
    s = nb.group_mean(homes(150))
    at = nb.origins(s)
    return nb.NeighbourhoodForecaster(rounds=60, threads=2).fit([(s, at[at + nb.HORIZON <= 100 * 96])]), s, at


def test_it_beats_the_simple_rules_on_later_days(fitted):
    model, s, at = fitted
    late = at[at >= 100 * 96]
    y, p = nb.target(s, late), model.predict(s, late)
    ours = np.abs(p[..., 1] - y).mean()
    assert all(ours < np.abs(q - y).mean() for q in nb.simple(s, late).values())
    assert (np.diff(p, axis=2) >= 0).all()


def test_a_bigger_neighbourhood_gives_a_scaled_forecast(fitted):
    model, s, at = fitted
    big = nb.Series(s.kw * 7, s.start)
    np.testing.assert_allclose(model.predict(big, at[-3:]), 7 * model.predict(s, at[-3:]), rtol=1e-6)


def test_a_feeder_that_exports_solar_may_go_below_zero(fitted):
    model, s, at = fitted
    hour = np.arange(len(s.kw)) % 96
    solar = nb.Series(s.kw - 1.5 * np.exp(-(((hour - 50) / 8) ** 2)), s.start)
    p = model.predict(solar, at[-3:])
    assert np.isfinite(p).all() and p.min() < 0
    assert model.predict(s, at[-3:]).min() >= 0


def test_zero_mean_solar_export_feeder_stays_finite():
    # Post-Slovenia regression test: signed daily mean crossing zero must never produce inf/NaN.
    t = pd.date_range("2025-01-01", periods=60 * 96, freq="15min")
    hour = (t.hour + t.minute / 60).to_numpy(float)
    kw = 10.0 * np.cos(2 * np.pi * hour / 24)  # exact zero daily mean
    s = nb.Series(kw, t[0])
    at = nb.origins(s)
    model = nb.NeighbourhoodForecaster(rounds=20, threads=2).fit([(s, at[:20])])
    p = model.predict(s, at[20:25])
    assert np.isfinite(p).all()


def test_all_zero_seven_day_outage_stays_finite(fitted):
    model, s, _ = fitted
    # Normal history followed by a 7-day dead-meter outage (nonzero older week, zero recent week).
    kw = s.kw.copy()
    origin = nb.HISTORY + 2 * nb.DAY
    kw[origin - 7 * nb.DAY : origin] = 0.0
    outage = nb.Series(kw, s.start)
    at = np.array([origin])

    x, ref, scale = nb.table(outage, at)
    assert not np.isinf(x).any()
    non_trend = [i for i, n in enumerate(nb.NAMES) if n not in ("trend_1", "trend_3")]
    assert np.isfinite(x[..., non_trend]).all()
    assert np.isfinite(ref).all()
    assert np.isfinite(scale).all()
    assert scale[0, 0] == 0.0

    pred = model.predict(outage, at)
    assert np.isfinite(pred).all()
    np.testing.assert_allclose(pred, 0.0)

    rivals = nb.simple(outage, at)
    for vals in rivals.values():
        assert np.isfinite(vals).all()
        np.testing.assert_allclose(vals, 0.0)

    # Also verify a fully zero 15-day history and near-zero (< 1e-6) noise.
    zero_s = nb.Series(np.zeros(20 * nb.DAY), s.start)
    pred_z = model.predict(zero_s, np.array([nb.HISTORY]))
    assert np.isfinite(pred_z).all()
    np.testing.assert_allclose(pred_z, 0.0)
    for vals in nb.simple(zero_s, np.array([nb.HISTORY])).values():
        assert np.isfinite(vals).all()

    tiny_s = nb.Series(np.full(20 * nb.DAY, 1e-8), s.start)
    pred_t = model.predict(tiny_s, np.array([nb.HISTORY]))
    assert np.isfinite(pred_t).all()
    for vals in nb.simple(tiny_s, np.array([nb.HISTORY])).values():
        assert np.isfinite(vals).all()


def test_online_conformal_band_improves_coverage_causally():
    rng = np.random.default_rng(7)
    n = 300
    # True outcomes are shifted +1.5 above the raw 10-90% band [-0.5, +0.5], so raw coverage is poor.
    y = rng.normal(loc=1.5, scale=0.6, size=n)
    raw = np.tile(np.array([-0.5, 0.0, 0.5]), (n, 1))
    raw_cov = ((y >= raw[:, 0]) & (y <= raw[:, 2])).mean()
    assert raw_cov < 0.25

    cal = nb.OnlineConformalBand(alpha=0.20, gamma=0.05, window=100, min_offset=-5.0, max_offset=5.0)
    covered = np.empty(n, dtype=bool)
    for t in range(n):
        # Strictly causal: calibrate step t before updating with y[t].
        adj = cal.calibrate(raw[t])
        assert adj[0] <= adj[1] <= adj[2]
        covered[t] = adj[0] <= y[t] <= adj[2]
        cal.update(raw[t], y[t])

    late_cov = covered[50:].mean()
    assert 0.70 <= late_cov <= 0.90
    assert late_cov > raw_cov + 0.50

    # Verify causality: changing future y[t+1:] cannot affect step t calibration.
    cal_a = nb.OnlineConformalBand(alpha=0.20, gamma=0.05, window=50)
    cal_b = nb.OnlineConformalBand(alpha=0.20, gamma=0.05, window=50)
    for t in range(10):
        np.testing.assert_allclose(cal_a.calibrate(raw[t]), cal_b.calibrate(raw[t]))
        cal_a.update(raw[t], y[t])
        cal_b.update(raw[t], y[t])
    np.testing.assert_allclose(cal_a.calibrate(raw[10]), cal_b.calibrate(raw[10]))
    cal_a.update(raw[10], 100.0)
    cal_b.update(raw[10], 50.0)
    assert cal_a.offset() != cal_b.offset()

    # Non-finite forecasts stay non-finite through calibrate() (fail-closed) and do not poison update().
    before = cal.offset()
    bad_q = np.array([np.nan, 0.0, 1.0])
    assert np.isnan(cal.calibrate(bad_q)[0])
    assert cal.update(bad_q, np.array(1.0)) == before
    assert cal.update(raw[0], np.array(np.inf)) == before


@pytest.mark.filterwarnings("error:Mean of empty slice:RuntimeWarning")
def test_recent_outage_preserves_missing_features_without_warning():
    origin = nb.HISTORY
    load = np.ones(origin + nb.DAY)
    load[origin - 12 : origin] = np.nan
    series = nb.Series(load, pd.Timestamp("2025-04-01"))
    x, reference, _ = nb.table(series, np.array([origin, origin + 12]))
    for name in ("last_hour", "last_3h", "gap_hour", "gap_3h", "gap_2h", "slope"):
        feature = x[:, :, nb.NAMES.index(name)]
        assert np.isnan(feature[0]).all()  # Missing input is distinct from measured zero load.
        assert np.isfinite(feature[1]).all()
    np.testing.assert_allclose(reference, 1)
    np.testing.assert_allclose(x[0, :, nb.NAMES.index("gap_6h")], 0)
