"""Detect and fit outage statistics from the Prayas ESMI minute-wise voltage data (#95).

The data are MEASURED minute-wise voltages at volunteer monitoring locations. The outage generator
in :mod:`dtg.simulator.outages` stays SYNTHETIC: these helpers only fit its parameters and check them.
See ``docs/data-esmi.md`` for the dataset note and ``scripts/fetch_esmi.py`` for the download and
aggregation.

Outage definition (documented in ``docs/data-esmi.md``):

- A **0 V reading is an outage**. This is Prayas's own definition in "About the Electricity Supply
  Monitoring Initiative": "A '0' voltage reading means a power outage".
- **Missing samples are unavailable data, not interruptions** (same document). A missing minute breaks
  a run; it never extends or creates one.
- A run of at least ``min_minutes`` consecutive 0 V minutes is one outage. Shorter runs are treated as
  meter/voltage blips and dropped; the default of 5 minutes is a sensitivity choice, not a measurement.
- A run of ``max_minutes`` or more (default one day) is treated as **monitoring downtime** and excluded:
  a whole-day-or-longer block of 0 V cannot be told apart from an unplugged monitor, and a multi-day
  zero block is not a credible distribution outage. The excluded minutes are still counted in the raw
  outage-time level so the exclusion can be quantified (see the fit file).
- A run that touches a missing sample or the end of the observed window is **censored**: its start is
  known but its duration is not. Censored runs are counted in the raw level and dropped from the
  duration and start-hour fits.

The duration model is the one the 15-minute simulator consumes: a lognormal with median
``median_min`` and sigma ``sigma``, rounded to the nearest 15-minute step with a floor of one step.
:func:`fit_duration_lognormal` therefore fits the *grid-rounded* ESMI durations by moment matching
(median from the data, sigma from mean/median), and :func:`expected_snapped_minutes` returns the exact
mean of the model after that rounding, which is what turns an outage-time level into a Poisson rate.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from statistics import NormalDist

import numpy as np

from dtg.config import repo_root

FIT_RELPATH = Path("data") / "real_optional" / "esmi_outage_fit.json"
CLASSES = ("urban", "municipal", "rural")
CATEGORY_TO_CLASS = {
    "State Capital": "urban",
    "District Headquarters": "municipal",
    "Other Municipal Area": "municipal",
    "Gram Panchayat": "rural",
}
MINUTES_PER_DAY = 1440
GRID_MIN = 15
DEFAULT_MIN_MINUTES = 5
DEFAULT_MAX_MINUTES = MINUTES_PER_DAY
SHARE_GT_3H_MIN = 180


@dataclass(frozen=True)
class OutageRun:
    """One detected outage run in a minute series: offset, length and censoring flag."""

    start_minute: int
    duration_min: int
    censored: bool


def detect_outages(
    values: np.ndarray,
    min_minutes: int = DEFAULT_MIN_MINUTES,
    max_minutes: int | None = DEFAULT_MAX_MINUTES,
) -> list[OutageRun]:
    """Return the outage runs in a one-dimensional minute voltage series.

    ``values`` is volts per consecutive minute; ``nan`` marks an unavailable sample. A run of
    ``values == 0`` counts when ``min_minutes <= duration < max_minutes``. ``max_minutes=None``
    keeps every run at or above ``min_minutes``. Runs touching a ``nan`` sample or either end of
    ``values`` are flagged ``censored``: their duration is a lower bound, not a measurement.
    """
    if values.ndim != 1:
        raise ValueError("values must be one-dimensional")
    if min_minutes < 1:
        raise ValueError("min_minutes must be at least 1")
    if max_minutes is not None and max_minutes <= min_minutes:
        raise ValueError("max_minutes must exceed min_minutes")
    known = np.isfinite(values)
    is_zero = known & (values == 0)
    runs: list[OutageRun] = []
    if not is_zero.any():
        return runs
    edges = np.diff(np.r_[False, is_zero, False].astype(np.int8))
    starts = np.flatnonzero(edges == 1)
    ends = np.flatnonzero(edges == -1)
    n = len(values)
    for start, end in zip(starts.tolist(), ends.tolist(), strict=True):
        duration = end - start
        if duration < min_minutes:
            continue
        if max_minutes is not None and duration >= max_minutes:
            continue
        censored = (
            start == 0
            or end == n
            or (start > 0 and not np.isfinite(values[start - 1]))
            or (end < n and not np.isfinite(values[end]))
        )
        runs.append(OutageRun(start_minute=int(start), duration_min=int(duration), censored=censored))
    return runs


def start_hour_weights(hours: np.ndarray) -> np.ndarray:
    """Return 24 normalised start-hour weights from an array of local hours (0 to 23)."""
    hours = np.asarray(hours, dtype=int)
    if len(hours) == 0:
        raise ValueError("at least one outage start is needed for the start-hour weights")
    if hours.min() < 0 or hours.max() > 23:
        raise ValueError("hours must lie in 0 to 23")
    counts = np.bincount(hours, minlength=24).astype(float)
    if counts.sum() <= 0:
        raise ValueError("at least one outage start is needed for the start-hour weights")
    return counts / counts.sum()


def grid_minutes(durations_min: np.ndarray) -> np.ndarray:
    """Return durations rounded to the simulator's 15-minute grid with a one-step floor."""
    durations = np.asarray(durations_min, dtype=float)
    if (durations <= 0).any():
        raise ValueError("durations must be positive")
    return np.maximum(float(GRID_MIN), np.rint(durations / GRID_MIN) * GRID_MIN)


