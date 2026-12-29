"""Evidence table for the Prototype Round submission (#191 follow-up).

Every figure the deck and the form quote for impact, transformer life, economics and the target site is
computed here from committed files. Nothing is typed by hand. Sources:

* ``results/headline.csv`` and ``results/headline_vs_no_control.csv`` (the committed ``results-v2`` grid),
* ``results/economics.csv`` (the benefit/cost model),
* ``data/real_optional/esmi_outage_fit.json`` (the Prayas ESMI outage fit; real published data).

The report answers four questions a judge can ask:

1. **Where does DT Guardian beat the simple baselines?** For each scenario it compares DT Guardian with the
   best of ``fixed_threshold``, ``tariff_dr`` and ``battery_only`` on the primary metric (essential unserved
   energy) and on the modelled winding hot-spot.
2. **How much transformer life does it retain?** Modelled loss of life over each run, against no control and
   against the best simple baseline. Unfavourable cases are kept.
3. **Does the resilience tier pay back, and where?** The committed break-even in long-outage days a year
   against the long-outage frequency measured at each class of site in the ESMI data.
4. **What does the battery management add over a time-of-use signal?** The paired difference on the stress
   outage case.

Run from the repository root::

    make evidence        # or: PYTHONPATH=src .venv/bin/python scripts/evidence_report.py

Outputs are generated, never hand-edited. SYNTHETIC: the simulation results are synthetic. The ESMI outage
frequency is real published data, but it describes 2014-2015 monitoring sites, not a specific DT.
"""

from __future__ import annotations

import csv
import json
import math
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from dtg.config import repo_root
from dtg.experiments._common import (
    csv_text,
    release_version_from_sources,
    text_sha256,
)

BANNER = "SYNTHETIC simulation results on real weather; ESMI outage frequency is real published data."
STRESS = "outage_6h_30kwh_busbar"
HOT = "hot_evening"
HEATWAVE = "heatwave_2024"
OVERLOADED = "overloaded_1p5"
LEGACY = "legacy_dt"
BASELINES: tuple[str, ...] = ("fixed_threshold", "tariff_dr", "battery_only")
DAYS_PER_YEAR = 365.25
LONG_OUTAGE_MIN = 180  # the ESMI fit reports the share of site-days with an outage longer than 3 h

SOURCE_FILES: tuple[str, ...] = (
    "results/headline.csv",
    "results/headline_vs_no_control.csv",
    "results/economics.csv",
    "data/real_optional/esmi_outage_fit.json",
)
MANIFESTS: tuple[str, ...] = (
    "results/manifest.json",
    "results/economics_manifest.json",
)

EVIDENCE_COLUMNS: tuple[str, ...] = (
    "section",
    "key",
    "scenario",
    "controller",
    "value",
    "unit",
    "comparator",
    "comparator_value",
    "note",
)


class MissingEvidence(RuntimeError):
    """Raised when a committed source is absent, so no figure is produced from a partial input."""


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise MissingEvidence(f"{path} is missing")
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _num(value: str | float | None) -> float:
    if value is None or value == "":
        return math.nan
    try:
        return float(value)
    except (TypeError, ValueError):
        return math.nan


def _cell(rows: Sequence[Mapping[str, str]], scenario: str, controller: str, column: str) -> float:
    """Return one metric cell; exactly one row must match."""
    found = [r for r in rows if r["scenario"] == scenario and r["controller"] == controller]
    if len(found) != 1:
        raise MissingEvidence(f"{scenario}/{controller}: expected one row, found {len(found)}")
    return _num(found[0].get(column))


def _pct_change(better: float, reference: float) -> float:
    """Signed change of ``better`` against ``reference`` as a percentage; NaN when the reference is zero."""
    if not math.isfinite(better) or not math.isfinite(reference) or reference == 0.0:
        return math.nan
    return 100.0 * (reference - better) / reference


def _fmt(value: float, decimals: int) -> str:
    return "n/a" if not math.isfinite(value) else f"{value:.{decimals}f}"


