"""Fit the synthetic household load model to the measured Prayas eMARC household data (#94).

Run with ``make fit-household`` (``make calibrate`` runs it first). It reads the COMMITTED aggregate
summary written by ``scripts/fetch_emarc.py`` from the Prayas eMARC processed data and writes fitted
parameters into ``config/assumptions.yaml``:

1. the seven diurnal-shape parameters, fitted to the peak-normalised Uttar Pradesh (Gonda + Kanpur
   rural) summer shape;
2. the measured summer night level and the summer/winter uplift, recorded for the level check and
   for documentation (the design-hot-day generator has no winter base profile);
3. the cooling-threshold evidence from Pune-city air-conditioner households: a single-kink fit of
   night load against ERA5 night temperature, printed and recorded in the validation note (it does
   not move the point value away from the 26 °C placeholder; see docs/validation/household_shape.md).

All inputs are MEASURED data; the generator remains SYNTHETIC. Fitted leaves are written with
``calibrated: false`` because the register reserves ``true`` for values signed off by a human, and the
tuning is recorded here, in ``config/calibration_record.yaml`` and in ``docs/assumptions.md``.

Sources:
    Prayas, Energy Group, 2021, "Processed data", https://doi.org/10.7910/DVN/YJ5SP1,
    Harvard Dataverse, V1, CC0 1.0, accessed 2026-10-21.
    Open-Meteo historical weather API (ERA5 reanalysis), CC BY 4.0, accessed 2026-10-21.
"""

from __future__ import annotations

import sys

import numpy as np

from dtg.config import ASSUMPTIONS_RELPATH, load_assumptions, repo_root, rewrite_leaf
from dtg.simulator.emarc import (
    ac_night_threshold,
    cohort_profile,
    load_household_shape,
    normalise,
    summer_winter_uplift,
)
from dtg.simulator.loads import DIURNAL_KEYS, fit_diurnal_shape

EMARC_SUMMARY = (
    "Prayas eMARC Uttar Pradesh summer shape, 2018-2019, "
    "https://doi.org/10.7910/DVN/YJ5SP1 accessed 2026-10-21"
)
NOTE_FITTED = "fitted by scripts/fit_household_shape.py"
FITTED_NOTES = {
    "diurnal_base": "floor of the normalised diurnal shape; the evening peak is 1.0",
    "diurnal_morning_centre_h": (
        "early-morning shoulder; the measured UP rural shape has no separate morning peak"
    ),
    "diurnal_morning_amp": (
        "the measured UP rural morning has no separate peak; the fit keeps a small shoulder"
    ),
    "diurnal_morning_sd_h": NOTE_FITTED,
    "diurnal_evening_centre_h": (
        "the measured UP summer night plateau peaks around 23:00, later than the old 21:00 placeholder"
    ),
    "diurnal_evening_amp": NOTE_FITTED,
    "diurnal_evening_sd_h": NOTE_FITTED,
}


def block_minutes() -> np.ndarray:
    """Return the mid-point minute of each 15-minute block (7.5, 22.5, ..., 1432.5)."""
    return np.arange(96) * 15 + 7.5


def fit_shape(shape, cohort: str = "up", season: str = "summer") -> tuple[dict[str, float], dict[str, float]]:
    """Fit the diurnal shape and return ``(parameters, diagnostics)``.

    The target is the peak-normalised measured profile; the diagnostics are the RMSE of the fitted
    normalised shape against it, the peak block and the mean absolute error at the 15-minute grid.
    """
    measured = normalise(cohort_profile(shape, cohort, season))
    params = fit_diurnal_shape(block_minutes(), measured.to_numpy())
    fitted = _normalised(params)
    rmse = float(np.sqrt(np.mean((fitted - measured.to_numpy()) ** 2)))
    return params, {
        "rmse": rmse,
        "max_abs_error": float(np.max(np.abs(fitted - measured.to_numpy()))),
        "peak_block": int(np.argmax(fitted)),
        "measured_peak_block": int(measured.idxmax()),
        "correlation": float(np.corrcoef(fitted, measured.to_numpy())[0, 1]),
    }


def _normalised(params: dict[str, float]) -> np.ndarray:
    """Return the fitted shape on the 96-block grid, normalised to a peak of 1.0."""
    hours = block_minutes() / 60.0

    def bump(centre: float, sd: float) -> np.ndarray:
        distance = np.abs(hours - centre)
        distance = np.minimum(distance, 24.0 - distance)
        return np.exp(-0.5 * (distance / sd) ** 2)

    raw = (
        params["diurnal_base"]
        + params["diurnal_morning_amp"]
        * bump(params["diurnal_morning_centre_h"], params["diurnal_morning_sd_h"])
        + params["diurnal_evening_amp"]
        * bump(params["diurnal_evening_centre_h"], params["diurnal_evening_sd_h"])
    )
    return raw / raw.max()


def _check_within_range(cfg: dict, key: str, fitted: float) -> None:
    """A fitted value outside its declared range would break the register, so fail loudly."""
    bounds = cfg["load_model"][key]["range"]
    if bounds is None:
        return
    lo, hi = bounds
    if not lo <= fitted <= hi:
        raise ValueError(f"{key}: fitted {fitted:.4f} outside declared range [{lo}, {hi}]")


def main() -> int:
    shape = load_household_shape()
    params, diagnostics = fit_shape(shape)
    uplift = summer_winter_uplift(shape, "up")
    cfg = load_assumptions()
    for key in DIURNAL_KEYS:
        _check_within_range(cfg, key, params[key])
    for key, fitted in (
        ("household_summer_night_kw", uplift["summer_night_kw"]),
        ("household_summer_winter_uplift", uplift["mean"]),
    ):
        _check_within_range(cfg, key, fitted)

    root = repo_root()
    path = root / ASSUMPTIONS_RELPATH
    for key in DIURNAL_KEYS:
        rewrite_leaf(path, key, f"{params[key]:.4f}", note=FITTED_NOTES[key])
    rewrite_leaf(path, "household_summer_night_kw", f"{uplift['summer_night_kw']:.4f}")
    rewrite_leaf(path, "household_summer_winter_uplift", f"{uplift['mean']:.4f}")

    print(f"measured source: {EMARC_SUMMARY}")
    print(f"fitted diurnal parameters (shape RMSE {diagnostics['rmse']:.4f} of peak):")
    for key in DIURNAL_KEYS:
        print(f"  {key:32s}{params[key]:>10.4f}")
    print(
        f"measured UP summer night {uplift['summer_night_kw']:.3f} kW/HH, "
        f"winter {uplift['winter_night_kw']:.3f} kW/HH, "
        f"summer/winter uplift {uplift['mean']:.3f} (night {uplift['night']:.3f})"
    )
    print(
        f"fitted shape peak at block {diagnostics['peak_block']} "
        f"(measured {diagnostics['measured_peak_block']}), "
        f"correlation {diagnostics['correlation']:.4f}"
    )
    evidence = ac_night_threshold()
    print(
        f"AC night-load hinge: rises above {evidence['t0_c']:.2f} C night mean, "
        f"slope {evidence['slope_kw_per_c']:.3f} kW/K/HH, RMSE {evidence['rmse_kw']:.3f} kW, "
        f"{evidence['days']} days"
    )
    print("  binned mean night load by night temperature:")
    for label, mean_kw in evidence["bands"].items():
        print(f"    {label:>6s} C: {mean_kw:.3f} kW")
    print(f"\nwritten to {path.relative_to(root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