def fit_duration_lognormal(durations_min: np.ndarray) -> dict[str, float]:
    """Fit the lognormal duration model by moment matching on the raw minute durations.

    The median parameter is the observed median and sigma follows from ``mean = median * exp(sigma**2
    / 2)``, so the model reproduces the observed mean. The fit uses the raw durations, not the
    15-minute grid: the generator rounds at draw time, and fitting the rounded values would make the
    median jump between 15 and 30 minutes whenever half the events are one step long. The observed
    grid statistics are returned separately so the quantisation cost is visible.
    """
    durations = np.asarray(durations_min, dtype=float)
    if len(durations) < 2:
        raise ValueError("at least two durations are needed for the fit")
    if (durations <= 0).any():
        raise ValueError("durations must be positive")
    median = float(np.median(durations))
    mean = float(np.mean(durations))
    if median <= 0 or mean <= median:
        raise ValueError("duration fit needs a positive median and a mean above the median")
    sigma = float(math.sqrt(2.0 * math.log(mean / median)))
    grid = grid_minutes(durations)
    return {
        "median_min": median,
        "sigma": sigma,
        "raw_mean_min": mean,
        "grid_median_min": float(np.median(grid)),
        "grid_mean_min": float(np.mean(grid)),
        "share_gt_3h": float(np.mean(grid > SHARE_GT_3H_MIN)),
        "share_1_3h": float(np.mean((grid >= 60) & (grid <= SHARE_GT_3H_MIN))),
        "n": int(len(durations)),
    }


def _lognormal_cdf(x: float, median: float, sigma: float) -> float:
    """Return ``P(X <= x)`` for ``X`` lognormal with the given median and sigma."""
    if x <= 0:
        return 0.0
    if sigma == 0:
        return 1.0 if x >= median else 0.0
    return 0.5 * (1.0 + math.erf((math.log(x) - math.log(median)) / (sigma * math.sqrt(2.0))))


def predicted_grid_stats(median_min: float, sigma: float) -> dict[str, float]:
    """Return the model's statistics after the generator's 15-minute grid rounding.

    A lognormal draw ``X`` is rounded to ``max(15, round(X / 15) * 15)``. On that grid, a value is
    above 180 minutes when ``X >= 187.5``, and lies in [60, 180] when ``52.5 <= X < 187.5``.
    """

    def cdf(x: float) -> float:
        return _lognormal_cdf(x, median_min, sigma)

    upper = 1.5 * GRID_MIN
    k = 1
    while cdf(upper) < 0.5:
        k += 1
        upper = GRID_MIN * k + GRID_MIN / 2.0
        if k > 2000:
            break
    return {
        "grid_median_min": float(GRID_MIN * k),
        "share_gt_3h": 1.0 - cdf(SHARE_GT_3H_MIN + 1.5 * GRID_MIN),
        "share_1_3h": cdf(SHARE_GT_3H_MIN + 1.5 * GRID_MIN) - cdf(60.0 - 1.5 * GRID_MIN),
        "expected_grid_mean_min": expected_snapped_minutes(median_min, sigma),
    }


