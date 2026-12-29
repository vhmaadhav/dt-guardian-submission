"""Regenerate the generated blocks in docs/assumptions.md.

Two blocks are generated:

- the assumptions table, from ``config/assumptions.yaml`` (between the TABLE markers);
- the tuning record, from ``config/calibration_record.yaml`` written by ``scripts/calibrate_loads.py``
  (between the TUNING markers).

Usage:
    python scripts/gen_assumptions_md.py           # rewrite both blocks in place
    python scripts/gen_assumptions_md.py --check   # exit 1 if either block is out of date
"""

import argparse
import sys
from pathlib import Path
from typing import Any

from dtg.config import TIERS, iter_leaves, load_assumptions, load_calibration_record

DOC_PATH = Path(__file__).resolve().parents[1] / "docs" / "assumptions.md"
BEGIN = "<!-- BEGIN TABLE -->"
END = "<!-- END TABLE -->"
TUNING_BEGIN = "<!-- BEGIN TUNING -->"
TUNING_END = "<!-- END TUNING -->"
HEADER = ["Parameter", "Value", "Range", "Unit", "Source", "Tier", "Calibrated", "Note"]


def _cell(item: object) -> str:
    if isinstance(item, bool):
        return "true" if item else "false"
    if item is None:
        return "-"
    return str(item).replace("|", "\\|")


def _range(item: object) -> str:
    if item is None:
        return "-"
    lo, hi = item
    return f"[{_cell(lo)}, {_cell(hi)}]"


def tier_summary(cfg: dict) -> str:
    """Return the one-line count of leaves by evidence tier, for the top of the generated table."""
    counts = {tier: 0 for tier in TIERS}
    untiered = 0
    total = 0
    for _, leaf in iter_leaves(cfg):
        total += 1
        tier = leaf.get("tier")
        if tier is None:
            untiered += 1
        else:
            counts[tier] += 1
    parts = [f"{tier} {counts[tier]}" for tier in TIERS]
    if untiered:
        parts.append(f"untiered {untiered}")
    return f"Leaves by evidence tier ({total} in total): " + ", ".join(parts) + "."


