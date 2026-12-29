"""Adaptive conformal inference (B5) on top of rolling CQR. All series here are SYNTHETIC."""

import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions
from dtg.forecasting import evaluation
from dtg.forecasting.conformal import AdaptiveConformalCalibrator, ConformalCalibrator
from dtg.forecasting.quantile_gbm import QuantileGBM, make_calibrator


def seeded(alpha=0.2, window=10, gamma=0.05, alpha_init=None):
    # Synthetic scores 0..9 (actual 0..9 against a zero-width band at 0).
    c = AdaptiveConformalCalibrator(alpha, window, gamma=gamma, alpha_init=alpha_init)
    return c.update(np.arange(10.0), np.zeros(10), np.zeros(10))


def test_alpha_update_hand_computed_sequence():
    c = seeded()
    assert c.alpha_t == 0.2 and c.n_updates == 0  # seeding batch issued nothing, so no step
    assert c.correction == 8  # ceil(11 * 0.8) = 9th of 0..9, same as CQR
    # err=1 (score 9 > 8): 0.2 + 0.05 * (0.2 - 1) = 0.16
    c.update([9.0], [0.0], [0.0])
    assert c.alpha_t == pytest.approx(0.16)
    # scores now 1..9, 9; rank ceil(11 * 0.84) = 10 -> 9. err=0 (score 3 <= 9): 0.16 + 0.05 * 0.2 = 0.17
    assert c.correction == 9
    c.update([3.0], [0.0], [0.0])
    assert c.alpha_t == pytest.approx(0.17)
    # scores 2..9, 9, 3 sorted [2,3,3,4,5,6,7,8,9,9]; rank ceil(11 * 0.83) = 10 -> 9. err=0 -> 0.18
    assert c.correction == 9
    c.update([9.0], [0.0], [0.0])
    assert c.alpha_t == pytest.approx(0.18)
    # scores [3,3,4,5,6,7,8,9,9,9]; rank ceil(11 * 0.82) = 10 -> 9. Negative-side miss: actual -12 below
    # lower=0 by 12 > 9 -> err=1 -> 0.18 - 0.04 = 0.14
    c.update([-12.0], [0.0], [0.0])
    assert c.alpha_t == pytest.approx(0.14)
    assert (c.n_updates, c.n_errors, c.mean_error) == (4, 2, 0.5)


def test_edge_cases():
    assert seeded(alpha_init=0.0).correction == 9  # alpha_t <= 0: largest stored score
    assert seeded(alpha_init=-0.3).correction == 9
    assert seeded(alpha_init=1e-6).correction == 9  # rank above n clamps to n (CQR would raise)
    assert seeded(alpha_init=1.0).correction == 0.0  # alpha_t >= 1: raw band, zero correction
    assert seeded(alpha_init=1.7).correction == 0.0
    assert seeded(alpha_init=0.95).correction == 0  # ceil(11 * 0.05) = 1st score
    with pytest.raises(ValueError):
        AdaptiveConformalCalibrator().apply([0], [1], [2])  # nothing observed yet
    for bad in ({"gamma": -0.1}, {"gamma": np.nan}, {"alpha_init": np.inf}, {"alpha": 1.0}):
        with pytest.raises(ValueError):
            AdaptiveConformalCalibrator(**bad)
    with pytest.raises(ValueError):
        seeded().update([1.0], [2.0], [0.0])  # unordered interval
    # The edge corrections go through the same nonnegative, median-preserving apply as CQR.
    np.testing.assert_array_equal(seeded(alpha_init=-1).apply([5], [6], [7]), [[0, 6, 16]])


def test_gamma_zero_reproduces_cqr():
    rng = np.random.default_rng(0)  # synthetic
    y, lo, hi = rng.normal(size=300), np.full(300, -1.0), np.full(300, 1.0)
    cqr, aci = ConformalCalibrator(0.2, 100), AdaptiveConformalCalibrator(0.2, 100, gamma=0.0)
    for day in range(0, 300, 30):
        if cqr.scores:
            np.testing.assert_array_equal(
                aci.apply(lo[:3], 0 * lo[:3], hi[:3]), cqr.apply(lo[:3], 0 * lo[:3], hi[:3])
            )
        cqr.update(y[day : day + 30], lo[day : day + 30], hi[day : day + 30])
        aci.update(y[day : day + 30], lo[day : day + 30], hi[day : day + 30])
    assert aci.alpha_t == 0.2


def test_no_look_ahead():
    rng = np.random.default_rng(1)  # synthetic
    days = rng.normal(size=(6, 24))
    zeros = np.zeros(24)

    def issued(series):
        c = AdaptiveConformalCalibrator(0.2, 200, gamma=0.05).update(series[0], zeros - 1, zeros + 1)
        out = []
        for day in series[1:]:
            out.append(c.correction)
            c.update(day, zeros - 1, zeros + 1)
        return out

    future = days.copy()
    future[4:] *= 50  # mutate only the outcomes of days 4 and 5
    a, b = issued(days), issued(future)
    assert a[:4] == b[:4]  # corrections issued before day 4's outcomes are unaffected
    assert a[4] != b[4]

    # Within a batch every outcome is judged against the correction issued for the whole batch.
    c = AdaptiveConformalCalibrator(0.2, 200, gamma=0.05).update(days[0], zeros - 1, zeros + 1)
    issued_now, before = c.correction, c.alpha_t
    batch = np.r_[np.full(12, 100.0), np.zeros(12)]  # 12 large misses, then 12 hits
    c.update(batch, zeros - 1, zeros + 1)
    scores = np.maximum(-1 - batch, batch - 1)
    errs = (scores > issued_now).astype(int)
    assert c.n_errors == errs.sum() == 12
    assert c.alpha_t == pytest.approx(before + 0.05 * (0.2 - errs).sum())