def expected_snapped_minutes(median_min: float, sigma: float) -> float:
    """Return the exact mean of the lognormal duration after the generator's grid rounding.

    ``round(duration / 15)`` with a floor of one step maps ``[15k - 7.5, 15k + 7.5)`` to ``15k`` for
    ``k >= 2`` and everything below 22.5 minutes to 15. The expectation is summed analytically so the
    Poisson rate can be derived without sampling.
    """
    if median_min <= 0:
        raise ValueError("median_min must be positive")
    if sigma < 0:
        raise ValueError("sigma must be non-negative")
    normal = NormalDist()

    def cdf(x: float) -> float:
        return 0.0 if x <= 0 else normal.cdf((math.log(x) - math.log(median_min)) / sigma)

    # k = 1 covers X < 22.5; every later bin is [15k - 7.5, 15k + 7.5). Values above the last bin
    # are added as the exact unsnapped lognormal tail (the rounded tail differs by less than 7.5 min
    # per draw, which is negligible on the means this model uses).
    total = float(GRID_MIN) * cdf(1.5 * GRID_MIN)
    max_k = 2000  # 30,000 minutes (about 21 days) of explicit bins
    for k in range(2, max_k + 1):
        lower = GRID_MIN * k - GRID_MIN / 2.0
        upper = GRID_MIN * k + GRID_MIN / 2.0
        total += GRID_MIN * k * (cdf(upper) - cdf(lower))
    tail_lower = GRID_MIN * max_k + GRID_MIN / 2.0
    tail_mass = 1.0 - cdf(tail_lower)
    if tail_mass > 0.0:
        z = (math.log(tail_lower) - math.log(median_min) - sigma**2) / sigma if sigma > 0 else -math.inf
        total += median_min * math.exp(0.5 * sigma**2) * (1.0 - normal.cdf(z))
    return total


def level_min_per_day(zero_minutes: float, known_minutes: float) -> float:
    """Return outage minutes per observed site-day (``known_minutes / 1440`` site-days)."""
    if known_minutes <= 0:
        raise ValueError("known_minutes must be positive")
    return float(zero_minutes) / (float(known_minutes) / MINUTES_PER_DAY)


def rate_per_day(level_min_day: float, median_min: float, sigma: float) -> float:
    """Return the Poisson outage rate whose model reproduces ``level_min_day`` minutes per day."""
    if level_min_day < 0:
        raise ValueError("level_min_day must be non-negative")
    return float(level_min_day) / expected_snapped_minutes(median_min, sigma)


def resolve_fit_path(path: str | Path | None = None) -> Path:
    """Return the committed fit file path, resolved against the repository root."""
    if path is None:
        return repo_root() / FIT_RELPATH
    candidate = Path(path)
    return candidate if candidate.is_absolute() else repo_root() / candidate


def load_outage_fit(path: str | Path | None = None) -> dict:
    """Load and validate the committed ESMI outage fit written by ``scripts/fetch_esmi.py``."""
    resolved = resolve_fit_path(path)
    with resolved.open(encoding="utf-8") as handle:
        fit = json.load(handle)
    classes = fit.get("classes")
    if not isinstance(classes, dict) or set(classes) != set(CLASSES):
        raise ValueError(f"{resolved}: classes must be exactly {list(CLASSES)}")
    for name, entry in classes.items():
        weights = entry["events"]["start_hour_weights"]
        if len(weights) != 24 or min(weights) < 0 or abs(sum(weights) - 1.0) > 1e-6:
            raise ValueError(
                f"{resolved}: {name} start-hour weights must be 24 non-negative values summing to 1"
            )
        for key in ("legacy_per_day", "scaled_per_day"):
            if entry["rates"][key] <= 0:
                raise ValueError(f"{resolved}: {name} rates.{key} must be positive")
        if entry["fit"]["median_min"] <= 0 or entry["fit"]["sigma"] < 0:
            raise ValueError(f"{resolved}: {name} duration fit is not positive")
    return fit
