"""Empirical coverage of ``montecarlo.bootstrap_ci`` on a synthetic world with a known mean (roadmap E13).

Synthetic data only: seeded normal draws, no simulation. Each replication draws ``N`` values from
Normal(MU, SIGMA), builds the 95 % percentile bootstrap CI of the mean and records whether it covers MU.

Band, from a binomial argument. The percentile bootstrap of the mean resamples with the plug-in variance
(divisor n), so at n = 30 it behaves like a z-interval with a slightly narrow standard error. Its true
coverage is about P(|t_29| <= 1.96 * sqrt(29/30)) = 0.936: it undercovers a little. We take the plausible
true coverage to lie in [0.93, 0.95]. With R independent replications the observed coverage is
Binomial(R, p) / R, so the band is [0.93 - 3 sd(0.93), 0.95 + 3 sd(0.95)] with sd(p) = sqrt(p (1 - p) / R).
At R = 400 that is about [0.892, 0.983]. A 90 % interval (expected ~0.885) or a 99 % one (~0.99) would be
expected to fall outside it.
"""

import math

import numpy as np

from dtg.experiments import montecarlo as MC

MU = 5.0
SIGMA = 2.0
N = 30
REPLICATIONS = 400
RESAMPLES = 1000  # fewer than the default 10 000 to keep the test fast; ample for a 95 % percentile CI
WORLD_SEED = 20261106
P_LOW, P_HIGH = 0.93, 0.95  # plausible true coverage of the percentile bootstrap at n = 30 (see docstring)


def _binomial_band(p_low: float, p_high: float, replications: int, z: float = 3.0) -> tuple[float, float]:
    low = p_low - z * math.sqrt(p_low * (1 - p_low) / replications)
    high = p_high + z * math.sqrt(p_high * (1 - p_high) / replications)
    return low, high


def test_bootstrap_ci_of_the_mean_covers_the_known_mean_about_95_percent():
    world = np.random.default_rng(WORLD_SEED)
    hits = 0
    for rep in range(REPLICATIONS):
        sample = world.normal(MU, SIGMA, N)
        lo, hi = MC.bootstrap_ci(sample, statistic="mean", resamples=RESAMPLES, seed=rep)
        assert lo <= sample.mean() <= hi, rep
        hits += lo <= MU <= hi
    coverage = hits / REPLICATIONS
    low, high = _binomial_band(P_LOW, P_HIGH, REPLICATIONS)
    print(
        f"bootstrap_ci coverage {coverage:.4f} over {REPLICATIONS} replications; band [{low:.3f}, {high:.3f}]"
    )
    assert MC.ALPHA == 0.05
    assert low <= coverage <= high
