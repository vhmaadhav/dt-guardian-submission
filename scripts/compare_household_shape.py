"""Compare the SYNTHETIC household generator with the MEASURED Prayas eMARC household data (#94).

Writes ``docs/validation/household_shape.md`` and ``docs/validation/fig/household_shape.png``. Never
hand-edit the reported numbers: run this script.

What is compared
----------------
- Measured: Prayas eMARC processed data, https://doi.org/10.7910/DVN/YJ5SP1, CC0 1.0, accessed
  2026-10-21. Uttar Pradesh cohorts (Gonda and Kanpur rural mainline households), 2018-2019,
  aggregated by ``scripts/fetch_emarc.py``. These are field measurements of household load.
- Synthetic: :func:`dtg.simulator.loads.generate_loads` for DT-REF, household classes only, divided by
  the number of households. Summer uses the committed Lucknow design-hot days (real reanalysis
  weather); winter uses explicit synthetic days (tmax 24 / tmin 9 degC) because the repository has no
  winter weather record. The winter comparison therefore tests the model's winter *level*, not a
  weather-driven simulation.

The generator has no seasonal base profile: one diurnal shape is used all year. The winter panel shows
that limitation directly, and the measured summer/winter uplift is recorded in the config for it.
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
import yaml

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from dtg.config import load_assumptions, load_calibration_record, repo_root, value
from dtg.rng import DEFAULT_SEED
from dtg.simulator.emarc import (
    EVENING_BLOCKS,
    NIGHT_BLOCKS,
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
    generate_loads,
)
from dtg.simulator.weather import synthetic_day

HOUSEHOLD_PREFIX = "household_"
WINTER_TMAX_C = 24.0
WINTER_TMIN_C = 9.0
WINTER_DAYS = 3
OUT_DOC = Path("docs") / "validation" / "household_shape.md"
OUT_FIG = Path("docs") / "validation" / "fig" / "household_shape.png"


def _hours(index: pd.DatetimeIndex) -> np.ndarray:
    return index.hour.to_numpy() + index.minute.to_numpy() / 60.0


def household_profile(cfg: dict, index: pd.DatetimeIndex, ambient: pd.Series, households: int) -> pd.Series:
    """Return the mean synthetic household load per 15-minute block of day, in kW per household."""
    loads = generate_loads(index, ambient, cfg, DEFAULT_SEED, "DT-REF")
    classes = loads.meta.set_index("id")["load_class"]
    columns = classes[classes.str.startswith(HOUSEHOLD_PREFIX)].index
    total = loads.p_kw[columns].sum(axis=1) / households
    block = index.hour.to_numpy() * 4 + index.minute.to_numpy() // 15
    return total.groupby(block).mean().reindex(range(96))


def _overridden(cfg: dict, overrides: dict) -> dict:
    """Return a deep copy of ``cfg`` with scenario overrides applied to value leaves."""
    out = copy.deepcopy(cfg)
    for path, val in overrides.items():
        node = out
        parts = path.split(".")
        for part in parts[:-1]:
            node = node[part]
        node[parts[-1]]["value"] = val
    return out


def _high_ac_peak(cfg: dict, index, ambient, pv) -> float:
    """Design-hot mean peak under scenarios/high_ac.yaml (the pre-#94 appliance mix)."""
    spec = yaml.safe_load((repo_root() / "scenarios" / "high_ac.yaml").read_text(encoding="utf-8"))
    mixed = _overridden(cfg, spec["overrides"])
    return float(daily_peak_kva(mixed, "DT-REF", index, ambient, pv).mean())


def _households(cfg: dict) -> int:
    keys = ("low_income_count", "middle_income_count", "higher_use_count")
    return sum(int(value(cfg, f"neighbourhood.{key}")) for key in keys)


def _winter_inputs(cfg: dict) -> tuple[pd.DatetimeIndex, pd.Series]:
    frames = [
        synthetic_day(WINTER_TMAX_C, WINTER_TMIN_C, DEFAULT_SEED + i, day=f"2026-12-{10 + i}", cfg=cfg)
        for i in range(WINTER_DAYS)
    ]
    ambient = pd.concat(frames).sort_index()
    return ambient.index, ambient


def _stats(profile: pd.Series) -> dict[str, float]:
    night = float(profile.loc[list(NIGHT_BLOCKS)].mean())
    evening = float(profile.loc[list(EVENING_BLOCKS)].mean())
    return {
        "night_kw": night,
        "evening_kw": evening,
        "peak_kw": float(profile.max()),
        "peak_block": int(profile.idxmax()),
        "mean_kw": float(profile.mean()),
    }


def _label(block: int) -> str:
    minutes = block * 15
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def build(cfg: dict) -> tuple[pd.DataFrame, dict, dict]:
    """Return the comparison table, measured statistics and synthetic statistics."""
    shape = load_household_shape()
    measured_summer = cohort_profile(shape, "up", "summer")
    measured_winter = cohort_profile(shape, "up", "winter")
    uplift = summer_winter_uplift(shape, "up")
    households = _households(cfg)

    index, ambient, pv = design_hot_inputs(cfg)
    synthetic_summer = household_profile(cfg, index, ambient, households)
    winter_index, winter_ambient = _winter_inputs(cfg)
    synthetic_winter = household_profile(cfg, winter_index, winter_ambient, households)

    measured_ac = cohort_profile(shape, "pune_city_ac", "summer")
    measured_non_ac = cohort_profile(shape, "pune_city_non_ac", "summer")
    measured_ac_uplift = float(
        measured_ac.loc[list(NIGHT_BLOCKS)].mean() - measured_non_ac.loc[list(NIGHT_BLOCKS)].mean()
    )

    table = pd.DataFrame(
        {
            "block": np.arange(96),
            "clock": [_label(b) for b in range(96)],
            "measured_up_summer_kw": measured_summer.to_numpy(),
            "measured_up_winter_kw": measured_winter.to_numpy(),
            "synthetic_summer_kw": synthetic_summer.to_numpy(),
            "synthetic_winter_kw": synthetic_winter.to_numpy(),
        }
    )
    measured_stats = {
        "summer": _stats(measured_summer),
        "winter": _stats(measured_winter),
        "uplift": uplift,
        "ac_uplift_night_kw": measured_ac_uplift,
        "ac_uplift_21h_kw": float(measured_ac.loc[84] - measured_non_ac.loc[84]),
    }
    synthetic_stats = {
        "summer": _stats(synthetic_summer),
        "winter": _stats(synthetic_winter),
        "shape_rmse_normalised": float(
            np.sqrt(
                np.mean((normalise(synthetic_summer).to_numpy() - normalise(measured_summer).to_numpy()) ** 2)
            )
        ),
        "high_ac_peak_kva": _high_ac_peak(cfg, index, ambient, pv),
    }
    return table, measured_stats, synthetic_stats


def plot(table: pd.DataFrame, measured: dict, synthetic: dict) -> None:
    hours = table["block"].to_numpy() / 4.0
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.5))
    measured_colour = "#111111"
    synthetic_colour = "#1f6fb4"
    axes[0].plot(
        hours, table["measured_up_summer_kw"], color=measured_colour, lw=1.8, label="Measured eMARC UP"
    )
    axes[0].plot(
        hours,
        table["synthetic_summer_kw"],
        color=synthetic_colour,
        lw=1.8,
        ls="--",
        label="Synthetic generator",
    )
    axes[0].set(
        title="Summer, household kW per household", xlabel="hour of day", ylabel="kW/HH", xlim=(0, 24)
    )
    axes[0].grid(alpha=0.3)

    axes[1].plot(
        hours, table["measured_up_winter_kw"], color=measured_colour, lw=1.8, label="Measured eMARC UP"
    )
    axes[1].plot(
        hours,
        table["synthetic_winter_kw"],
        color=synthetic_colour,
        lw=1.8,
        ls="--",
        label="Synthetic generator",
    )
    axes[1].set(
        title=(
            f"Winter, household kW per household\n"
            f"(synthetic {WINTER_TMIN_C:.0f}-{WINTER_TMAX_C:.0f} °C ambient)"
        ),
        xlabel="hour of day",
        ylabel="kW/HH",
        xlim=(0, 24),
    )
    axes[1].grid(alpha=0.3)

    axes[2].plot(
        hours, normalise(table["measured_up_summer_kw"]), color=measured_colour, lw=1.8, label="Measured"
    )
    axes[2].plot(
        hours,
        normalise(table["synthetic_summer_kw"]),
        color=synthetic_colour,
        lw=1.8,
        ls="--",
        label="Synthetic",
    )
    axes[2].set(
        title=f"Normalised summer shape\nRMSE {synthetic['shape_rmse_normalised']:.3f}",
        xlabel="hour of day",
        ylabel="fraction of peak",
        xlim=(0, 24),
    )
    axes[2].grid(alpha=0.3)
    for axis in axes:
        axis.legend(loc="upper left", fontsize=8)
    fig.suptitle(
        "MEASURED eMARC Uttar Pradesh vs SYNTHETIC DT-REF generator (households only, #94)", fontsize=11
    )
    fig.tight_layout()
    root = repo_root()
    (root / OUT_FIG).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(root / OUT_FIG, dpi=150)
    plt.close(fig)


