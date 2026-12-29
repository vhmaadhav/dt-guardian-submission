"""Load and summarise the Prayas eMARC household load data (#94).

The eMARC (Monitoring and Analysis of Residential Electricity Consumption) processed data are
MEASURED household electricity data from Prayas (Energy Group), downloaded from Harvard Dataverse:

    Prayas, Energy Group, 2021, "Processed data", https://doi.org/10.7910/DVN/YJ5SP1,
    Harvard Dataverse, V1.

Licence: CC0 1.0 Universal (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/.
The file is documented as "24 hours of the day are divided into 96 15 min blocks ... block-wise average
load is calculated from active power recorded every minute". 139 households have whole-house
(mainline) block data (116 also have daily totals; the eMARC review reports 115); the rest of the
eMARC deployments meter single appliances.

This module only reads the SMALL, COMMITTED derivations produced by ``scripts/fetch_emarc.py``:

- ``data/real_optional/emarc_household_shape.csv``: mean load per 15-minute block by cohort and season,
  aggregated over mainline households (one row per cohort x season x block). MEASURED, but aggregated.
- ``data/real_optional/emarc_pune_ac_night.csv``: daily night-mean load of the Pune-city
  "With Air Conditioners" cohort against the ERA5 night-mean temperature at the site. Used for the
  cooling-threshold check only.

Nothing in this module is synthetic. The simulator generator remains SYNTHETIC; these functions only
fit its parameters and build the validation comparison. See ``docs/data-emarc.md`` for the data note.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.config import repo_root

SHAPE_RELPATH = Path("data") / "real_optional" / "emarc_household_shape.csv"
AC_NIGHT_RELPATH = Path("data") / "real_optional" / "emarc_pune_ac_night.csv"
SHAPE_COLUMNS = ("cohort", "season", "block", "mean_kw", "n_households", "n_household_days")
AC_NIGHT_COLUMNS = ("date", "night_kw", "night_mean_c", "n_households")
COHORTS = ("gonda", "kanpur_rural", "up", "pune_city", "pune_city_ac", "pune_city_non_ac")
SEASONS = ("summer", "winter")
# Night = 21:00-05:00, evening = 19:00-23:00, both on the 96-block grid.
NIGHT_BLOCKS = tuple(range(84, 96)) + tuple(range(0, 20))
EVENING_BLOCKS = tuple(range(76, 92))


def _resolve(path: Path | str | None, default: Path) -> Path:
    if path is None:
        return repo_root() / default
    candidate = Path(path)
    return candidate if candidate.is_absolute() else repo_root() / candidate


def load_household_shape(path: Path | str | None = None) -> pd.DataFrame:
    """Return the committed measured block-shape table, validated and sorted.

    ``mean_kw`` is the mean 15-minute average load of a mainline household in the cohort over that
    season; ``n_household_days`` counts household-days behind the mean.
    """
    frame = pd.read_csv(_resolve(path, SHAPE_RELPATH))
    missing = [column for column in SHAPE_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"eMARC shape summary is missing columns {missing}")
    frame = frame.loc[:, list(SHAPE_COLUMNS)]
    unknown_cohorts = set(frame["cohort"]) - set(COHORTS)
    unknown_seasons = set(frame["season"]) - set(SEASONS)
    if unknown_cohorts or unknown_seasons:
        raise ValueError(f"unknown cohorts {sorted(unknown_cohorts)} or seasons {sorted(unknown_seasons)}")
    if not frame["block"].between(0, 95).all():
        raise ValueError("block must lie on the 96-block grid")
    frame["block"] = frame["block"].astype(int)
    if (frame[["mean_kw", "n_households", "n_household_days"]] < 0).to_numpy().any():
        raise ValueError("eMARC summary has negative values")
    counts = frame.groupby(["cohort", "season"]).size()
    if not (counts == 96).all():
        raise ValueError("every cohort-season must cover all 96 blocks")
    if frame.duplicated(["cohort", "season", "block"]).any():
        raise ValueError("duplicate cohort-season-block rows")
    return frame.sort_values(["cohort", "season", "block"]).reset_index(drop=True)


def cohort_profile(shape: pd.DataFrame, cohort: str, season: str) -> pd.Series:
    """Return the mean load per block (kW per household) for one cohort and season."""
    rows = shape[(shape["cohort"] == cohort) & (shape["season"] == season)]
    if rows.empty:
        raise KeyError(f"no eMARC shape for cohort {cohort!r}, season {season!r}")
    return rows.set_index("block")["mean_kw"].reindex(range(96)).astype(float)


def normalise(profile: pd.Series) -> pd.Series:
    """Return the profile divided by its daily peak (the early-hours block if it is flat)."""
    peak = float(profile.max())
    if peak <= 0:
        raise ValueError("cannot normalise a profile with no load")
    return profile / peak


def summer_winter_uplift(shape: pd.DataFrame, cohort: str = "up") -> dict[str, float]:
    """Return measured summer/winter load ratios for one cohort.

    ``mean`` is the 24-hour mean ratio, ``night`` the 21:00-05:00 ratio and ``evening`` the
    19:00-23:00 ratio. A value above 1 means summer is higher.
    """
    summer = cohort_profile(shape, cohort, "summer")
    winter = cohort_profile(shape, cohort, "winter")
    return {
        "mean": float(summer.mean() / winter.mean()),
        "night": float(summer.loc[list(NIGHT_BLOCKS)].mean() / winter.loc[list(NIGHT_BLOCKS)].mean()),
        "evening": float(summer.loc[list(EVENING_BLOCKS)].mean() / winter.loc[list(EVENING_BLOCKS)].mean()),
        "summer_night_kw": float(summer.loc[list(NIGHT_BLOCKS)].mean()),
        "winter_night_kw": float(winter.loc[list(NIGHT_BLOCKS)].mean()),
        "summer_peak_kw": float(summer.max()),
        "summer_peak_block": int(summer.idxmax()),
        "winter_peak_kw": float(winter.max()),
        "winter_peak_block": int(winter.idxmax()),
    }


@dataclass(frozen=True)
class HingeFit:
    """Best single-kink fit of load against temperature: load = a + b * max(T - t0, 0)."""

    t0_c: float
    slope_kw_per_c: float
    rmse_kw: float
    n_days: int


def load_ac_night(path: Path | str | None = None) -> pd.DataFrame:
    """Return the committed Pune-city AC-cohort night table (measured load, reanalysis temperature)."""
    frame = pd.read_csv(_resolve(path, AC_NIGHT_RELPATH))
    missing = [column for column in AC_NIGHT_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"eMARC AC-night table is missing columns {missing}")
    frame = frame.loc[:, list(AC_NIGHT_COLUMNS)].copy()
    if frame.isna().any().any():
        raise ValueError("eMARC AC-night table has missing values")
    if not (frame["night_kw"] >= 0).all():
        raise ValueError("night_kw must be non-negative")
    return frame


def fit_hinge(
    temperature_c: np.ndarray | pd.Series,
    load_kw: np.ndarray | pd.Series,
    t_lo: float = 18.0,
    t_hi: float = 30.0,
    step: float = 0.05,
) -> HingeFit:
    """Fit a single-kink (hinge) response of night load to night temperature.

    ``load_kw`` is the night-mean load, ``temperature_c`` the night-mean temperature (degC). The kink
    ``t0`` is chosen on a deterministic grid in ``[t_lo, t_hi]`` to minimise the residual sum of squares
    of ``a + b * max(T - t0, 0)``; the slope is constrained to be non-negative. No optimiser is used, so
    the result does not depend on a random start.
    """
    temperature = np.asarray(temperature_c, dtype=float)
    load = np.asarray(load_kw, dtype=float)
    if temperature.shape != load.shape or temperature.ndim != 1:
        raise ValueError("temperature_c and load_kw must be 1-D arrays of equal length")
    if len(temperature) < 30:
        raise ValueError("need at least 30 days to fit a hinge")
    if not (np.isfinite(temperature).all() and np.isfinite(load).all()):
        raise ValueError("temperature_c and load_kw must be finite")
    best: tuple[float, float, float] | None = None
    for t0 in np.arange(t_lo, t_hi + 0.5 * step, step):
        hinge = np.maximum(temperature - t0, 0.0)
        if hinge.std() == 0:
            continue
        design = np.column_stack([np.ones_like(hinge), hinge])
        (_, slope), *_ = np.linalg.lstsq(design, load, rcond=None)
        slope = max(float(slope), 0.0)
        intercept = float(np.mean(load - slope * hinge))
        sse = float(((load - intercept - slope * hinge) ** 2).sum())
        if best is None or sse < best[0]:
            best = (sse, float(t0), slope)
    if best is None:
        raise ValueError("temperature range is too narrow to identify a hinge")
    sse, t0, slope = best
    return HingeFit(
        t0_c=round(t0, 4),
        slope_kw_per_c=round(slope, 6),
        rmse_kw=round((sse / len(load)) ** 0.5, 6),
        n_days=len(load),
    )


def ac_night_threshold(path: Path | str | None = None) -> dict:
    """Return the single-kink night-load response of Pune-city AC households to night temperature.

    Keys: ``t0_c`` (the kink), ``slope_kw_per_c``, ``rmse_kw``, ``days`` and ``bands`` (mean night
    load by night-temperature band, for readers who prefer the raw binned view over the fit).
    """
    nights = load_ac_night(path)
    fit = fit_hinge(nights["night_mean_c"], nights["night_kw"])
    edges = [18.0, 22.0, 24.0, 26.0]
    labels = ("<18", "18-22", "22-24", "24-26", ">26")
    index = np.digitize(nights["night_mean_c"].to_numpy(), edges)
    means = nights.groupby(index)["night_kw"].mean()
    return {
        "t0_c": fit.t0_c,
        "slope_kw_per_c": fit.slope_kw_per_c,
        "rmse_kw": fit.rmse_kw,
        "days": fit.n_days,
        "bands": {
            label: (float(means.loc[i]) if i in means.index else None) for i, label in enumerate(labels)
        },
    }
