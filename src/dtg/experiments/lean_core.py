"""Lean Peri-Urban Core tier: cost by tier and the benefit table from paired runs (#181 section 3 #1).

Three Core tiers are priced from the existing economics leaves (``economics.core_cost`` is called, not
edited): the full DT-REF Core (in-home opt-in relays, pump starters, EVSE controllers), a Lean Core that
drops every in-home relay and keeps the e-rickshaw yard, and a Lean Core that controls only the community
pumps. The benefit columns come from ``results/lean_core_runs.csv``, written by
``scripts/lean_core_runs.py`` when someone runs the simulator on Kaggle. Until that file is committed every
benefit column is NaN and ``benefits_status`` says so.

SYNTHETIC: the benefits are simulated paired runs, not field data. The costs are public list or tender
prices and project assumptions, not quotations. No payback, bankability or affordability-as-tariff claim
is made: the per-household figure is the cost the funder carries, not a resident bill.

No file I/O here. ``scripts/lean_core_report.py`` loads the register and the committed results and writes
the outputs; this module is pure functions and dataclasses so the tables can be tested on toy frames.

Shops are excluded from the connected-household count: the register has no shop count that the Core
tiers price, so the affordability denominator is the three household classes only.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from dtg.config import value
from dtg.experiments import economics as E

SYNTHETIC = (
    "SYNTHETIC: the benefit columns come from simulated paired runs, not field data. Costs are public list "
    "or tender prices and project assumptions, not quotations. No payback or bankability claim is made."
)
BASE_SCENARIO = "hot_evening"
DEFAULT_DAYS = 1
OPT_IN_SHARE_KEYS = (
    "neighbourhood.low_income_opt_in_share_pct",
    "neighbourhood.middle_income_opt_in_share_pct",
    "neighbourhood.higher_use_opt_in_share_pct",
)
HOUSEHOLD_COUNT_KEYS = (
    "neighbourhood.low_income_count",
    "neighbourhood.middle_income_count",
    "neighbourhood.higher_use_count",
)
CONTROLLERS = ("no_control", "dt_guardian")
BENEFITS_MEASURED = "measured: results/lean_core_runs.csv (SYNTHETIC)"
BENEFITS_PENDING = "n/a: runs not committed (scripts/lean_core_runs.py)"


@dataclass(frozen=True)
class Tier:
    key: str
    label: str
    description: str
    household_relays: bool
    ev_yard: bool
    overrides: Mapping[str, Any] = field(default_factory=dict)


_NO_HOUSEHOLD_LOAD = {key: 0 for key in OPT_IN_SHARE_KEYS}

TIERS: tuple[Tier, ...] = (
    Tier(
        key="full_core",
        label="Full Core (DT-REF)",
        description=(
            "In-home opt-in relays for low-, middle- and higher-use households, pump starters and the "
            "e-rickshaw yard EVSE controllers."
        ),
        household_relays=True,
        ev_yard=True,
        overrides={},
    ),
    Tier(
        key="lean_core_yard",
        label="Lean Core + e-rickshaw yard",
        description=(
            "No in-home relays and no household circuits under control; the community pumps and the "
            "e-rickshaw yard EVSE controllers are controlled."
        ),
        household_relays=False,
        ev_yard=True,
        overrides=dict(_NO_HOUSEHOLD_LOAD),
    ),
    Tier(
        key="lean_core_pumps",
        label="Lean Core, pumps only",
        description=(
            "No in-home relays and no EVSE controllers; only the community pump starters are controlled. "
            "This DT has no e-rickshaw yard, so its baseline load is lower too."
        ),
        household_relays=False,
        ev_yard=False,
        overrides={**_NO_HOUSEHOLD_LOAD, "ev_yard.vehicles": 0},
    ),
)

TIER_KEYS = tuple(tier.key for tier in TIERS)

ROW_COLUMNS = (
    "tier",
    "label",
    "n_opt_in_relays",
    "n_pump_starters",
    "n_evse",
    "in_home_hardware_capex_inr",
    "core_capex_inr_low",
    "core_capex_inr",
    "core_capex_inr_high",
    "core_annual_inr_low",
    "core_annual_inr",
    "core_annual_inr_high",
    "connected_households_n",
    "core_inr_per_household_month_low",
    "core_inr_per_household_month",
    "core_inr_per_household_month_high",
    "operator_inr_month_per_dt",
    "run_days",
    "peak_pu_no_control",
    "peak_pu_dt_guardian",
    "peak_reduction_pct",
    "verified_flex_kwh_yr",
    "tod_saving_inr_yr",
    "loss_saving_inr_yr",
    "renewable_aligned_delta_kwh",
    "hot_spot_reduction_c",
    "core_net_inr_yr_low",
    "core_net_inr_yr",
    "core_net_inr_yr_high",
    "break_even_flex_inr_kwh",
    "benefits_status",
)  # fmt: skip


def tier_by_key(key: str) -> Tier:
    for tier in TIERS:
        if tier.key == key:
            return tier
    raise KeyError(f"no Core tier {key!r}; known: {TIER_KEYS}")


def tier_counts(tier: Tier, cfg: Mapping[str, Any], full_relays: int) -> dict[str, int]:
    """Hardware counts for one tier. ``full_relays`` is the DT-REF opt-in circuit count from the runs."""
    if full_relays < 0:
        raise ValueError(f"full_relays must be non-negative, got {full_relays}")
    return {
        "n_opt_in_relays": full_relays if tier.household_relays else 0,
        "n_pump_starters": int(value(cfg, "pumps.count")),
        "n_evse": int(value(cfg, "ev_yard.vehicles")) if tier.ev_yard else 0,
    }


def tier_cost(
    assumptions: Mapping[str, E.Assumption], counts: Mapping[str, int], life_years: float = 10.0
) -> E.CostBreakdown:
    """The unchanged ``economics.core_cost`` applied to one tier's counts."""
    return E.core_cost(assumptions, E.CoreCostParams(**counts, life_years=life_years))