def shift_series(n_seed=400, n_test=2000, shift_at=400, seed=7):
    """SYNTHETIC: a fixed 80% normal band [-1.2816, 1.2816]; outcome noise scale steps 1 -> 2.5."""
    rng = np.random.default_rng(seed)
    scale = np.r_[np.ones(n_seed + shift_at), np.full(n_test - shift_at, 2.5)]
    y = rng.normal(size=n_seed + n_test) * scale
    q = 1.2815515655446004
    return y, np.full_like(y, -q), np.full_like(y, q)


def run_online(cal, y, lo, hi, n_seed):
    cal.update(y[:n_seed], lo[:n_seed], hi[:n_seed])
    covered, alphas = [], []
    for t in range(n_seed, len(y)):
        c = cal.correction
        covered.append(lo[t] - c <= y[t] <= hi[t] + c)
        cal.update(y[t : t + 1], lo[t : t + 1], hi[t : t + 1])
        alphas.append(getattr(cal, "alpha_t", np.nan))
    return np.array(covered), np.array(alphas)


def test_aci_long_run_coverage_beats_fixed_cqr_under_shift():
    y, lo, hi = shift_series()
    window = 2000  # long window, like the pipeline's 30-day window, so fixed CQR adapts slowly
    cqr_cov, _ = run_online(ConformalCalibrator(0.2, window), y, lo, hi, 400)
    aci_cov, _ = run_online(AdaptiveConformalCalibrator(0.2, window, gamma=0.005), y, lo, hi, 400)
    assert abs(aci_cov.mean() - 0.8) < abs(cqr_cov.mean() - 0.8)
    assert abs(aci_cov.mean() - 0.8) <= 0.03
    assert cqr_cov.mean() < 0.75  # the synthetic shift does break the fixed level


@pytest.mark.parametrize("gamma", [0.005, 0.05])
def test_gibbs_candes_finite_sample_bound(gamma):
    y, lo, hi = shift_series(seed=11)
    cal = AdaptiveConformalCalibrator(0.2, 2000, gamma=gamma)
    covered, alphas = run_online(cal, y, lo, hi, 400)
    T = len(covered)
    err = 1 - covered.astype(int)
    assert cal.n_updates == T and cal.n_errors == err.sum()
    # Telescoping identity behind the bound: alpha_{T+1} = alpha_1 + gamma * sum(alpha - err_t).
    assert err.mean() - 0.2 == pytest.approx((cal.alpha_1 - cal.alpha_t) / (gamma * T))
    # The bound's precondition held on this series (1e-12: float rounding; gamma=0.05 touches -gamma).
    assert alphas.min() >= -gamma - 1e-12 and alphas.max() <= 1 + gamma + 1e-12
    bound = (max(cal.alpha_1, 1 - cal.alpha_1) + gamma) / (gamma * T)
    assert abs(err.mean() - 0.2) <= bound


def test_pipeline_default_is_cqr_and_aci_is_opt_in(monkeypatch):
    cfg = load_assumptions()
    assert type(make_calibrator(cfg)) is ConformalCalibrator
    aci = make_calibrator(cfg, 0.005)
    assert isinstance(aci, AdaptiveConformalCalibrator) and aci.gamma == 0.005 and aci.alpha == 0.2
    assert QuantileGBM(cfg=cfg).aci_gamma is None

    # SYNTHETIC 20-day history (daily sinusoid + seeded noise) so the evaluation loop runs in well under 1 s.
    index = pd.date_range("2024-05-01", periods=96 * 20, freq="15min", tz="Asia/Kolkata")
    rng = np.random.default_rng(3)
    hour = index.hour + index.minute / 60
    kva = 100 + 40 * np.sin(2 * np.pi * (hour - 6) / 24) + rng.normal(scale=8, size=len(index))
    history = pd.DataFrame(
        {"kva": kva, "ambient_c": 30.0, "ambient_fc_c": 30.0, "pv_fc_kw": 0.0, "ev_request_count": 0.0},
        index=index,
    )
    monkeypatch.setattr(evaluation, "synthetic_history", lambda cfg=None: history)
    cfg["forecasting"]["num_boost_round"]["value"] = 5
    base_scores, base_details, _, base_band = evaluation.train_evaluate(cfg)
    scores, details, _, band = evaluation.train_evaluate(cfg, aci_gamma=0.005)
    assert "quantile_gbm_aci" not in base_scores and "aci" not in base_details
    assert {k: v for k, v in scores.items() if k != "quantile_gbm_aci"} == base_scores
    np.testing.assert_array_equal(band, base_band)
    assert details["aci"]["gamma"] == 0.005 and details["aci"]["updates"] == base_details["test_rows"]
    assert 0 <= scores["quantile_gbm_aci"]["coverage"] <= 1
