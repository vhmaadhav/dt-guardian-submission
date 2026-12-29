"""Finite-sample CQR with chronological rolling updates (#36), plus an opt-in ACI wrapper (B5).

Coverage guarantees require exchangeability; synthetic seasonal time series do
not meet that assumption. Report measured holdout coverage, not a guarantee.
"""

from collections import deque

import numpy as np


def _scores(actual, lower, upper):
    """CQR nonconformity scores max(lower - actual, actual - upper), in input order."""
    actual, lower, upper = np.broadcast_arrays(actual, lower, upper)
    if not np.isfinite([actual, lower, upper]).all() or (lower > upper).any():
        raise ValueError("calibration inputs must be finite, ordered intervals")
    return np.maximum(lower - actual, actual - upper).ravel()


class ConformalCalibrator:
    def __init__(self, alpha=0.2, window=96 * 30):
        if not 0 < alpha < 1 or window < 1:
            raise ValueError("invalid alpha/window")
        self.alpha = alpha
        self.scores = deque(maxlen=window)

    def update(self, actual, lower, upper):
        """Call only after outcomes are observed; never before their prediction."""
        self.scores.extend(_scores(actual, lower, upper).tolist())
        return self

    @property
    def correction(self):
        if not self.scores:
            raise ValueError("calibrator has no observed scores")
        scores = np.sort(np.asarray(self.scores))
        rank = int(np.ceil((len(scores) + 1) * (1 - self.alpha)))
        if rank > len(scores):
            raise ValueError("too few scores for finite-sample requested coverage")
        return float(scores[rank - 1])

    def apply(self, lower, median, upper):
        """Correct interval, preserving the median and nonnegative ordered kVA."""
        correction = self.correction
        median = np.maximum(0.0, np.asarray(median))
        lo = np.maximum(0.0, np.minimum(np.asarray(lower) - correction, median))
        hi = np.maximum(np.asarray(upper) + correction, median)
        return np.column_stack([lo, median, hi])


class AdaptiveConformalCalibrator(ConformalCalibrator):
    """Adaptive Conformal Inference (Gibbs & Candes, NeurIPS 2021, arXiv 2106.00170) on top of CQR.

    Opt-in drop-in for :class:`ConformalCalibrator` (same ``update`` / ``correction`` / ``apply``).
    It keeps the same rolling window of CQR scores, but replaces the fixed level ``alpha`` with an
    online level ``alpha_t``. After each observed outcome:

        err_t       = 1 if the outcome fell outside the interval issued with alpha_t, else 0
        alpha_{t+1} = alpha_t + gamma * (alpha - err_t)

    This gives online-updated long-run coverage, not a guarantee for any finite window. The paper's
    deterministic bound |mean(err) - alpha| <= (max(alpha_1, 1 - alpha_1) + gamma) / (gamma * T) holds
    for single-outcome updates whenever alpha_t stays in [-gamma, 1 + gamma]. The paper keeps it there
    by issuing infinite or empty intervals at the edges; the finite edge choices below do not force
    that, so the range is a property of the data, not of this class.

    Correction at level alpha_t (the paper's quantile of the stored scores):

    * ``0 < alpha_t < 1``: the ceil((n + 1)(1 - alpha_t))-th smallest of the n stored scores, i.e. the
      same finite-sample rank rule as :class:`ConformalCalibrator`, so ``gamma = 0`` reproduces CQR.
      A rank above n is clamped to n (the largest score) instead of raising.
    * ``alpha_t <= 0``: the largest stored (finite) score. The paper's interval here is infinite; an
      infinite band is not usable by the dispatcher, so the widest finite empirical band is issued.
    * ``alpha_t >= 1``: zero correction, i.e. the raw quantile band. The paper's interval here is
      empty; an empty band is not a forecast, so the uncorrected model band is issued instead.

    ``err_t`` is judged on the score scale, score_t > correction (the paper's definition), i.e. on
    the unclipped interval [lower - c, upper + c]; the zero / median clipping in ``apply`` is
    post-processing and is not fed back.

    ``gamma`` is a design choice, not a tuned value. The paper suggests 0.005; it sets how fast
    alpha_t reacts to recent misses (larger reacts faster but makes the band noisier).
    """

    def __init__(self, alpha=0.2, window=96 * 30, gamma=0.005, alpha_init=None):
        super().__init__(alpha, window)
        if not np.isfinite(gamma) or gamma < 0:
            raise ValueError("gamma must be finite and non-negative")
        alpha_init = alpha if alpha_init is None else float(alpha_init)
        if not np.isfinite(alpha_init):
            raise ValueError("alpha_init must be finite")
        self.gamma = float(gamma)
        self.alpha_1 = alpha_init
        self.alpha_t = alpha_init
        self.n_updates = 0
        self.n_errors = 0

    @property
    def correction(self):
        if not self.scores:
            raise ValueError("calibrator has no observed scores")
        if self.alpha_t >= 1:
            return 0.0
        scores = np.sort(np.asarray(self.scores))
        if self.alpha_t <= 0:
            return float(scores[-1])
        rank = min(int(np.ceil((len(scores) + 1) * (1 - self.alpha_t))), len(scores))
        return float(scores[rank - 1])

    @property
    def mean_error(self):
        """Realised miscoverage rate over all ACI updates so far (NaN before the first)."""
        return self.n_errors / self.n_updates if self.n_updates else float("nan")

    def update(self, actual, lower, upper):
        """Call only after outcomes are observed; never before their prediction.

        Inputs are 1-D and in chronological order. A batch is taken to have been issued together with
        the correction in force now (what ``apply`` returns before this call), e.g. one day-ahead
        forecast. Each outcome is then scored against that issued correction, and alpha_t is stepped
        once per outcome in time order; no outcome in the batch changes the interval it is judged
        against. The scores join the window only afterwards, so they affect only later corrections.

        With no stored scores, nothing can have been issued (``apply`` raises), so the first batch only
        seeds the score window and leaves alpha_t unchanged.
        """
        new = _scores(actual, lower, upper)
        if self.scores:
            issued = self.correction
            for score in new:
                err = int(score > issued)
                self.alpha_t += self.gamma * (self.alpha - err)
                self.n_updates += 1
                self.n_errors += err
        self.scores.extend(new.tolist())
        return self