def write_doc(cfg: dict, measured: dict, synthetic: dict, threshold: dict, record: dict) -> None:
    owners = appliance_owner_counts(cfg, "DT-REF")
    household = record["household_model"]
    alternative_row = household["measured_level_alternative"]
    target_kva = record["target"]["dt_ref_calib_peak_p50_kva"]
    implied_ratio = household["implied"]["ratio_to_measured_night"]
    alternative_kva = alternative_row["mean_daily_peak_kva"]
    alternative_pu = alternative_row["mean_daily_peak_pu"]
    households = _households(cfg)
    ac_households = owners["household_middle_income"] + owners["household_higher_use"]
    up = measured["uplift"]
    lines = [
        "# Household shape check: measured eMARC vs synthetic generator (#94)",
        "",
        "**MEASURED** rows are Prayas eMARC household measurements (Uttar Pradesh cohorts, 2018-2019). "
        "**SYNTHETIC** rows are `dtg.simulator.loads.generate_loads` output and are model output, not "
        "field data.",
        "",
        "## Sources",
        "",
        '- Prayas, Energy Group, 2021, "Processed data", https://doi.org/10.7910/DVN/YJ5SP1, '
        "Harvard Dataverse, V1, CC0 1.0, accessed 2026-10-21. 139 whole-house (mainline) deployments; "
        "Uttar Pradesh cohorts: Gonda (17 households in summer) and Kanpur rural (19).",
        "- CLASP and Bureau of Energy Efficiency (BEE), *Residential Energy Consumption Patterns and "
        "Appliance Ownership in India: Insights from a 2024 Household Survey*, 2025/26, n = 4,321, "
        "https://www.clasp.ngo/research/all/residential-appliance-energy-consumption-survey-india/, "
        "accessed 2026-10-21 (Composite climate zone: AC 14.0 %, air cooler 19 %).",
        "- Open-Meteo historical weather API (ERA5 reanalysis, CC BY 4.0), accessed 2026-10-21, for the "
        "night temperatures behind the cooling-threshold check.",
        "- Design-hot summer days: committed Lucknow reanalysis weather. Winter ambient is **synthetic** "
        f"(half-cosine {WINTER_TMIN_C:.0f}-{WINTER_TMAX_C:.0f} °C, {WINTER_DAYS} days), because the "
        "repository has no winter weather record.",
        "",
        "## Headline comparison",
        "",
        "| Quantity | Measured eMARC | Synthetic generator | Ratio |",
        "|---|---:|---:|---:|",
        f"| Household night mean (21:00-05:00), summer, kW/HH | {measured['summer']['night_kw']:.3f} | "
        f"{synthetic['summer']['night_kw']:.3f} | "
        f"{synthetic['summer']['night_kw'] / measured['summer']['night_kw']:.2f} |",
        f"| Household evening mean (19:00-23:00), summer, kW/HH | {measured['summer']['evening_kw']:.3f} | "
        f"{synthetic['summer']['evening_kw']:.3f} | "
        f"{synthetic['summer']['evening_kw'] / measured['summer']['evening_kw']:.2f} |",
        f"| Household peak, summer, kW/HH | {measured['summer']['peak_kw']:.3f} "
        f"({_label(measured['summer']['peak_block'])}) | {synthetic['summer']['peak_kw']:.3f} "
        f"({_label(synthetic['summer']['peak_block'])}) | "
        f"{synthetic['summer']['peak_kw'] / measured['summer']['peak_kw']:.2f} |",
        f"| Household night mean, winter, kW/HH | {measured['winter']['night_kw']:.3f} | "
        f"{synthetic['winter']['night_kw']:.3f} | "
        f"{synthetic['winter']['night_kw'] / measured['winter']['night_kw']:.2f} |",
        f"| Summer/winter night uplift | {up['night']:.2f} | "
        f"{synthetic['summer']['night_kw'] / synthetic['winter']['night_kw']:.2f} | - |",
        f"| Normalised summer shape RMSE (96 blocks) | - | {synthetic['shape_rmse_normalised']:.3f} | - |",
        "",
        "The synthetic level is higher than the measured Uttar Pradesh level. eMARC UP households are "
        "rural and Prayas notes in its review of the data that their load pattern is affected by power "
        "cuts, so the measured level is a lower bound for a peri-urban feeder. The DT-REF calibration "
        f"to the {target_kva:g} kVA scenario target in `config/calibration_record.yaml` implies a "
        f"household level about {implied_ratio:.1f} times the measured UP night mean; the record also "
        f"reports the design-hot peak at the measured level ({alternative_kva:.0f} kVA, "
        f"{alternative_pu:.2f} pu). Whether to keep the scenario stress target is a team decision "
        "recorded in `docs/decisions.md`.",
        "",
        "## Air-conditioner and cooler assumptions",
        "",
        f"- AC ownership {value(cfg, 'neighbourhood.ac_ownership_pct'):g} % of all households "
        f"({ac_households} of {households}), BEE/CLASP Composite climate zone.",
        f"- Cooler ownership {value(cfg, 'neighbourhood.cooler_ownership_pct'):g} % of low-income "
        f"households ({owners['household_low_income']}), BEE/CLASP Composite climate zone.",
        f"- Measured Pune-city AC uplift at night: {measured['ac_uplift_night_kw']:.3f} kW/HH over "
        f"non-AC households; at 21:00: {measured['ac_uplift_21h_kw']:.3f} kW/HH. The generator's AC "
        "unit rating (1.5 kW) is a nameplate value and its cooling load is not calibrated to this "
        "uplift, so an AC-heavy mix overstates measured cooling demand.",
        "- `scenarios/high_ac.yaml` keeps the pre-#94 mix (38.1 % AC, all low-income households with a "
        f"cooler) as a sensitivity. Its design-hot mean peak is {synthetic['high_ac_peak_kva']:.0f} kVA "
        f"at the #94 household level, against {target_kva:g} kVA for the BEE mix.",
        "",
        "## Cooling-threshold check",
        "",
        f"Single-kink fit of Pune-city AC household night load against ERA5 night-mean temperature: "
        f"the load starts rising above **{threshold['t0_c']:.1f} °C** night mean "
        f"(slope {threshold['slope_kw_per_c']:.3f} kW/K/HH, RMSE {threshold['rmse_kw']:.3f} kW, "
        f"{threshold['days']} days).",
        "",
        "| Night mean temperature | Mean night load, kW/HH |",
        "|---|---:|",
    ]
    for band, mean_kw in threshold["bands"].items():
        lines.append(f"| {band} °C | {mean_kw:.3f} |")
    lines += [
        "",
        "The config keeps the single ambient threshold at "
        f"{value(cfg, 'load_model.cooling_t_threshold_c'):g} °C, inside the observed 22-28 °C transition "
        "band. The review prior of about 28 °C is not reproduced by the processed files with this "
        "definition (night-mean outdoor temperature), and the generator has one threshold for all hours, "
        "not a separate night one.",
        "",
        "## Limitations",
        "",
        "- eMARC Uttar Pradesh households are rural and power-cut-affected; the reference neighbourhood "
        "is peri-urban. The measured level is a lower bound, not a local measurement.",
        "- The generator has a single annual diurnal shape and no winter base profile: the winter panel "
        "uses synthetic weather and only checks the level response, not a weather-driven winter shape.",
        "- Households without an AC or cooler carry the base shape only; fans are implicitly inside the "
        "fitted base shape, so a fan-only household is not separately modelled.",
        "- The AC unit rating is a nameplate placeholder; only the ownership shares come from the survey.",
        "- The fitted base shape is fitted to the measured *total* summer household load, which already "
        "contains the measured cooling and fan use; the generator then adds its own modelled cooling on "
        "top. That double counting is why the synthetic night/day contrast is deeper than the measured "
        "one (normalised RMSE above). The level is set by the 245 kVA calibration, so the absolute "
        "comparison is not affected by it.",
        "",
        "![Measured vs synthetic household shape](fig/household_shape.png)",
        "",
        "Regenerate with `python scripts/compare_household_shape.py` (or `make compare-loads`).",
        "",
    ]
    root = repo_root()
    path = root / OUT_DOC
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    cfg = load_assumptions()
    table, measured, synthetic = build(cfg)
    plot(table, measured, synthetic)
    write_doc(cfg, measured, synthetic, ac_night_threshold(), load_calibration_record())
    root = repo_root()
    print(f"wrote {OUT_DOC} and {OUT_FIG}")
    print(
        f"measured summer night {measured['summer']['night_kw']:.3f} kW/HH vs synthetic "
        f"{synthetic['summer']['night_kw']:.3f} kW/HH; normalised shape RMSE "
        f"{synthetic['shape_rmse_normalised']:.3f}"
    )
    print(f"figure: {(root / OUT_FIG).relative_to(root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