def in_home_hardware_capex(assumptions: Mapping[str, E.Assumption], n_relays: int) -> E.Range:
    """Capex of the relays that sit inside homes: ``smart_relay_inr`` x ``n_relays``, low/point/high.

    Who funds this hardware is a separate question; it is reported on its own line, not netted off.
    """
    if n_relays < 0:
        raise ValueError(f"n_relays must be non-negative, got {n_relays}")
    relay = assumptions["economics.capex.smart_relay_inr"]
    return E.Range(relay.low, relay.point, relay.high).times(float(n_relays))


def connected_households(cfg: Mapping[str, Any]) -> int:
    """Low-income, middle-income and higher-use household counts; shops are excluded."""
    return sum(int(value(cfg, key)) for key in HOUSEHOLD_COUNT_KEYS)


def per_household_month(annual: E.Range, households: int) -> E.Range:
    """An annual amount spread over households and twelve months, bound by bound."""
    if households <= 0:
        raise ValueError(f"households must be positive, got {households}")
    divisor = 12.0 * households
    return E.Range(annual.low / divisor, annual.point / divisor, annual.high / divisor)


def operator_inr_month_per_dt(assumptions: Mapping[str, E.Assumption]) -> E.Range:
    """The SHG operator's share per DT per month: operator pay x FTE plus maintenance.

    Bounds are paired low-with-low, as ``economics.core_cost`` pairs opex. Identical in every tier.
    """
    operator = assumptions["economics.opex.operator_inr_month"]
    fte = assumptions["economics.opex.operator_fte_per_dt"]
    maintenance = assumptions["economics.opex.maintenance_inr_month_per_dt"]
    return E.Range(
        operator.low * fte.low + maintenance.low,
        operator.point * fte.point + maintenance.point,
        operator.high * fte.high + maintenance.high,
    )


def _finite(raw: Any) -> float:
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return E.NAN
    return number if math.isfinite(number) else E.NAN


