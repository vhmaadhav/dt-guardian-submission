"""Calibrate the synthetic DT-REF load model to the design-hot-day peak target (#22, #94).

Run with ``make calibrate`` (which now runs ``scripts/fit_household_shape.py`` first). The loads are
SYNTHETIC; the design-hot days are real Lucknow reanalysis weather (Open-Meteo / ERA5). The household
shape, the summer level and the appliance ownership shares come from measured sources (#94):

- Prayas eMARC processed data, https://doi.org/10.7910/DVN/YJ5SP1, CC0 1.0, accessed 2026-10-21;
- CLASP/BEE 2024 household survey, Composite climate zone, accessed 2026-10-21.

The class kW values in the config are pre-diversity placeholders. The tuned
``neighbourhood.household_scale`` acts as the diversity factor: it multiplies household base and
cooling load alike.

1. Bisects ``neighbourhood.household_scale`` so that the mean, over all design-hot days, of the
   daily peak of uncontrolled net DT kVA equals ``neighbourhood.calib_peak_p50_kva`` (245 kVA).
2. Reports DT-LIGHT's uncontrolled peak in pu of ``transformer.rating_kva``. If it is outside the
   ``neighbourhood.dt_light_uncontrolled_peak_pu`` range, bisects ``neighbourhood.dt_light_scale``
   to the point value (0.65 pu). Otherwise ``dt_light_scale`` stays at 1.0.
3. Writes the tuned values back to ``config/assumptions.yaml`` (value and note; ``calibrated`` stays
   false until reviewed).
4. Writes ``config/calibration_record.yaml`` (parameters, target, achieved peak, peak-time
   histogram, per-class share at the peak, the measured eMARC level check and the measured-level
   alternative peak). ``make calibrate`` then renders it into ``docs/assumptions.md``.
5. Prints the peak breakdown.

Target decision (#94): the 245 kVA target is kept as the scenario stress level. The measured eMARC
level implies a lower peak; the record reports that alternative rather than moving the target, and
``docs/decisions.md`` records the call for the team.
"""

import copy
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from dtg.config import (
    ASSUMPTIONS_RELPATH,
    CALIBRATION_RECORD_RELPATH,
    load_assumptions,
    repo_root,
    rewrite_leaf_text,
    value,
)
from dtg.rng import DEFAULT_SEED
from dtg.simulator.emarc import (
    ac_night_threshold,
    cohort_profile,
    load_household_shape,
    normalise,
    summer_winter_uplift,
)
from dtg.simulator.loads import (
    appliance_owner_counts,
    daily_peak_kva,
    design_hot_inputs,
    diurnal_shape,
    generate_loads,
    net_kva,
)

NOTE_TUNED = "tuned by scripts/calibrate_loads.py to calibration target"
NOTE_DT_LIGHT_UNTUNED = "not tuned: DT-LIGHT peak within the 0.6 to 0.7 pu band with household_scale alone"
PLACEHOLDERS = {"neighbourhood.household_scale": 1.0, "neighbourhood.dt_light_scale": 1.0}
HOUSEHOLD_CLASSES = (
    "household_low_income",
    "household_middle_income",
    "household_higher_use",
    "household_ac_opt_in",
)


@dataclass(frozen=True)
class PeakStats:
    """Peak statistics for one variant at one household scale."""

    mean_peak_kva: float
    peak_kw_per_hh: float
    night_kw_per_hh: float


def _with(cfg: dict[str, Any], dotted: str, new_value: float) -> dict[str, Any]:
    out = copy.deepcopy(cfg)
    node = out
    keys = dotted.split(".")
    for key in keys[:-1]:
        node = node[key]
    node[keys[-1]]["value"] = new_value
    return out


def _bisect(fn, target: float, lo: float, hi: float) -> float:
    """Find x with fn(x) = target, for fn increasing on [lo, hi]. Independent of any start point."""
    if not fn(lo) < target < fn(hi):
        raise ValueError(f"target {target} not bracketed by [{lo}, {hi}]")
    while hi - lo > 1e-6:
        mid = 0.5 * (lo + hi)
        if fn(mid) < target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _mean_peak(cfg: dict[str, Any], variant: str, index, ambient, pv) -> float:
    return float(daily_peak_kva(cfg, variant, index, ambient, pv, seed=DEFAULT_SEED).mean())