def render_table(cfg: dict) -> str:
    """Return the Markdown table (ending with a newline) for every leaf in ``cfg``.

    The first line counts the leaves by evidence tier.
    """
    lines = [
        tier_summary(cfg),
        "",
        "| " + " | ".join(HEADER) + " |",
        "|" + "|".join("---" for _ in HEADER) + "|",
    ]
    for dotted, leaf in iter_leaves(cfg):
        row = [
            f"`{dotted}`",
            _cell(leaf["value"]),
            _range(leaf["range"]),
            _cell(leaf["unit"]),
            _cell(leaf["source"]),
            _cell(leaf.get("tier")),
            _cell(leaf["calibrated"]),
            _cell(leaf.get("note")),
        ]
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def render_tuning(record: dict[str, Any]) -> str:
    """Return the tuning-record Markdown (ending with a newline) from the calibration record."""
    ref = record["dt_ref_peak"]
    light = record["dt_light_peak"]
    days = record["design_days"]
    out = [
        f"Generated from `config/calibration_record.yaml` by `make calibrate`. Synthetic loads on {days} "
        f"design-hot days (ambient at or above {record['design_hot_tmax_c']:g} °C, observed Lucknow "
        "weather), "
        f"seed `{record['seed']}`.",
        "",
        _table(
            ["Parameter", "Placeholder", "Tuned value", "Calibrated"],
            [
                [f"`{p['name']}`", f"{p['placeholder']:.4f}", f"{p['tuned']:.4f}", _cell(p["calibrated"])]
                for p in record["parameters"]
            ],
        ),
        f"Target: DT-REF mean daily peak {record['target']['dt_ref_calib_peak_p50_kva']:g} kVA. "
        f"DT-LIGHT peak {record['target']['dt_light_uncontrolled_peak_pu']:g} pu (band 0.6 to 0.7).",
        "",
        f"Achieved: DT-REF {ref['mean_daily_peak_kva']:.2f} kVA ({ref['mean_daily_peak_pu']:.3f} pu); "
        f"DT-LIGHT {light['mean_daily_peak_pu']:.3f} pu.",
        "",
        "Peak time of day, DT-REF (local time; days on which the daily peak falls in each 15-minute slot):",
        "",
        _table(
            ["Time", "Days"],
            [[time, str(count)] for time, count in sorted(ref["peak_time_histogram"].items())],
        ),
    ]
    names: list[str] = []
    for row in ref["classes"] + light["classes"]:
        if row["class"] not in names:
            names.append(row["class"])
    ref_by = {row["class"]: row for row in ref["classes"]}
    light_by = {row["class"]: row for row in light["classes"]}
    out += [
        "Share of gross kW at the daily peak step, mean over design-hot days (kVA is not additive; "
        "the kVA column allocates the mean peak in proportion to kW):",
        "",
        _table(
            ["Class", "DT-REF kW", "DT-REF share %", "DT-REF kVA share", "DT-LIGHT kW", "DT-LIGHT share %"],
            [
                [
                    name,
                    _num(ref_by, name, "kw_at_peak", ".1f"),
                    _num(ref_by, name, "share_pct", ".1f"),
                    _num(ref_by, name, "kva_share", ".1f"),
                    _num(light_by, name, "kw_at_peak", ".1f"),
                    _num(light_by, name, "share_pct", ".1f"),
                ]
                for name in names
            ],
        ),
        f"PV netted at the peak: DT-REF {ref['pv_kw_at_peak']:.1f} kW, "
        f"DT-LIGHT {light['pv_kw_at_peak']:.1f} kW.",
        "",
    ]
    household = record.get("household_model")
    if household:
        shape = household["shape"]
        measured = household["measured"]
        implied = household["implied"]
        alternative = household["measured_level_alternative"]
        shares = household["appliance_shares"]
        threshold = household["cooling_threshold"]
        out += [
            "### Measured-data check (#94)",
            "",
            f"Household shape fitted to the measured Prayas eMARC data ({household['measured_source']}) "
            f"by `{household['fitted_by']}`. The generator remains synthetic; the measured column is "
            "the eMARC Uttar Pradesh summer/winter aggregate.",
            "",
            _table(
                ["Quantity", "Measured (eMARC)", "Generator", "Ratio"],
                [
                    [
                        "Household night mean, kW/HH (21:00-05:00, summer)",
                        f"{measured['summer_night_kw']:.3f}",
                        f"{implied['night_kw_per_hh']:.3f}",
                        f"{implied['ratio_to_measured_night']:.2f}",
                    ],
                    [
                        "Household at the DT peak step, kW/HH",
                        "-",
                        f"{implied['peak_step_kw_per_hh']:.3f}",
                        "-",
                    ],
                    [
                        "Summer/winter mean uplift",
                        f"{measured['summer_winter_uplift_mean']:.3f}",
                        "no winter base profile",
                        "-",
                    ],
                    [
                        "Normalised summer shape RMSE",
                        "-",
                        f"{shape['rmse_normalised']:.4f}",
                        "-",
                    ],
                ],
            )
            + "",
            f"AC ownership {shares['ac_ownership_pct']:g} % "
            f"({shares['ac_households']} of {shares['households']} households), coolers "
            f"{shares['cooler_ownership_pct']:g} % ({shares['cooler_households']} low-income households): "
            f"{shares['source']}.",
            "",
            f"Cooling threshold: point value {threshold['point_value_c']:g} °C; measured single-kink "
            f"fit {threshold['fitted_hinge_c']:.1f} °C night mean "
            f"(slope {threshold['fitted_slope_kw_per_c']:.3f} kW/K/HH, {threshold['days']} days). "
            f"{threshold['band_note']}.",
            "",
            f"Target decision: the {record['target']['dt_ref_calib_peak_p50_kva']:g} kVA target is kept as "
            f"the scenario stress level. At the measured household level "
            f"(`neighbourhood.household_scale` {alternative['household_scale']:.2f}) the design-hot peak "
            f"would be {alternative['mean_daily_peak_kva']:.1f} kVA "
            f"({alternative['mean_daily_peak_pu']:.3f} pu).",
            "",
        ]
    return "\n".join(out)


def _num(by_class: dict[str, dict[str, Any]], name: str, key: str, fmt: str) -> str:
    row = by_class.get(name)
    return "-" if row is None else format(row[key], fmt)


def splice_block(doc_text: str, body: str, begin: str, end: str) -> str:
    """Replace the text between ``begin`` and ``end`` markers with ``body``."""
    head, sep, rest = doc_text.partition(begin + "\n")
    if not sep:
        raise ValueError(f"missing marker {begin!r} in {DOC_PATH}")
    _, sep, tail = rest.partition(end)
    if not sep:
        raise ValueError(f"missing marker {end!r} in {DOC_PATH}")
    return f"{head}{begin}\n{body}{end}{tail}"


def splice(doc_text: str, table: str) -> str:
    """Replace the assumptions-table block with ``table``."""
    return splice_block(doc_text, table, BEGIN, END)


def updated_doc(doc_text: str, cfg: dict, record: dict) -> str:
    """Return ``doc_text`` with both generated blocks rendered from ``cfg`` and ``record``."""
    text = splice(doc_text, render_table(cfg))
    return splice_block(text, render_tuning(record), TUNING_BEGIN, TUNING_END)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--check", action="store_true", help="fail if docs/assumptions.md is out of date")
    args = parser.parse_args(argv)

    current = DOC_PATH.read_text(encoding="utf-8")
    updated = updated_doc(current, load_assumptions(), load_calibration_record())
    if args.check:
        if updated != current:
            print(f"{DOC_PATH} is out of date; run `make assumptions`", file=sys.stderr)
            return 1
        return 0
    if updated != current:
        DOC_PATH.write_text(updated, encoding="utf-8")
        print(f"updated {DOC_PATH}")
    else:
        print(f"{DOC_PATH} already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