def tier_benefits(frame: pd.DataFrame, tier_key: str, grid_base_inr_kwh: float) -> dict[str, float] | None:
    """Annualised benefits of one tier from its paired runs, or None when either controller row is missing.

    Annualisation is ``365 / days`` on the hottest-day pick: a stress-case annualisation, the same
    convention as ``results/economics.md``, not a yearly estimate. Positive ``tod_saving_inr_yr`` is a saving.
    """
    rows = frame[frame["tier"] == tier_key]
    no_control = rows[rows["controller"] == "no_control"]
    dt_guardian = rows[rows["controller"] == "dt_guardian"]
    if no_control.empty or dt_guardian.empty:
        return None
    nc = no_control.iloc[0]
    dg = dt_guardian.iloc[0]
    days = float(dg["days"])
    if not math.isfinite(days) or days <= 0:
        raise ValueError(f"{tier_key}: days must be positive, got {days}")
    factor = E.DAYS_PER_YEAR / days
    peak_nc = float(nc["peak_pu"])
    peak_dg = float(dg["peak_pu"])
    loss_nc = _finite(nc["losses_kwh"])
    loss_dg = _finite(dg["losses_kwh"])
    loss_saving = (loss_nc - loss_dg) * factor * grid_base_inr_kwh
    return {
        "run_days": days,
        "peak_pu_no_control": peak_nc,
        "peak_pu_dt_guardian": peak_dg,
        "peak_reduction_pct": 100.0 * (peak_nc - peak_dg) / peak_nc if peak_nc != 0 else E.NAN,
        "verified_flex_kwh_yr": (float(dg["verified_flex_kwh"]) - float(nc["verified_flex_kwh"])) * factor,
        "tod_saving_inr_yr": (float(nc["tod_energy_cost_inr"]) - float(dg["tod_energy_cost_inr"])) * factor,
        "loss_saving_inr_yr": loss_saving,
        "renewable_aligned_delta_kwh": float(dg["renewable_aligned_kwh"])
        - float(nc["renewable_aligned_kwh"]),
        "hot_spot_reduction_c": float(nc["max_hot_spot_c"]) - float(dg["max_hot_spot_c"]),
        "fallback_greedy_steps": float(dg["solver_fallback_greedy_steps"]),
        "opt_in_circuits_n": float(dg["opt_in_circuits_n"]),
    }


def _known_benefit_inr_yr(benefits: Mapping[str, float]) -> float:
    """ToD saving plus the loss saving where it is finite: the known-lines-only convention of economics.md."""
    known = benefits["tod_saving_inr_yr"]
    if math.isfinite(benefits["loss_saving_inr_yr"]):
        known += benefits["loss_saving_inr_yr"]
    return known


def core_net(annual_cost: E.Range, benefits: Mapping[str, float] | None) -> E.Range:
    """Known benefit minus annual Core cost. Low pairs with the cost's high bound (pessimistic)."""
    if benefits is None:
        return E.Range.nan()
    known = _known_benefit_inr_yr(benefits)
    return E.Range(known - annual_cost.high, known - annual_cost.point, known - annual_cost.low)


def break_even_flex_inr_kwh(annual_cost: E.Range, benefits: Mapping[str, float] | None) -> float:
    """Price per verified flexible kWh at which the known benefit covers the point annual cost."""
    if benefits is None:
        return E.NAN
    flex = benefits["verified_flex_kwh_yr"]
    if not math.isfinite(flex) or flex <= 0:
        return E.NAN
    return (annual_cost.point - _known_benefit_inr_yr(benefits)) / flex