# --------------------------------------------------------------------------------------------
# 1. Where DT Guardian beats the simple baselines
# --------------------------------------------------------------------------------------------
def margin_rows(headline: Sequence[Mapping[str, str]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    scenarios = sorted({r["scenario"] for r in headline})
    for scenario in scenarios:
        eens = _cell(headline, scenario, "dt_guardian", "essential_eens_kwh")
        hot = _cell(headline, scenario, "dt_guardian", "max_hot_spot_c")
        base_eens = {c: _cell(headline, scenario, c, "essential_eens_kwh") for c in BASELINES}
        base_hot = {c: _cell(headline, scenario, c, "max_hot_spot_c") for c in BASELINES}
        best_eens_ctrl = min(base_eens, key=lambda c: base_eens[c])
        best_hot_ctrl = min(base_hot, key=lambda c: base_hot[c])
        rows.append(
            {
                "section": "margin",
                "key": "essential_eens_vs_best_baseline",
                "scenario": scenario,
                "controller": "dt_guardian",
                "value": eens,
                "unit": "kWh",
                "comparator": best_eens_ctrl,
                "comparator_value": base_eens[best_eens_ctrl],
                "note": "lower is better; the best of fixed_threshold, tariff_dr and battery_only",
            }
        )
        rows.append(
            {
                "section": "margin",
                "key": "essential_eens_cut_vs_best_baseline_pct",
                "scenario": scenario,
                "controller": "dt_guardian",
                "value": _pct_change(eens, base_eens[best_eens_ctrl]),
                "unit": "%",
                "comparator": best_eens_ctrl,
                "comparator_value": base_eens[best_eens_ctrl],
                "note": "reduction against the best simple baseline; negative means the baseline is better",
            }
        )
        rows.append(
            {
                "section": "margin",
                "key": "max_hot_spot_vs_best_baseline",
                "scenario": scenario,
                "controller": "dt_guardian",
                "value": hot,
                "unit": "°C",
                "comparator": best_hot_ctrl,
                "comparator_value": base_hot[best_hot_ctrl],
                "note": "lower is better; the best of fixed_threshold, tariff_dr and battery_only",
            }
        )
    return rows


def scenarios_with_clear_margin(
    rows: Sequence[Mapping[str, Any]], key: str, *, min_abs: float, min_pct: float
) -> dict[str, list[str]]:
    """Split scenarios into those where DT Guardian clearly beats the best baseline and the rest."""
    clear: list[str] = []
    not_clear: list[str] = []
    for row in rows:
        if row["key"] != key:
            continue
        change = _pct_change(row["value"], row["comparator_value"])
        gain = row["comparator_value"] - row["value"]
        if math.isfinite(change) and gain >= min_abs and change >= min_pct:
            clear.append(row["scenario"])
        else:
            not_clear.append(row["scenario"])
    return {"clear": clear, "not_clear": not_clear}


# --------------------------------------------------------------------------------------------
# 2. Transformer life retained
# --------------------------------------------------------------------------------------------
LIFE_SCENARIOS: tuple[str, ...] = (HOT, HEATWAVE, OVERLOADED, LEGACY, "outage_4h", STRESS)


def life_rows(headline: Sequence[Mapping[str, str]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for scenario in LIFE_SCENARIOS:
        lol = _cell(headline, scenario, "dt_guardian", "loss_of_life_h")
        none = _cell(headline, scenario, "no_control", "loss_of_life_h")
        bases = {c: _cell(headline, scenario, c, "loss_of_life_h") for c in BASELINES}
        best = min(bases, key=lambda c: bases[c])
        rows.append(
            {
                "section": "life",
                "key": "loss_of_life_reduction_vs_no_control_pct",
                "scenario": scenario,
                "controller": "dt_guardian",
                "value": _pct_change(lol, none),
                "unit": "%",
                "comparator": "no_control",
                "comparator_value": none,
                "note": f"modelled loss of life over the run; positive is better; dt_guardian {lol:.4f} h",
            }
        )
        rows.append(
            {
                "section": "life",
                "key": "loss_of_life_reduction_vs_best_baseline_pct",
                "scenario": scenario,
                "controller": "dt_guardian",
                "value": _pct_change(lol, bases[best]),
                "unit": "%",
                "comparator": best,
                "comparator_value": bases[best],
                "note": "modelled loss of life over the run; positive is better; "
                f"dt_guardian {lol:.4f} h; negative means the baseline retains more life",
            }
        )
    return rows


# --------------------------------------------------------------------------------------------
# 3. Economics against measured outage frequency
# --------------------------------------------------------------------------------------------
def break_even_days(econ: Sequence[Mapping[str, str]]) -> dict[str, float]:
    """Return the committed break-even and the resilience cost from the bridge segment."""
    bridge = [r for r in econ if r["segment"] == "bridge"]
    if len(bridge) != 1:
        raise MissingEvidence("results/economics.csv: expected one 'bridge' row")
    row = bridge[0]
    return {
        "break_even_long_outage_days_per_year": _num(row.get("break_even_outage_days_per_year")),
        "resilience_annual_inr": _num(row.get("resilience_annual_inr_point")),
        "resilience_value_inr_year": _num(row.get("resilience_value_inr_year_point")),
        "resilience_run_days": 3.0,  # the committed stress pair is a 3-day run
    }


def esmi_long_outage_days(fit: Mapping[str, Any]) -> dict[str, dict[str, float]]:
    """Return long-outage days a year for every site class in the ESMI fit."""
    out: dict[str, dict[str, float]] = {}
    for name, block in fit["classes"].items():
        share = block["events"].get("site_day_share_with_gt_3h")
        if share is None:
            continue
        out[name] = {
            "sites": float(block["sites"]),
            "share_of_days_with_outage_over_3h": float(share),
            "long_outage_days_per_year": DAYS_PER_YEAR * float(share),
        }
    return out


def economics_rows(econ: Sequence[Mapping[str, str]], fit: Mapping[str, Any]) -> list[dict[str, Any]]:
    be = break_even_days(econ)
    rows: list[dict[str, Any]] = [
        {
            "section": "economics",
            "key": "break_even_long_outage_days_per_year",
            "scenario": STRESS,
            "controller": "",
            "value": be["break_even_long_outage_days_per_year"],
            "unit": "days per year",
            "comparator": "",
            "comparator_value": math.nan,
            "note": "annual cost of the resilience tier divided by the value of one committed "
            "6-hour stress-outage day",
        },
        {
            "section": "economics",
            "key": "resilience_annual_cost_inr",
            "scenario": STRESS,
            "controller": "",
            "value": be["resilience_annual_inr"],
            "unit": "INR per year",
            "comparator": "",
            "comparator_value": math.nan,
            "note": "a floor: battery maintenance, insurance and replacement are excluded",
        },
    ]
    for name, block in sorted(esmi_long_outage_days(fit).items()):
        rows.append(
            {
                "section": "economics",
                "key": f"esmi_long_outage_days_per_year_{name}",
                "scenario": "",
                "controller": "",
                "value": block["long_outage_days_per_year"],
                "unit": "days per year",
                "comparator": name,
                "note": f"{int(block['sites'])} ESMI sites; share of site-days with an outage longer "
                "than 180 min, times 365.25; 2014-2015 monitoring data",
                "comparator_value": block["share_of_days_with_outage_over_3h"],
            }
        )
    return rows


# --------------------------------------------------------------------------------------------
# 4. What battery management adds over a time-of-use signal
# --------------------------------------------------------------------------------------------
def battery_rows(headline: Sequence[Mapping[str, str]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for scenario in sorted({r["scenario"] for r in headline}):
        none = _cell(headline, scenario, "no_control", "essential_eens_kwh")
        if none <= 0.0:
            continue  # only scenarios where something is unserved can show a resilience gain
        tariff = _cell(headline, scenario, "tariff_dr", "essential_eens_kwh")
        battery = _cell(headline, scenario, "battery_only", "essential_eens_kwh")
        dtg = _cell(headline, scenario, "dt_guardian", "essential_eens_kwh")
        rows.append(
            {
                "section": "battery",
                "key": "essential_eens_kwh",
                "scenario": scenario,
                "controller": "tariff_dr",
                "value": tariff,
                "unit": "kWh",
                "comparator": "no_control",
                "comparator_value": none,
                "note": "a time-of-use signal with the same battery; it does not manage the battery",
            }
        )
        rows.append(
            {
                "section": "battery",
                "key": "essential_eens_kwh",
                "scenario": scenario,
                "controller": "battery_only",
                "value": battery,
                "unit": "kWh",
                "comparator": "no_control",
                "comparator_value": none,
                "note": "the battery alone, with no load control",
            }
        )
        rows.append(
            {
                "section": "battery",
                "key": "essential_eens_kwh",
                "scenario": scenario,
                "controller": "dt_guardian",
                "value": dtg,
                "unit": "kWh",
                "comparator": "battery_only",
                "comparator_value": battery,
                "note": "battery management and load control together",
            }
        )
    return rows


# --------------------------------------------------------------------------------------------
# 5. Does the resilience gain hold across random worlds? (paired Monte Carlo)
# --------------------------------------------------------------------------------------------
MC_DIR = "results/mc"
MC_METRIC = "essential_eens_kwh"
MC_COMPARATORS: tuple[str, ...] = ("no_control", "tariff_dr", "battery_only")


def mc_rows(root: Path) -> list[dict[str, Any]]:
    """Return one row per family and comparator from a committed Monte Carlo run.

    Reuses the harness's own pairing, direction and bootstrap helpers, so the figures here cannot drift
    from ``results/mc/summary.md``. Returns nothing when the run has not been committed.
    """
    samples = root / MC_DIR / "samples.csv"
    if not samples.is_file():
        return []
    from dtg.experiments import montecarlo as MC

    with samples.open(newline="", encoding="utf-8") as handle:
        typed: list[dict[str, Any]] = []
        for row in csv.DictReader(handle):
            row["sample"] = int(row["sample"])  # the pairing keys on integer sample ids
            row[MC_METRIC] = float(row[MC_METRIC])
            typed.append(row)
        index = MC._index(typed)  # noqa: SLF001 - pairing index shared in-package
    rows: list[dict[str, Any]] = []
    for family in sorted({f for f, _c in index}):
        candidate = index.get((family, MC.CANDIDATE), {})
        for other in MC_COMPARATORS:
            reference = index.get((family, other), {})
            a, b = MC._aligned(candidate, reference, MC_METRIC)  # noqa: SLF001
            if a.size == 0:
                continue
            improvement = MC._improvement(a, b, MC_METRIC)  # noqa: SLF001
            lo, hi = MC.bootstrap_ci(improvement, "median")
            rows.append(
                {
                    "section": "montecarlo",
                    "key": "wins",
                    "scenario": family,
                    "controller": other,
                    "value": float((improvement > 0).sum()),
                    "unit": "samples",
                    "comparator": MC.CANDIDATE,
                    "comparator_value": float(a.size),
                    "note": f"vs {other}; {MC_METRIC}; samples where DT Guardian is strictly better; "
                    f"ties {int((improvement == 0).sum())}, losses {int((improvement < 0).sum())}",
                }
            )
            rows.append(
                {
                    "section": "montecarlo",
                    "key": "win_rate",
                    "scenario": family,
                    "controller": other,
                    "value": float((improvement > 0).mean()),
                    "unit": "share of samples",
                    "comparator": MC.CANDIDATE,
                    "comparator_value": float(a.size),
                    "note": f"vs {other}; {MC_METRIC}; ties are not wins",
                }
            )
            rows.append(
                {
                    "section": "montecarlo",
                    "key": "median_improvement",
                    "scenario": family,
                    "controller": other,
                    "value": float(np.median(improvement)),
                    "unit": "kWh",
                    "comparator": MC.CANDIDATE,
                    "comparator_value": float(a.size),
                    "note": f"vs {other}; {MC_METRIC}; 95 % bootstrap CI [{lo:.3f}, {hi:.3f}]",
                }
            )
    return rows


# --------------------------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------------------------
def _lookup(rows: Sequence[Mapping[str, Any]], **where: str) -> dict[str, Any]:
    found = [r for r in rows if all(r.get(field) == value for field, value in where.items())]
    if len(found) != 1:
        raise MissingEvidence(f"expected one evidence row for {where}, found {len(found)}")
    return found[0]


def render_markdown(rows: Sequence[Mapping[str, Any]], sources: Mapping[str, Any]) -> str:
    m = _lookup(rows, key="essential_eens_vs_best_baseline", scenario=STRESS)
    stress_cut = _pct_change(m["value"], m["comparator_value"])
    split = scenarios_with_clear_margin(rows, "essential_eens_vs_best_baseline", min_abs=1.0, min_pct=5.0)
    hot_split = scenarios_with_clear_margin(rows, "max_hot_spot_vs_best_baseline", min_abs=2.0, min_pct=0.0)
    n_scen = len(split["clear"]) + len(split["not_clear"])
    hot_n = len(hot_split["clear"])
    life_hot = _lookup(rows, key="loss_of_life_reduction_vs_no_control_pct", scenario=HOT)
    life_heat = _lookup(rows, key="loss_of_life_reduction_vs_no_control_pct", scenario=HEATWAVE)
    life_over = _lookup(rows, key="loss_of_life_reduction_vs_no_control_pct", scenario=OVERLOADED)
    life_hot_base = _lookup(rows, key="loss_of_life_reduction_vs_best_baseline_pct", scenario=HOT)
    life_heat_base = _lookup(rows, key="loss_of_life_reduction_vs_best_baseline_pct", scenario=HEATWAVE)
    life_over_base = _lookup(rows, key="loss_of_life_reduction_vs_best_baseline_pct", scenario=OVERLOADED)
    life_4h = _lookup(rows, key="loss_of_life_reduction_vs_no_control_pct", scenario="outage_4h")
    life_legacy_base = _lookup(rows, key="loss_of_life_reduction_vs_best_baseline_pct", scenario=LEGACY)
    be = _lookup(rows, key="break_even_long_outage_days_per_year")
    cost = _lookup(rows, key="resilience_annual_cost_inr")
    unserved_n = len(
        {
            r["scenario"]
            for r in rows
            if r["section"] == "battery" and r["controller"] == "tariff_dr" and r["comparator_value"] > 0.0
        }
    )
    tar = _lookup(rows, key="essential_eens_kwh", scenario=STRESS, controller="tariff_dr")
    bat = _lookup(rows, key="essential_eens_kwh", scenario=STRESS, controller="battery_only")
    dtg = _lookup(rows, key="essential_eens_kwh", scenario=STRESS, controller="dt_guardian")
    esmi = {r["comparator"]: r for r in rows if r["key"].startswith("esmi_")}

    lines = [
        "# Submission evidence (generated)",
        "",
        "<!-- Generated by `make evidence` (scripts/evidence_report.py, dtg.experiments.evidence). "
        "Do not edit by hand. -->",
        "",
        f"**{BANNER}**",
        "",
        "Every figure below is computed from the committed source files named in the manifest. "
        "Unfavourable results are kept.",
        "",
        "## 1. Where DT Guardian beats the simple baselines",
        "",
        "The comparison is against the best of `fixed_threshold`, `tariff_dr` and `battery_only` in the "
        "same scenario. A clear margin on essential unserved energy means at least 1 kWh and 5 % better "
        "than that best baseline.",
        "",
        f"- Essential unserved energy: a clear margin in **{len(split['clear'])} of {n_scen}** scenarios"
        + (f" ({', '.join(f'`{s}`' for s in split['clear'])})" if split["clear"] else "")
        + f". Energy goes unserved without control in {unserved_n} of {n_scen} scenarios. "
        "In a short outage a battery on its own already keeps the critical bus supplied, so the margin "
        "there is not clear; the long outage is where managing the battery and the load together "
        "matters.",
        f"- Maximum winding hot-spot: a clear margin (at least 2 °C) in **{hot_n} of {n_scen}** scenarios. "
        "On the thermal measure the simple baselines come close.",
        f"- Stress outage (`{STRESS}`): essential unserved energy "
        f"{_fmt(m['comparator_value'], 1)} kWh with `{m['comparator']}`, the best simple baseline, against "
        f"**{_fmt(m['value'], 1)} kWh** with DT Guardian, a **{_fmt(stress_cut, 1)} % reduction**. "
        "Against no control at all the reduction is larger.",
        "",
        "## 2. What battery management adds",
        "",
        f"On `{STRESS}`, every controller has the same 30 kWh battery.",
        "",
        "| Controller | Essential unserved energy (kWh) | What it does with the battery |",
        "|---|---:|---|",
        f"| `no_control` | {_fmt(tar['comparator_value'], 1)} | nothing |",
        f"| `tariff_dr` | {_fmt(tar['value'], 1)} | shifts load by time of day; does not manage the "
        "battery |",
        f"| `battery_only` | {_fmt(bat['value'], 1)} | holds reserve; no load control |",
        f"| `dt_guardian` | **{_fmt(dtg['value'], 1)}** | shifts load and holds reserve together |",
        "",
        "## 3. Transformer life retained",
        "",
        "Modelled loss of life over the run under the stated thermal profile and ageing model. "
        "It is a model estimate, not a measured life extension.",
        "",
        "| Scenario | Reduction vs no control | Reduction vs best simple baseline |",
        "|---|---:|---:|",
        f"| `{HOT}` | {_fmt(life_hot['value'], 1)} % | {_fmt(life_hot_base['value'], 1)} % |",
        f"| `{HEATWAVE}` | {_fmt(life_heat['value'], 1)} % | {_fmt(life_heat_base['value'], 1)} % |",
        f"| `{OVERLOADED}` | {_fmt(life_over['value'], 1)} % | {_fmt(life_over_base['value'], 1)} % |",
        f"| `outage_4h` | {_fmt(life_4h['value'], 1)} % | |",
        f"| `{LEGACY}` (vs best baseline) | | {_fmt(life_legacy_base['value'], 1)} % |",
        "",
        "A negative value means the comparator retains more life. `outage_4h` and `legacy_dt` are "
        "reported although they do not favour DT Guardian.",
        "",
        "## 4. Where the resilience tier pays back",
        "",
        f"- Annual cost of the resilience tier: **₹{_fmt(cost['value'], 0)}** (a floor).",
        f"- Break-even: **{_fmt(be['value'], 1)} six-hour outage days a year**.",
        "- Long-outage days a year measured in the Prayas ESMI data (2014-2015), by site class:",
        "",
        "| Site class | Sites | Days a year with an outage over 3 h | Above the break-even? |",
        "|---|---:|---:|---|",
    ]
    for name, row in sorted(esmi.items(), key=lambda item: item[1]["value"]):
        above = "yes" if row["value"] > be["value"] else "no"
        lines.append(f"| {name} | {row['note'].split(' ')[0]} | {_fmt(row['value'], 0)} | {above} |")
    lines += [
        "",
        "The break-even is counted in six-hour outage days and the measured frequency in days with an "
        "outage over three hours, so the comparison is approximate. The ESMI sites are monitoring "
        "locations, not the reference transformer.",
        "",
        "## Sources",
        "",
    ]
    for name, sha in sources.items():
        lines.append(f"- `{name}` (sha256 `{sha[:16]}…`)")
    return "\n".join(lines) + "\n"


def build(root: Path | None = None) -> tuple[str, str, dict[str, Any]]:
    """Return ``(markdown, csv, manifest)``. No files are written and no timestamp is added."""
    root = root or repo_root()
    headline = _read_csv(root / "results/headline.csv")
    econ = _read_csv(root / "results/economics.csv")
    fit_path = root / "data/real_optional/esmi_outage_fit.json"
    if not fit_path.is_file():
        raise MissingEvidence(f"{fit_path} is missing")
    fit = json.loads(fit_path.read_text(encoding="utf-8"))

    rows = margin_rows(headline) + life_rows(headline) + economics_rows(econ, fit)
    rows += battery_rows(headline)
    rows += mc_rows(root)

    sources = {
        name: text_sha256((root / name).read_text(encoding="utf-8"))
        for name in SOURCE_FILES
        if (root / name).is_file()
    }
    source_manifests = [
        json.loads((root / name).read_text(encoding="utf-8"))
        for name in (*MANIFESTS, "results/mc/manifest.json")
        if (root / name).is_file()
    ]
    results_version = release_version_from_sources(source_manifests)

    try:
        git_sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True, stderr=subprocess.DEVNULL
        ).strip()
        dirty = bool(
            subprocess.check_output(
                ["git", "status", "--porcelain", "--", ".", ":!results"], cwd=root, text=True
            ).strip()
        )
    except (OSError, subprocess.CalledProcessError):
        git_sha, dirty = None, True

    markdown = render_markdown(rows, sources)
    csv_out = csv_text(EVIDENCE_COLUMNS, [[str(r.get(c, "")) for c in EVIDENCE_COLUMNS] for r in rows])
    manifest: dict[str, Any] = {
        "generator": "dtg.experiments.evidence",
        "synthetic": True,
        "banner": BANNER,
        "sources": sources,
        "git_dirty": dirty,
        "outputs": {
            "evidence.md": text_sha256(markdown),
            "evidence.csv": text_sha256(csv_out),
        },
        "rows": rows,
    }
    if git_sha:
        manifest["git_sha"] = git_sha
    if results_version:
        manifest["results_version"] = results_version
    for src in source_manifests:
        if src.get("git_dirty"):
            manifest["git_dirty"] = True
    return markdown, csv_out, manifest


def main() -> int:
    root = repo_root()
    markdown, csv_out, manifest = build(root)
    out = root / "results"
    (out / "evidence.md").write_text(markdown, encoding="utf-8")
    (out / "evidence.csv").write_text(csv_out, encoding="utf-8")
    (out / "evidence_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {out / 'evidence.md'}, evidence.csv, evidence_manifest.json ({len(manifest['rows'])} rows)")
    return 0