def _breakdown(cfg: dict[str, Any], variant: str, index, ambient, pv) -> dict[str, Any]:
    """Peak statistics for one variant: mean daily peak, peak-time histogram and class shares."""
    loads = generate_loads(index, ambient, cfg, DEFAULT_SEED, variant)
    kva = net_kva(loads, pv)
    by_day = kva.index.normalize()
    peak_at = kva.groupby(by_day).idxmax()
    peak_kva = float(kva.groupby(by_day).max().mean())
    classes = loads.meta.set_index("id")["load_class"]
    at_peak = loads.p_kw.loc[peak_at.to_numpy()]
    per_class = at_peak.T.groupby(classes.reindex(at_peak.columns).to_numpy()).sum().T
    mean_kw = per_class.mean()
    gross_kw = float(mean_kw.sum())
    rows = []
    for name, kw in mean_kw.sort_values(ascending=False).items():
        share = float(kw) / gross_kw
        rows.append(
            {
                "class": str(name),
                "kw_at_peak": round(float(kw), 2),
                "share_pct": round(share * 100, 2),
                "kva_share": round(share * peak_kva, 2),
            }
        )
    histogram = peak_at.dt.strftime("%H:%M").value_counts().sort_index()
    return {
        "mean_daily_peak_kva": round(peak_kva, 2),
        "mean_daily_peak_pu": round(peak_kva / float(value(cfg, "transformer.rating_kva")), 4),
        "pv_kw_at_peak": round(float(pv.loc[peak_at.to_numpy()].mean()), 2),
        "peak_time_histogram": {str(k): int(v) for k, v in histogram.items()},
        "classes": rows,
    }


def _peak_stats(cfg: dict[str, Any], variant: str, index, ambient, pv, household_count: int) -> PeakStats:
    """Mean daily peak kVA plus household kW per household at the peak step and over 21:00-05:00.

    The night mean is the comparable statistic to the eMARC ``summer night`` level; the peak-step value
    is reported as well because it is what the DT sees at its binding step.
    """
    loads = generate_loads(index, ambient, cfg, DEFAULT_SEED, variant)
    kva = net_kva(loads, pv)
    by_day = kva.index.normalize()
    peak_at = kva.groupby(by_day).idxmax()
    mean_peak = float(kva.groupby(by_day).max().mean())
    classes = loads.meta.set_index("id")["load_class"]
    household_columns = classes[classes.isin(HOUSEHOLD_CLASSES)].index
    household = loads.p_kw[household_columns]
    at_peak = float(household.loc[peak_at.to_numpy()].sum(axis=1).mean())
    minutes = index.hour.to_numpy() * 60 + index.minute.to_numpy()
    night = (minutes >= 21 * 60) | (minutes < 5 * 60)
    night_mean = float(household.loc[night].sum(axis=1).mean())
    return PeakStats(
        mean_peak_kva=round(mean_peak, 2),
        peak_kw_per_hh=at_peak / household_count,
        night_kw_per_hh=night_mean / household_count,
    )


def _household_count(cfg: dict[str, Any], variant: str) -> int:
    if variant == "DT-REF":
        keys = ("low_income_count", "middle_income_count", "higher_use_count")
    else:
        keys = ("dt_light_low_income_count", "dt_light_middle_income_count", "dt_light_higher_use_count")
    return sum(int(value(cfg, f"neighbourhood.{key}")) for key in keys)