def tier_row(
    tier: Tier,
    cfg: Mapping[str, Any],
    assumptions: Mapping[str, E.Assumption],
    full_relays: int,
    benefits: Mapping[str, float] | None,
    life_years: float = 10.0,
) -> dict[str, Any]:
    """One flat row of the tier table (``ROW_COLUMNS``). Benefit columns are NaN when ``benefits`` is None."""
    counts = tier_counts(tier, cfg, full_relays)
    cost = tier_cost(assumptions, counts, life_years)
    households = connected_households(cfg)
    per_household = per_household_month(cost.annual_inr, households)
    in_home = in_home_hardware_capex(assumptions, counts["n_opt_in_relays"])
    operator = operator_inr_month_per_dt(assumptions)
    net = core_net(cost.annual_inr, benefits)
    b = benefits or {}

    def pick(name: str) -> float:
        return float(b[name]) if benefits is not None else E.NAN

    return {
        "tier": tier.key,
        "label": tier.label,
        "n_opt_in_relays": counts["n_opt_in_relays"],
        "n_pump_starters": counts["n_pump_starters"],
        "n_evse": counts["n_evse"],
        "in_home_hardware_capex_inr": in_home.point,
        "core_capex_inr_low": cost.capex_inr.low,
        "core_capex_inr": cost.capex_inr.point,
        "core_capex_inr_high": cost.capex_inr.high,
        "core_annual_inr_low": cost.annual_inr.low,
        "core_annual_inr": cost.annual_inr.point,
        "core_annual_inr_high": cost.annual_inr.high,
        "connected_households_n": households,
        "core_inr_per_household_month_low": per_household.low,
        "core_inr_per_household_month": per_household.point,
        "core_inr_per_household_month_high": per_household.high,
        "operator_inr_month_per_dt": operator.point,
        "run_days": pick("run_days"),
        "peak_pu_no_control": pick("peak_pu_no_control"),
        "peak_pu_dt_guardian": pick("peak_pu_dt_guardian"),
        "peak_reduction_pct": pick("peak_reduction_pct"),
        "verified_flex_kwh_yr": pick("verified_flex_kwh_yr"),
        "tod_saving_inr_yr": pick("tod_saving_inr_yr"),
        "loss_saving_inr_yr": pick("loss_saving_inr_yr"),
        "renewable_aligned_delta_kwh": pick("renewable_aligned_delta_kwh"),
        "hot_spot_reduction_c": pick("hot_spot_reduction_c"),
        "core_net_inr_yr_low": net.low,
        "core_net_inr_yr": net.point,
        "core_net_inr_yr_high": net.high,
        "break_even_flex_inr_kwh": break_even_flex_inr_kwh(cost.annual_inr, benefits),
        "benefits_status": BENEFITS_MEASURED if benefits is not None else BENEFITS_PENDING,
    }


def _inr(x: float, digits: int = 0) -> str:
    return f"{x:,.{digits}f}" if isinstance(x, (int, float)) and math.isfinite(x) else "n/a"


def _range_text(leaf: E.Assumption) -> str:
    return "none" if leaf.low == leaf.high else f"[{leaf.low:g}, {leaf.high:g}]"


def render_markdown(
    rows: Sequence[Mapping[str, Any]],
    *,
    life_years: float,
    base_scenario: str,
    days_note: str,
    sources: Mapping[str, Any],
) -> str:
    """The report. Every number is read from ``rows`` or ``sources``; none is typed in.

    ``sources`` keys: ``leaves`` (E.Assumption objects used), ``files`` (results path -> sha256 prefix),
    ``excludes`` (CostBreakdown.excludes), ``full_relays_source`` (where the DT-REF opt-in count came from).
    """
    by_key = {str(row["tier"]): row for row in rows}
    full = by_key["full_core"]
    pumps = by_key["lean_core_pumps"]
    yard = by_key["lean_core_yard"]
    measured = all(str(row["benefits_status"]).startswith("measured") for row in rows)
    lines: list[str] = [
        "# Lean Peri-Urban Core tier: cost and benefit by tier (#181)",
        "",
        "<!-- Generated by `make lean-core` (scripts/lean_core_report.py, src/dtg/experiments/lean_core.py). "
        "Do not edit by hand. -->",
        "",
        f"> **{SYNTHETIC}**",
        "",
        "## Headline",
        "",
        f"- Lean Core, pumps only: Core capex INR {_inr(pumps['core_capex_inr'])} (point) against "
        f"INR {_inr(full['core_capex_inr'])} for Full Core; annual INR "
        f"{_inr(pumps['core_annual_inr'])} against "
        f"INR {_inr(full['core_annual_inr'])}, over {life_years:g} years of asset life.",
        f"- In-home hardware capex is INR {_inr(pumps['in_home_hardware_capex_inr'])} in both Lean tiers, "
        f"against INR {_inr(full['in_home_hardware_capex_inr'])} for Full Core.",
        f"- Core per connected household per month (point, funder cost, not a resident bill): Full Core "
        f"INR {_inr(full['core_inr_per_household_month'], 2)}, yard tier "
        f"INR {_inr(yard['core_inr_per_household_month'], 2)}, pumps only "
        f"INR {_inr(pumps['core_inr_per_household_month'], 2)}.",
    ]
    if measured:
        lines.append(
            f"- Benefit (SYNTHETIC paired runs, {days_note}): pumps-only Core net point "
            f"INR {_inr(pumps['core_net_inr_yr'])} per year; break-even verified flexibility "
            f"INR {_inr(pumps['break_even_flex_inr_kwh'], 2)} per kWh."
        )
    else:
        lines.append(
            "- Benefits n/a until `make lean-core-runs` output is committed as `results/lean_core_runs.csv`; "
            "no net or break-even figure is shown."
        )
    lines += [
        "",
        "## Tiers",
        "",
        "| Tier | Label | In-home relays | Pump starters | EVSE controllers | Description |",
        "|---|---|---:|---:|---:|---|",
    ]
    for tier in TIERS:
        row = by_key[tier.key]
        lines.append(
            f"| `{tier.key}` | {tier.label} | {_inr(row['n_opt_in_relays'])} | "
            f"{_inr(row['n_pump_starters'])} | {_inr(row['n_evse'])} | {tier.description} |"
        )
    lines += [
        "",
        "## Cost by tier",
        "",
        "Capex and annual cost are `economics.core_cost` unchanged, annualised over the asset life "
        "(straight-line, no discount). Annual = capex / life + opex.",
        "",
        "| Tier | Capex INR low | Capex INR point | Capex INR high | Annual INR low | Annual INR point | "
        "Annual INR high | In-home hardware capex INR |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for tier in TIERS:
        r = by_key[tier.key]
        lines.append(
            f"| {tier.label} | {_inr(r['core_capex_inr_low'])} | {_inr(r['core_capex_inr'])} | "
            f"{_inr(r['core_capex_inr_high'])} | {_inr(r['core_annual_inr_low'])} | "
            f"{_inr(r['core_annual_inr'])} | {_inr(r['core_annual_inr_high'])} | "
            f"{_inr(r['in_home_hardware_capex_inr'])} |"
        )
    lines += [
        "",
        "## Affordability",
        "",
        f"Connected households: {_inr(full['connected_households_n'])} (low-income, middle-income and "
        "higher-use; shops are excluded).",
        "",
        "| Tier | Core INR per household per month low | point | high |",
        "|---|---:|---:|---:|",
    ]
    for tier in TIERS:
        r = by_key[tier.key]
        lines.append(
            f"| {tier.label} | {_inr(r['core_inr_per_household_month_low'], 2)} | "
            f"{_inr(r['core_inr_per_household_month'], 2)} | "
            f"{_inr(r['core_inr_per_household_month_high'], 2)} |"
        )
    lines += [
        "",
        f"SHG operator share per DT per month (identical in every tier): INR "
        f"{_inr(full['operator_inr_month_per_dt'])} (point).",
        "",
        "The design target is no separate charge to residents (docs/economics.md). The per-household figure "
        "above is the cost the funder carries, **not a resident bill**.",
        "",
        "## Benefits (SYNTHETIC paired runs)",
        "",
    ]
    if measured:
        lines += [
            "| Tier | Peak pu no control | Peak pu DT Guardian | Peak reduction % | Verified flex kWh/yr | "
            "ToD saving INR/yr | Loss saving INR/yr | Renewable-aligned delta kWh | Hot-spot reduction C |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for tier in TIERS:
            r = by_key[tier.key]
            lines.append(
                f"| {tier.label} | {_inr(r['peak_pu_no_control'], 3)} | "
                f"{_inr(r['peak_pu_dt_guardian'], 3)} | "
                f"{_inr(r['peak_reduction_pct'], 1)} | {_inr(r['verified_flex_kwh_yr'], 1)} | "
                f"{_inr(r['tod_saving_inr_yr'])} | {_inr(r['loss_saving_inr_yr'])} | "
                f"{_inr(r['renewable_aligned_delta_kwh'], 2)} | {_inr(r['hot_spot_reduction_c'], 2)} |"
            )
    else:
        for tier in TIERS:
            lines.append(f"- {tier.label}: {by_key[tier.key]['benefits_status']}")
    lines += [
        "",
        f"Annualisation: {E.DAYS_PER_YEAR:g} / run days of the hottest-day pick ({days_note}; base scenario "
        f"`{base_scenario}`). This is a **stress-case annualisation** (the same convention as "
        "`results/economics.md`), not a yearly estimate.",
        "",
        "## Net and break-even",
        "",
    ]
    if measured:
        lines += [
            "| Tier | Core net INR/yr low | point | high | Break-even verified flex INR/kWh |",
            "|---|---:|---:|---:|---:|",
        ]
        for tier in TIERS:
            r = by_key[tier.key]
            lines.append(
                f"| {tier.label} | {_inr(r['core_net_inr_yr_low'])} | {_inr(r['core_net_inr_yr'])} | "
                f"{_inr(r['core_net_inr_yr_high'])} | {_inr(r['break_even_flex_inr_kwh'], 2)} |"
            )
    else:
        lines.append(
            "n/a: the net and the break-even need the measured runs. Net = known benefit (ToD saving plus "
            "loss saving where finite) minus annual Core cost; break-even = (point annual cost - known "
            "benefit) / verified flexibility."
        )
    lines += [
        "",
        "## What Lean Core gives up",
        "",
        "- No household AC or cooler circuit is curtailable in the Lean tiers, so there is less flexibility "
        "and no T2 relief.",
        "- The Lean tiers rely on T3 loads only: the community pumps, and the e-rickshaw yard where present.",
        "- The pumps-only tier also removes the yard's load, so its no-control baseline is a different DT "
        "load, not the same DT with less control. Compare each tier with its own no-control row only.",
        "",
        "## Method and exclusions",
        "",
        "- Cost formula: `economics.core_cost`, unchanged. Leaves: edge gateway, smart relay (for in-home "
        "relays and pump starters), EVSE controller, comms modem (off), SIM, operator pay x FTE, "
        "maintenance per DT.",
        f"- Asset life {life_years:g} years, straight-line, no discount.",
        "- Excluded, as for Core: " + "; ".join(sources["excludes"]) + ".",
        "- No tier includes a DT meter or CT. Every tier assumes the DT's existing meter data (for example "
        "an RDSS DT meter) is readable under a DISCOM data-sharing agreement (docs/pilot.md Gate 0). That is "
        "an assumption, not a fact about any DISCOM.",
        "- Connected households exclude shops. The SHG operator share is the same in every tier.",
        "",
        "## Team decisions",
        "",
        "Agents flag; Maadhav and Sachin decide.",
        "",
        "- PROPOSED: whether Lean Core becomes the default offer.",
        "- PROPOSED: whether the e-rickshaw yard operator pays its EVSE controllers.",
        "- PROPOSED: whether the RDSS meter-data assumption holds for the target DTs.",
        "",
        "## Inputs",
        "",
        f"DT-REF opt-in circuit count: {sources['full_relays_source']}.",
        "",
        "| Key | Point | Range | Unit | Register tier |",
        "|---|---:|---|---|---|",
    ]
    for leaf in sources["leaves"]:
        lines.append(f"| `{leaf.key}` | {leaf.point:g} | {_range_text(leaf)} | {leaf.unit} | {leaf.tier} |")
    lines += ["", "| Results file | sha256 (prefix) |", "|---|---|"]
    for path, digest in sources["files"].items():
        lines.append(f"| `{path}` | `{digest[:12]}` |")
    lines.append("")
    return "\n".join(lines)