def _print_breakdown(variant: str, data: dict[str, Any], days: int) -> None:
    hist = data["peak_time_histogram"]
    mode = max(hist, key=hist.get)
    in_window = sum(v for k, v in hist.items() if k >= "19:00" or k < "01:00") / days * 100
    print(f"\nPeak breakdown, {variant}, mean over {days} design-hot days (synthetic loads)")
    print(f"  mean daily peak: {data['mean_daily_peak_kva']:.1f} kVA ({data['mean_daily_peak_pu']:.3f} pu)")
    print(f"  peak time of day: mode {mode} ({hist[mode]} of {days} days); {in_window:.0f}% in 19:00-01:00")
    print(f"  {'class':<26}{'kW at peak':>12}{'share %':>10}{'kVA share':>12}")
    for row in data["classes"]:
        kw, share, kva = row["kw_at_peak"], row["share_pct"], row["kva_share"]
        print(f"  {row['class']:<26}{kw:>12.1f}{share:>10.1f}{kva:>12.1f}")
    print(f"  {'PV (netted, kW)':<26}{-data['pv_kw_at_peak']:>12.1f}")


def _write_record(path: Path, record: dict[str, Any]) -> None:
    header = "# Written by scripts/calibrate_loads.py (make calibrate). Do not edit by hand.\n"
    path.write_text(header + yaml.safe_dump(record, sort_keys=False, allow_unicode=True), encoding="utf-8")


def _measured_level_alternative(
    cfg: dict[str, Any],
    index,
    ambient,
    pv,
    household_count: int,
    measured_kw: float,
) -> dict[str, Any]:
    """Return the scale at which the generator's peak household level equals the measured level.

    The household level is evaluated on a deterministic scan of ``household_scale`` because the peak
    step can move as the scale changes; the closest scan point is reported with the resulting peak.
    """
    best: tuple[float, float, float] | None = None
    for scale in np.arange(0.05, 1.51, 0.02):
        stats = _peak_stats(
            _with(cfg, "neighbourhood.household_scale", float(scale)),
            "DT-REF",
            index,
            ambient,
            pv,
            household_count,
        )
        distance = abs(stats.night_kw_per_hh - measured_kw)
        if best is None or distance < best[0]:
            best = (distance, float(scale), stats.mean_peak_kva)
    if best is None:
        raise RuntimeError("measured-level scan produced no candidate")
    return {
        "household_scale": round(best[1], 4),
        "mean_daily_peak_kva": round(best[2], 2),
        "mean_daily_peak_pu": round(best[2] / float(value(cfg, "transformer.rating_kva")), 4),
        "note": "peak if the generator's household level is set to the measured eMARC UP summer night mean",
    }


def _shape_check(shape, cfg: dict[str, Any]) -> dict[str, Any]:
    """Fitted-shape diagnostics against the measured profile, read back from the config."""
    minutes = np.arange(96) * 15 + 7.5
    measured = normalise(cohort_profile(shape, "up", "summer")).to_numpy()
    model = diurnal_shape(minutes, cfg)
    return {
        "rmse_normalised": round(float(np.sqrt(np.mean((model - measured) ** 2))), 4),
        "max_abs_error": round(float(np.max(np.abs(model - measured))), 4),
        "correlation": round(float(np.corrcoef(model, measured)[0, 1]), 4),
        "measured_peak_block": int(np.argmax(measured)),
        "model_peak_block": int(np.argmax(model)),
    }


def main() -> int:
    cfg = load_assumptions()
    index, ambient, pv = design_hot_inputs(cfg, seed=DEFAULT_SEED)
    days = int(index.normalize().nunique())
    target = float(value(cfg, "neighbourhood.calib_peak_p50_kva"))
    rating = float(value(cfg, "transformer.rating_kva"))
    households = _household_count(cfg, "DT-REF")

    def ref_peak(scale: float) -> float:
        return _mean_peak(_with(cfg, "neighbourhood.household_scale", scale), "DT-REF", index, ambient, pv)

    scale = round(_bisect(ref_peak, target, 0.05, 3.0), 4)
    tuned = _with(cfg, "neighbourhood.household_scale", scale)
    achieved = _mean_peak(tuned, "DT-REF", index, ambient, pv)
    print(f"design-hot days: {days}")
    print(f"household_scale = {scale:.4f}: mean daily peak {achieved:.2f} kVA (target {target:g})")

    pu_target = float(value(cfg, "neighbourhood.dt_light_uncontrolled_peak_pu"))
    pu_range = cfg["neighbourhood"]["dt_light_uncontrolled_peak_pu"]["range"]
    # Decide on the band with dt_light_scale at its untuned point value, never with a stale tuned one.
    untuned = _with(tuned, "neighbourhood.dt_light_scale", 1.0)
    light_pu = _mean_peak(untuned, "DT-LIGHT", index, ambient, pv) / rating
    print(f"DT-LIGHT uncontrolled peak with household_scale alone: {light_pu:.3f} pu")
    dt_light_scale = 1.0
    dt_light_tuned = not (pu_range[0] <= light_pu <= pu_range[1])
    if dt_light_tuned:

        def light_pu_of(s: float) -> float:
            return (
                _mean_peak(_with(untuned, "neighbourhood.dt_light_scale", s), "DT-LIGHT", index, ambient, pv)
                / rating
            )

        dt_light_scale = round(_bisect(light_pu_of, pu_target, 0.05, 3.0), 4)
        tuned = _with(tuned, "neighbourhood.dt_light_scale", dt_light_scale)
        light_pu = _mean_peak(tuned, "DT-LIGHT", index, ambient, pv) / rating
        print(
            f"dt_light_scale = {dt_light_scale:.4f}: DT-LIGHT peak {light_pu:.3f} pu (target {pu_target:g})"
        )
    else:
        print("dt_light_scale left at 1.0 (DT-LIGHT within band)")

    root = repo_root()
    assumptions_path: Path = root / ASSUMPTIONS_RELPATH
    text = assumptions_path.read_text(encoding="utf-8")
    text = rewrite_leaf_text(text, "household_scale", f"{scale:.4f}", note=NOTE_TUNED)
    if dt_light_tuned:
        text = rewrite_leaf_text(text, "dt_light_scale", f"{dt_light_scale:.4f}", note=NOTE_TUNED)
    else:
        text = rewrite_leaf_text(text, "dt_light_scale", "1.0", note=NOTE_DT_LIGHT_UNTUNED)
    assumptions_path.write_text(text, encoding="utf-8")

    verified = load_assumptions()
    final = _mean_peak(verified, "DT-REF", index, ambient, pv)
    final_light_pu = _mean_peak(verified, "DT-LIGHT", index, ambient, pv) / rating
    print(f"\nwritten to {assumptions_path.relative_to(root)}; re-read from file:")
    print(f"  DT-REF mean daily peak {final:.2f} kVA ({final / rating:.3f} pu)")
    print(f"  DT-LIGHT mean daily peak {final_light_pu:.3f} pu")
    if abs(final - target) > 1.0:
        print("calibration did not converge", file=sys.stderr)
        return 1

    ref = _breakdown(verified, "DT-REF", index, ambient, pv)
    light = _breakdown(verified, "DT-LIGHT", index, ambient, pv)
    _print_breakdown("DT-REF", ref, days)
    _print_breakdown("DT-LIGHT", light, days)

    shape = load_household_shape()
    uplift = summer_winter_uplift(shape, "up")
    owners = appliance_owner_counts(verified, "DT-REF")
    stats = _peak_stats(verified, "DT-REF", index, ambient, pv, households)
    alternative = _measured_level_alternative(
        verified, index, ambient, pv, households, float(uplift["summer_night_kw"])
    )
    threshold = ac_night_threshold()
    measured_level = float(uplift["summer_night_kw"])
    ac_households = owners["household_middle_income"] + owners["household_higher_use"]
    print(
        f"\nmeasured eMARC check: generator household night mean {stats.night_kw_per_hh:.3f} kW/HH vs "
        f"measured UP summer night {measured_level:.3f} kW/HH "
        f"(ratio {stats.night_kw_per_hh / measured_level:.2f}); "
        f"at the DT peak step {stats.peak_kw_per_hh:.3f} kW/HH"
    )
    print(
        f"measured-level alternative: household_scale {alternative['household_scale']:.2f} gives "
        f"{alternative['mean_daily_peak_kva']:.1f} kVA ({alternative['mean_daily_peak_pu']:.3f} pu)"
    )
    print(
        f"AC ownership: {ac_households} of {households} households "
        f"({100 * ac_households / households:.1f} %); "
        f"coolers: {owners['household_low_income']} low-income households"
    )

    tuned_values = {
        "neighbourhood.household_scale": scale,
        "neighbourhood.dt_light_scale": dt_light_scale,
    }
    record = {
        "generated_by": "scripts/calibrate_loads.py",
        "synthetic": True,
        "seed": DEFAULT_SEED,
        "design_days": days,
        "design_hot_tmax_c": float(value(cfg, "weather.design_hot_tmax_c")),
        "weather": "observed Lucknow reanalysis (Open-Meteo / ERA5); loads are synthetic",
        "target": {
            "dt_ref_calib_peak_p50_kva": target,
            "dt_light_uncontrolled_peak_pu": pu_target,
            "target_decision": (
                "kept as the scenario stress level (#94); the measured eMARC level implies a lower "
                "peak, reported below as measured_level_alternative"
            ),
        },
        "parameters": [
            {
                "name": name,
                "placeholder": PLACEHOLDERS[name],
                "tuned": new,
                "tuned_by_calibration": was_tuned,
                "calibrated": False,
            }
            for (name, new), was_tuned in zip(tuned_values.items(), (True, dt_light_tuned), strict=True)
        ],
        "achieved": {
            "dt_ref_mean_daily_peak_kva": ref["mean_daily_peak_kva"],
            "dt_ref_mean_daily_peak_pu": ref["mean_daily_peak_pu"],
            "dt_light_mean_daily_peak_pu": round(final_light_pu, 4),
        },
        "household_model": {
            "measured_source": (
                "Prayas eMARC processed data, https://doi.org/10.7910/DVN/YJ5SP1, CC0 1.0, "
                "accessed 2026-10-21"
            ),
            "fitted_by": "scripts/fit_household_shape.py",
            "shape": _shape_check(shape, verified),
            "measured": {
                "summer_night_kw": round(float(uplift["summer_night_kw"]), 4),
                "winter_night_kw": round(float(uplift["winter_night_kw"]), 4),
                "summer_winter_uplift_mean": round(float(uplift["mean"]), 4),
                "summer_winter_uplift_night": round(float(uplift["night"]), 4),
            },
            "implied": {
                "night_kw_per_hh": round(stats.night_kw_per_hh, 4),
                "peak_step_kw_per_hh": round(stats.peak_kw_per_hh, 4),
                "ratio_to_measured_night": round(stats.night_kw_per_hh / measured_level, 3),
            },
            "measured_level_alternative": alternative,
            "cooling_threshold": {
                "point_value_c": float(value(verified, "load_model.cooling_t_threshold_c")),
                "fitted_hinge_c": threshold["t0_c"],
                "fitted_slope_kw_per_c": threshold["slope_kw_per_c"],
                "fit_rmse_kw": threshold["rmse_kw"],
                "days": threshold["days"],
                "band_note": (
                    "The point value stays inside the measured 22-28 °C transition band; the "
                    "generator has one ambient threshold, not a separate night threshold"
                ),
            },
            "appliance_shares": {
                "ac_ownership_pct": float(value(verified, "neighbourhood.ac_ownership_pct")),
                "cooler_ownership_pct": float(value(verified, "neighbourhood.cooler_ownership_pct")),
                "ac_households": owners["household_middle_income"] + owners["household_higher_use"],
                "cooler_households": owners["household_low_income"],
                "households": households,
                "source": "CLASP/BEE 2024 household survey, Composite climate zone",
            },
        },
        "dt_ref_peak": ref,
        "dt_light_peak": light,
    }
    _write_record(root / CALIBRATION_RECORD_RELPATH, record)
    print(f"\nwritten to {CALIBRATION_RECORD_RELPATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
