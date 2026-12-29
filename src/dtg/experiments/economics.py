"""Benefit/cost model by DT loading segment (#68).

This module prices the Core and Resilience products separately, per loading segment, using only
the cost leaves in ``config/assumptions.yaml`` and the committed result tables in ``results/``.
It is a transparent accounting model, not a business case: every formula is named, every missing
input is NaN with a reason, and no payback, IRR or market-size claim is made.

SYNTHETIC: the loads, outages and forecast errors behind the committed results are simulated, and
the 80/90 % loading bands come from a press report of a CEA advisory whose primary PDF is not in this
repository. The bands are scenario labels, not verified regulation.

No file I/O happens here. The committed-result loader, hashing and file writes live in
``scripts/economics_report.py``; this module is pure functions and dataclasses so the tables can be
tested on tiny toy frames.

Segment definitions (peak loading, not mean)
--------------------------------------------
The segment is the **no-control peak pu** of the paired run. Peak is used because the reinforcement
trigger and the thermal constraint are peak phenomena: a 15-minute excursion can overload a
transformer even when the daily mean is low, and ``peak_pu`` is the only loading metric carried by
every committed result file. The bands are:

* ``below_watchlist`` — peak < 0.80 pu. Analytics only; the sweep's own rule says ``do not deploy``.
* ``approaching`` — 0.80 <= peak <= 0.90 pu. Prime territory. Exactly 0.80 and exactly 0.90 are in
  this band; the reported CEA rule is "> 90 %", so only a strict exceedance is a bridge.
* ``bridge`` — peak > 0.90 pu. The DT is at or beyond the augmentation threshold; the controller is
  an interim risk-reduction measure while reinforcement proceeds.
* ``post_reinforcement`` — a reinforced DT whose same load now sits below 0.80 pu. This is a state,
  not a loading band; the classifier needs the ``post_reinforcement`` flag.

No committed scenario falls in the 0.80-0.90 band and none is a reinforced node, so the report
returns NaN for the benefits of those two segments and says why. That is deliberate: an
interpolation between the committed light and overloaded cases would not be evidence.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pandas as pd

from dtg.experiments._common import (
    release_version_from_sources as release_version_from_sources,
)
from dtg.experiments._common import text_sha256 as _text_sha256

NAN = float("nan")
STEP_H = 0.25
DAYS_PER_YEAR = 365.0
WATCHLIST_PU = 0.80
AUGMENTATION_PU = 0.90
CONTROLLERS = ("no_control", "dt_guardian")
BANNER = (
    "SYNTHETIC — simulated benefit/cost model. The loads, outages and forecast errors are scenario "
    "inputs, not field measurements. No payback, IRR, market-size or observed-reliability claim is made."
)
NOT_A_QUOTE = (
    "Costs are public list/tender prices and project assumptions from config/assumptions.yaml (#67), "
    "not quotations for this project."
)

# ---------------------------------------------------------------------------
# Register keys used by the model. Every rupee price is one of these leaves.
# ---------------------------------------------------------------------------

ECONOMICS_KEYS = (
    "economics.capex.edge_gateway_inr",
    "economics.capex.smart_relay_inr",
    "economics.capex.evse_controller_inr",
    "economics.capex.comms_modem_inr",
    "economics.capex.bess_isolation_inr",
    "economics.opex.sim_inr_month",
    "economics.opex.operator_inr_month",
    "economics.opex.operator_fte_per_dt",
    "economics.opex.maintenance_inr_month_per_dt",
    "economics.bess.energy_inr_kwh",
    "economics.bess.pcs_inr_kw",
    "economics.bess.installation_frac",
)
BENEFIT_PRICE_KEYS = (
    "tariff.grid_base_inr_kwh",
    "dispatch.weights.unmet",
    "dispatch.weights.discomfort",
)
ASSUMPTION_KEYS = ECONOMICS_KEYS + BENEFIT_PRICE_KEYS

FORMULAS = {
    "core_capex": (
        "edge_gateway + (n_opt_in_relays + n_pump_starters) * smart_relay "
        "+ n_evse * evse_controller + (comms_modem if include_modem else 0)"
    ),
    "core_annual": (
        "core_capex / core_life_years + 12 * (sim_inr_month + maintenance_inr_month_per_dt "
        "+ operator_inr_month * operator_fte_per_dt)"
    ),
    "resilience_capex": (
        "bess_kwh * energy_inr_kwh + pcs_kw * pcs_inr_kw + bess_isolation_inr "
        "+ installation_frac * (energy + pcs)"
    ),
    "resilience_annual": (
        "resilience_capex / bess_life_years + bess_om_inr_year (NaN when no OM leaf); "
        "the reported annual figure is a floor"
    ),
    "verified_flex": (
        "(verified_flex_kwh_run - verified_flex_kwh_no_control) * (365 / run_days) "
        "* grid_base_inr_kwh * positive_ToD_band_fraction"
    ),
    "tod_saving": (
        "(tod_energy_cost_inr_no_control - tod_energy_cost_inr_run) * (365 / run_days); positive is a saving"
    ),
    "loss_reduction": (
        "(loss_kwh_no_control - loss_kwh_run) * (365 / run_days) * grid_base_inr_kwh; "
        "NaN when the committed results carry no loss column"
    ),
    "failure_value": "user-supplied INR/year (tier none); NaN when not supplied",
    "deferral": "user-supplied INR/year below the augmentation threshold; exactly 0 above it",
    "resilience_value": (
        "(essential_EENS_avoided * weights.unmet + nonessential_EENS_avoided * weights.discomfort) "
        "* (365 / run_days)"
    ),
    "core_net": "known core benefits - core_annual; excluded lines stay NaN",
    "resilience_net": "resilience_value - resilience_annual (a cost floor: BESS OM excluded)",
    "total_net": "core_net + resilience_net",
    "break_even_flex": (
        "(core_annual - other known core benefits) / verified_flex_kwh_year; "
        "the verified-flex price that would close the Core gap"
    ),
    "break_even_outage_days": (
        "resilience_annual / (resilience_value_per_run / run_days); "
        "the number of committed 6-hour outage days per year at which the floor pays back"
    ),
}

EXCLUSIONS = (
    "Software/SaaS licence, DISCOM/HES integration, cyber approval and project management: no leaf.",
    "BESS O&M, fire-safety inspection, insurance and replacement reserve: no leaf; not zero.",
    "Critical-bus wiring and the approved electrical design: no leaf; not zero.",
    "DT load-loss reduction only: copper loss P_LL,rated x K^2 summed over the run (`losses_kwh`, "
    "IEC 60076-7 per-unit loading). No-load loss is constant across controllers and cancels. LV feeder "
    "line losses are not included; they are deferred to OpenDSS. NaN when the committed results carry no "
    "`losses_kwh` column.",
    "Avoided failure/maintenance: no sourced avoided-failure rate; only a user-supplied tier-none "
    "scenario parameter, with no default claim.",
    "Deferral below the augmentation threshold: no validated 200 kVA installed cost and no deferral "
    "horizon; only a user-supplied tier-none parameter.",
    "GST, customs duty, financing, insurance, training and the transformer itself: outside the leaves.",
    "Resident compensation or bill credit: not modelled and not agreed.",
)

QUESTIONS = (
    "Is any of these value streams actually purchasable? There is no tariff, market or settlement "
    "rule for distribution-level flexibility in the committed evidence.",
    "What is the settlement-grade baseline? `verified_flex_kwh` is a BAU-minus-actual research proxy, "
    "not a settlement metric.",
    "What is the annual outage frequency? The committed outage pair is a 6-hour daily stress case; "
    "the report annualises it as a stress bound and gives a break-even outage frequency instead.",
    "What are BESS O&M, insurance and replacement costs? No public rate was found; the Resilience "
    "cost is a floor.",
    "What is the avoided-failure rate? It is not measured or sourced. The loss line covers DT load loss "
    "only (∝K²); LV feeder line losses are deferred to OpenDSS.",
    "What is the willingness to pay, the resident bill impact, or the cost of the software and "
    "DISCOM integration? None is in the register.",
    "What is the payback, IRR or benefit-cost ratio? Not computed: no discount rate, no benefit "
    "certainty, and the lifetime is a scenario parameter.",
    "What is the market size? The model is per DT; it makes no market-size or scale claim.",
)

TEAM_DECISIONS = (
    "Non-essential unserved energy is valued at `dispatch.weights.discomfort` (UPERC SoP shortfall "
    "compensation, ₹20/kWh) while essential energy uses `dispatch.weights.unmet` (CEA VoLL, ₹140/kWh). "
    "The repo has one explicit VoLL leaf; confirm this two-tier reading.",
    "Core includes EVSE retrofit controllers for the 20 e-rickshaw chargers in the DT-REF scenario "
    "(`ev_yard.vehicles`) and pump starters from `pumps.count` / `dt_light_pumps_count`. Confirm the "
    "endpoint scope; setting `n_evse=0` shows the narrower controller-plus-relays scope.",
    "Capex is straight-lined over 10 years with no discount rate; the asset life is a scenario "
    "parameter, not a config leaf. Confirm the life and the no-discount convention.",
    "The 0.80/0.90 bands are press-reported CEA thresholds, not verified regulation. Confirm they may "
    "be shown as scenario labels on the deck.",
    "No committed scenario sits in 0.80-0.90 pu or represents a reinforced DT. Confirm whether to fund "
    "new scenarios or keep those rows as n/a.",
    "The committed resilience pair uses an LV-busbar 30 kWh battery, while the Resilience product "
    "specification is a critical-bus island. The outage behaviour is common, but confirm the topology.",
    "Deferral and avoided-failure value remain user-supplied only. Confirm they stay out of the "
    "default deck until a source exists.",
)


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Segment:
    key: str
    label: str
    role: str
    band: str
    note: str


SEGMENTS = (
    Segment(
        "below_watchlist",
        "Below watchlist",
        "Analytics only; the sweep's rule says do not deploy.",
        "peak < 0.80 pu",
        "Core value is too low; a battery is a separate reliability decision.",
    ),
    Segment(
        "approaching",
        "Approaching",
        "Prime territory: forecasting, managed flexibility and better augmentation timing.",
        "0.80 <= peak <= 0.90 pu",
        "No committed scenario in this band; benefits are n/a.",
    ),
    Segment(
        "bridge",
        "> 90 % bridge",
        "Interim risk-reduction bridge while reinforcement proceeds.",
        "peak > 0.90 pu",
        "The DT is at or beyond the augmentation threshold; deferral value is 0 by rule.",
    ),
    Segment(
        "post_reinforcement",
        "Post-reinforcement",
        "The same node keeps EV/pump scheduling, DER flexibility and verified DR after augmentation.",
        "peak < 0.80 pu after reinforcement",
        "A state, not a band; no committed reinforced scenario exists, so benefits are n/a.",
    ),
)
SEGMENT_BY_KEY = {segment.key: segment for segment in SEGMENTS}
SEGMENT_KEYS = tuple(segment.key for segment in SEGMENTS)


def classify_segment(peak_pu: float, *, post_reinforcement: bool = False) -> str:
    """Classify a DT by its no-control peak loading.

    Boundaries are deliberate and tested: 0.80 is ``approaching`` (not below), 0.90 is ``approaching``
    (the reported rule is "> 90 %"), and only a strict exceedance of 0.90 is ``bridge``. A reinforced
    DT is ``post_reinforcement`` only once its peak is back below 0.80; a reinforced DT still at 0.85
    or 1.0 is classified by loading, because the loading is what constrains it.
    """
    if not math.isfinite(peak_pu) or peak_pu < 0.0:
        raise ValueError(f"peak_pu must be a finite non-negative number, got {peak_pu!r}")
    if peak_pu > AUGMENTATION_PU:
        return "bridge"
    if peak_pu >= WATCHLIST_PU:
        return "approaching"
    if post_reinforcement:
        return "post_reinforcement"
    return "below_watchlist"


def segment_for(key: str) -> Segment:
    try:
        return SEGMENT_BY_KEY[key]
    except KeyError as exc:
        raise ValueError(f"unknown segment {key!r}; expected one of {SEGMENT_KEYS}") from exc


# ---------------------------------------------------------------------------
# Assumptions and ranges
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Assumption:
    key: str
    point: float
    low: float
    high: float
    unit: str
    tier: str
    source: str

    @property
    def finite(self) -> bool:
        return math.isfinite(self.point) and math.isfinite(self.low) and math.isfinite(self.high)

    def as_dict(self) -> dict[str, Any]:
        return {
            "value": self.point,
            "range": [self.low, self.high] if self.low != self.high else None,
            "unit": self.unit,
            "tier": self.tier,
            "source": self.source,
        }


def assumption(cfg: Mapping[str, Any], dotted: str) -> Assumption:
    """Read one numeric leaf from the assumptions register without any file access."""
    node: Any = cfg
    for part in dotted.split("."):
        if not isinstance(node, Mapping) or part not in node:
            raise KeyError(f"no assumption at {dotted!r}")
        node = node[part]
    if not isinstance(node, Mapping) or "value" not in node:
        raise KeyError(f"{dotted!r} is not a leaf parameter")
    point = _number(node["value"], dotted)
    bounds = node.get("range")
    if bounds is None:
        low = high = point
    else:
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
            raise ValueError(f"{dotted!r}: range must be [low, high] or null")
        low = _number(bounds[0], f"{dotted}.range[0]")
        high = _number(bounds[1], f"{dotted}.range[1]")
        if low > high:
            raise ValueError(f"{dotted!r}: range low {low} > high {high}")
    return Assumption(
        key=dotted,
        point=point,
        low=low,
        high=high,
        unit=str(node.get("unit", "")),
        tier=str(node.get("tier", "none")),
        source=str(node.get("source", "")),
    )


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label!r}: expected a number, got {value!r}")
    return float(value)


def assumptions_from_config(cfg: Mapping[str, Any]) -> dict[str, Assumption]:
    """All numeric leaves the model reads, keyed by dotted path."""
    return {key: assumption(cfg, key) for key in ASSUMPTION_KEYS}


def tod_peak_premium_fraction(cfg: Mapping[str, Any]) -> float:
    """The largest positive summer ToD band, as a fraction of the base energy price.

    The committed UPERC leaf is ``[["05:00","10:00",-15], ["19:00","03:00",15]]``; the +15 % evening
    band is the energy-only premium used to value verified flexibility. This is a tariff-derived
    fraction, not a hand-typed rupee price.
    """
    node: Any = cfg
    for part in ("tariff", "grid_tod_summer_bands"):
        if not isinstance(node, Mapping) or part not in node:
            raise KeyError("no tariff.grid_tod_summer_bands leaf")
        node = node[part]
    bands = node.get("value") if isinstance(node, Mapping) else None
    if not isinstance(bands, (list, tuple)) or not bands:
        raise ValueError("tariff.grid_tod_summer_bands has no bands")
    positives: list[float] = []
    for band in bands:
        if not isinstance(band, (list, tuple)) or len(band) != 3:
            raise ValueError(f"malformed ToD band {band!r}")
        pct = _number(band[2], "ToD band percent")
        if pct > 0:
            positives.append(pct)
    if not positives:
        raise ValueError("tariff.grid_tod_summer_bands has no positive band")
    return max(positives) / 100.0


@dataclass(frozen=True)
class Range:
    """A low/point/high triple. NaN means the quantity is not computed, never zero."""

    low: float
    point: float
    high: float

    def __post_init__(self) -> None:
        finite = [value for value in (self.low, self.point, self.high) if math.isfinite(value)]
        if not finite:
            return
        if len(finite) != 3:
            raise ValueError("Range mixes finite and NaN values")
        if self.low > self.point + 1e-9 or self.point > self.high + 1e-9:
            raise ValueError(f"Range is not ordered: {self}")

    @property
    def finite(self) -> bool:
        return all(math.isfinite(value) for value in (self.low, self.point, self.high))

    @classmethod
    def nan(cls) -> Range:
        return cls(NAN, NAN, NAN)

    @classmethod
    def same(cls, value: float) -> Range:
        if value is None or not math.isfinite(value):
            return cls.nan()
        return cls(value, value, value)

    def plus(self, other: Range) -> Range:
        if not self.finite or not other.finite:
            return Range.nan()
        return Range(self.low + other.low, self.point + other.point, self.high + other.high)

    def minus(self, other: Range) -> Range:
        """``self - other`` with pessimistic/optimistic bounds (other.high subtracted from self.low)."""
        if not self.finite or not other.finite:
            return Range.nan()
        return Range(self.low - other.high, self.point - other.point, self.high - other.low)

    def times(self, scalar: float) -> Range:
        if not self.finite or not math.isfinite(scalar):
            return Range.nan()
        if scalar >= 0:
            return Range(self.low * scalar, self.point * scalar, self.high * scalar)
        return Range(self.high * scalar, self.point * scalar, self.low * scalar)


def _sum(ranges: Sequence[Range]) -> Range:
    if not ranges:
        return Range.same(0.0)
    total = ranges[0]
    for item in ranges[1:]:
        total = total.plus(item)
    return total


def _product(a: Range, b: Range) -> Range:
    """Product of two non-negative cost ranges (all leaf values in this model are non-negative)."""
    if not a.finite or not b.finite:
        return Range.nan()
    if min(a.low, b.low) < 0:
        raise ValueError("cost product assumes non-negative ranges")
    return Range(a.low * b.low, a.point * b.point, a.high * b.high)


def _weighted(terms: Sequence[tuple[float, Assumption]]) -> Range:
    """Sum of quantity x price terms, keeping the low/high ordering when a quantity is negative."""
    low = point = high = 0.0
    for quantity, price in terms:
        if not math.isfinite(quantity) or not price.finite:
            return Range.nan()
        point += quantity * price.point
        if quantity >= 0:
            low += quantity * price.low
            high += quantity * price.high
        else:
            low += quantity * price.high
            high += quantity * price.low
    return Range(low, point, high)


# ---------------------------------------------------------------------------
# Costs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CoreCostParams:
    n_opt_in_relays: int
    n_pump_starters: int = 0
    n_evse: int = 0
    include_modem: bool = False
    life_years: float = 10.0

    def __post_init__(self) -> None:
        for name in ("n_opt_in_relays", "n_pump_starters", "n_evse"):
            value = getattr(self, name)
            if not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative int, got {value!r}")
        if not math.isfinite(self.life_years) or self.life_years <= 0:
            raise ValueError("core life_years must be positive and finite")


@dataclass(frozen=True)
class ResilienceCostParams:
    bess_kwh: float
    pcs_kw: float
    life_years: float = 10.0
    om_inr_year: float | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(self.bess_kwh) or self.bess_kwh < 0:
            raise ValueError("bess_kwh must be finite and non-negative")
        if not math.isfinite(self.pcs_kw) or self.pcs_kw < 0:
            raise ValueError("pcs_kw must be finite and non-negative")
        if not math.isfinite(self.life_years) or self.life_years <= 0:
            raise ValueError("bess life_years must be positive and finite")
        if self.om_inr_year is not None and (not math.isfinite(self.om_inr_year) or self.om_inr_year < 0):
            raise ValueError("om_inr_year must be finite and non-negative when supplied")


@dataclass(frozen=True)
class CostBreakdown:
    capex_inr: Range
    capex_annual_inr: Range
    opex_annual_inr: Range
    annual_inr: Range
    lines: tuple[tuple[str, Range], ...]
    complete: bool
    excludes: tuple[str, ...]


def _quantity(price: Assumption, count: float) -> Range:
    return Range(price.low * count, price.point * count, price.high * count)


def core_cost(assumptions: Mapping[str, Assumption], params: CoreCostParams) -> CostBreakdown:
    """Annualised Core cost from the named leaves; no rupee value is hardcoded."""
    required = (
        "economics.capex.edge_gateway_inr",
        "economics.capex.smart_relay_inr",
        "economics.capex.evse_controller_inr",
        "economics.capex.comms_modem_inr",
        "economics.opex.sim_inr_month",
        "economics.opex.operator_inr_month",
        "economics.opex.operator_fte_per_dt",
        "economics.opex.maintenance_inr_month_per_dt",
    )
    _require(assumptions, required)
    gateway = _quantity(assumptions["economics.capex.edge_gateway_inr"], 1)
    relays = _quantity(
        assumptions["economics.capex.smart_relay_inr"],
        params.n_opt_in_relays + params.n_pump_starters,
    )
    evse = _quantity(assumptions["economics.capex.evse_controller_inr"], params.n_evse)
    modem = _quantity(assumptions["economics.capex.comms_modem_inr"], 1 if params.include_modem else 0)
    capex = _sum((gateway, relays, evse, modem))
    capex_annual = capex.times(1.0 / params.life_years)
    sim = assumptions["economics.opex.sim_inr_month"]
    maintenance = assumptions["economics.opex.maintenance_inr_month_per_dt"]
    operator = assumptions["economics.opex.operator_inr_month"]
    fte = assumptions["economics.opex.operator_fte_per_dt"]
    opex_annual = Range(
        12.0 * (sim.low + maintenance.low + operator.low * fte.low),
        12.0 * (sim.point + maintenance.point + operator.point * fte.point),
        12.0 * (sim.high + maintenance.high + operator.high * fte.high),
    )
    annual = capex_annual.plus(opex_annual)
    lines = (
        ("edge_gateway", gateway),
        ("opt_in_relays", relays),
        ("evse_controllers", evse),
        ("comms_modem", modem),
        ("opex", opex_annual),
    )
    return CostBreakdown(
        capex_inr=capex,
        capex_annual_inr=capex_annual,
        opex_annual_inr=opex_annual,
        annual_inr=annual,
        lines=lines,
        complete=True,
        excludes=(
            "software/SaaS licence and DISCOM/HES integration (no leaf)",
            "insurance, financing, training and project management (no leaf)",
        ),
    )


def resilience_cost(assumptions: Mapping[str, Assumption], params: ResilienceCostParams) -> CostBreakdown:
    """Annualised Resilience capex floor; BESS O&M/insurance/replacement stay unpriced."""
    required = (
        "economics.bess.energy_inr_kwh",
        "economics.bess.pcs_inr_kw",
        "economics.capex.bess_isolation_inr",
        "economics.bess.installation_frac",
    )
    _require(assumptions, required)
    energy = _quantity(assumptions["economics.bess.energy_inr_kwh"], params.bess_kwh)
    pcs = _quantity(assumptions["economics.bess.pcs_inr_kw"], params.pcs_kw)
    hardware = energy.plus(pcs)
    isolation = _quantity(assumptions["economics.capex.bess_isolation_inr"], 1)
    installation = _product(hardware, assumptions["economics.bess.installation_frac"])
    capex = _sum((hardware, isolation, installation))
    capex_annual = capex.times(1.0 / params.life_years)
    om = Range.same(params.om_inr_year) if params.om_inr_year is not None else Range.nan()
    annual = capex_annual if not om.finite else capex_annual.plus(om)
    lines = (
        ("bess_energy", energy),
        ("pcs", pcs),
        ("isolation", isolation),
        ("installation", installation),
        ("bess_om", om),
    )
    return CostBreakdown(
        capex_inr=capex,
        capex_annual_inr=capex_annual,
        opex_annual_inr=om,
        annual_inr=annual,
        lines=lines,
        complete=om.finite,
        excludes=(
            "BESS O&M, fire-safety inspection, insurance and replacement reserve (no leaf)",
            "critical-bus wiring and approved electrical design (no leaf)",
        ),
    )


def _require(assumptions: Mapping[str, Assumption], keys: Sequence[str]) -> None:
    missing = [key for key in keys if key not in assumptions]
    if missing:
        raise KeyError(f"missing assumptions: {missing}")


# ---------------------------------------------------------------------------
# Paired committed rows
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PairedRun:
    """One ``dt_guardian`` row paired with the ``no_control`` row of the same committed scenario."""

    source: str
    group: str
    scenario: str
    label: str
    segment: str
    baseline_peak_pu: float
    run_peak_pu: float
    n_steps: int
    opt_in_circuits_n: int
    bess_kwh: float
    bess_topology: str
    verified_flex_kwh: float
    baseline_verified_flex_kwh: float
    tod_energy_cost_inr: float
    baseline_tod_energy_cost_inr: float
    essential_eens_kwh: float
    baseline_essential_eens_kwh: float
    total_unserved_kwh: float
    baseline_total_unserved_kwh: float
    losses_kwh: float | None = None
    baseline_losses_kwh: float | None = None

    @property
    def days(self) -> float:
        if self.n_steps <= 0:
            return NAN
        return self.n_steps * STEP_H / 24.0

    @property
    def annual_factor(self) -> float:
        return DAYS_PER_YEAR / self.days if self.days > 0 else NAN

    @property
    def tod_saving_inr(self) -> float:
        return self.baseline_tod_energy_cost_inr - self.tod_energy_cost_inr

    @property
    def verified_flex_delta_kwh(self) -> float:
        return self.verified_flex_kwh - self.baseline_verified_flex_kwh

    @property
    def essential_eens_avoided_kwh(self) -> float:
        return self.baseline_essential_eens_kwh - self.essential_eens_kwh

    @property
    def nonessential_eens_avoided_kwh(self) -> float:
        baseline_nonessential = self.baseline_total_unserved_kwh - self.baseline_essential_eens_kwh
        run_nonessential = self.total_unserved_kwh - self.essential_eens_kwh
        return baseline_nonessential - run_nonessential

    @property
    def loss_saving_kwh(self) -> float | None:
        if self.losses_kwh is None or self.baseline_losses_kwh is None:
            return None
        if not math.isfinite(self.losses_kwh) or not math.isfinite(self.baseline_losses_kwh):
            return None
        return self.baseline_losses_kwh - self.losses_kwh


REQUIRED_PAIR_COLUMNS = (
    "controller",
    "peak_pu",
    "tod_energy_cost_inr",
    "verified_flex_kwh",
    "essential_eens_kwh",
    "total_unserved_kwh",
    "n_steps",
)


def pairs_from_frame(
    frame: pd.DataFrame,
    *,
    source: str,
    key_columns: Sequence[str] = ("scenario",),
) -> list[PairedRun]:
    """Pair every ``dt_guardian`` row with its ``no_control`` row.

    ``key_columns`` identifies one scenario (for example ``("group", "scenario")`` in the sweep and
    ``("scenario",)`` in the headline table). Missing optional columns become NaN/0, never an invented
    measurement. A group without exactly one row per controller is an error.
    """
    missing = [column for column in (*key_columns, *REQUIRED_PAIR_COLUMNS) if column not in frame]
    if missing:
        raise ValueError(f"{source}: missing required columns {missing}")
    keys = list(key_columns)
    pairs: list[PairedRun] = []
    for key, group in frame.groupby(keys, dropna=False, sort=True):
        wanted = group[group["controller"].isin(CONTROLLERS)]
        for controller in CONTROLLERS:
            count = int((wanted["controller"] == controller).sum())
            if count != 1:
                raise ValueError(
                    f"{source}: expected exactly one {controller} row for {key!r}, found {count}"
                )
        run = wanted[wanted["controller"] == "dt_guardian"].iloc[0]
        baseline = wanted[wanted["controller"] == "no_control"].iloc[0]
        baseline_peak = _row_float(baseline, "peak_pu")
        post = bool(baseline.get("post_reinforcement", False))
        segment = classify_segment(baseline_peak, post_reinforcement=post)
        scenario = str(run.get("scenario", key if isinstance(key, str) else key[-1]))
        label = str(run.get("label", scenario))
        group_name = str(run.get("group", ""))
        pairs.append(
            PairedRun(
                source=source,
                group=group_name,
                scenario=scenario,
                label=label,
                segment=segment,
                baseline_peak_pu=baseline_peak,
                run_peak_pu=_row_float(run, "peak_pu"),
                n_steps=int(_row_float(run, "n_steps")),
                opt_in_circuits_n=int(_row_float(baseline, "opt_in_circuits_n", 0.0)),
                bess_kwh=_row_float(run, "bess_kwh", 0.0),
                bess_topology=str(run.get("bess_topology", "none")),
                verified_flex_kwh=_row_float(run, "verified_flex_kwh"),
                baseline_verified_flex_kwh=_row_float(baseline, "verified_flex_kwh"),
                tod_energy_cost_inr=_row_float(run, "tod_energy_cost_inr"),
                baseline_tod_energy_cost_inr=_row_float(baseline, "tod_energy_cost_inr"),
                essential_eens_kwh=_row_float(run, "essential_eens_kwh"),
                baseline_essential_eens_kwh=_row_float(baseline, "essential_eens_kwh"),
                total_unserved_kwh=_row_float(run, "total_unserved_kwh"),
                baseline_total_unserved_kwh=_row_float(baseline, "total_unserved_kwh"),
                losses_kwh=_losses_kwh(group, "dt_guardian"),
                baseline_losses_kwh=_losses_kwh(group, "no_control"),
            )
        )
    return sorted(pairs, key=lambda pair: (SEGMENT_KEYS.index(pair.segment), pair.source, pair.scenario))


def _row_float(row: pd.Series, column: str, default: float = NAN) -> float:
    if column not in row:
        return default
    value = row[column]
    if pd.isna(value):
        return NAN
    return float(value)


def _losses_kwh(group: pd.DataFrame, controller: str) -> float | None:
    """Run-total DT load loss (kWh) from the ``losses_kwh`` column, or None when it is absent or NaN.

    ``losses_kw`` is deliberately not read: it is the LV feeder proxy (#47, OpenDSS-deferred), not DT
    load loss.
    """
    rows = group[group["controller"] == controller]
    if len(rows) != 1 or "losses_kwh" not in group:
        return None
    value = _row_float(rows.iloc[0], "losses_kwh")
    return value if math.isfinite(value) else None


# ---------------------------------------------------------------------------
# Benefits and nets
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SegmentResult:
    segment: Segment
    core_pair: PairedRun | None
    resilience_pair: PairedRun | None
    core_cost: CostBreakdown
    resilience_cost: CostBreakdown
    core_params: CoreCostParams
    resilience_params: ResilienceCostParams
    verified_flex_kwh_year: float
    verified_flex_value_inr_year: Range
    tod_saving_inr_year: Range
    loss_reduction_inr_year: Range
    failure_value_inr_year: Range
    deferral_inr_year: Range
    resilience_value_inr_year: Range
    resilience_value_inr_per_run: Range
    essential_eens_avoided_kwh_year: float
    nonessential_eens_avoided_kwh_year: float
    core_net_inr_year: Range
    resilience_net_inr_year: Range
    total_net_inr_year: Range
    break_even_flex_inr_kwh: float
    break_even_outage_days_per_year: float
    reasons: Mapping[str, str]


def segment_result(
    segment: Segment | str,
    *,
    core_pair: PairedRun | None,
    resilience_pair: PairedRun | None,
    assumptions: Mapping[str, Assumption],
    core_params: CoreCostParams,
    resilience_params: ResilienceCostParams,
    premium_fraction: float,
    failure_value_inr_year: float | None = None,
    deferral_value_inr_year: float | None = None,
) -> SegmentResult:
    """Compute one segment. ``core_pair`` is optional; ``resilience_pair`` may be shared."""
    segment = segment_for(segment) if isinstance(segment, str) else segment
    if core_pair is not None and core_pair.segment != segment.key:
        raise ValueError(
            f"core pair {core_pair.scenario!r} is in segment {core_pair.segment!r}, not {segment.key!r}"
        )
    if not 0.0 <= premium_fraction <= 1.0:
        raise ValueError("premium_fraction must be in [0, 1]")
    core = core_cost(assumptions, core_params)
    resilience = resilience_cost(assumptions, resilience_params)
    reasons: dict[str, str] = {}

    if core_pair is not None:
        factor = core_pair.annual_factor
        verified_kwh_year = core_pair.verified_flex_delta_kwh * factor
        base = assumptions["tariff.grid_base_inr_kwh"]
        premium_price = Range(
            base.low * premium_fraction,
            base.point * premium_fraction,
            base.high * premium_fraction,
        )
        verified_value = premium_price.times(verified_kwh_year)
        tod_saving = Range.same(core_pair.tod_saving_inr * factor)
        loss = _loss_benefit(core_pair, assumptions)
        reasons["verified_flex"] = (
            f"computed from {core_pair.scenario}: verified flex is a BAU-minus-actual proxy, "
            "valued only at the positive ToD band (energy-only; not additive with the ToD delta)"
        )
        reasons["tod"] = f"computed from {core_pair.scenario} vs its paired no_control row"
        reasons["loss"] = (
            "computed from losses_kwh: DT copper load loss (K^2), no-load loss excluded"
            if loss.finite
            else "n/a — no committed DT load-loss (losses_kwh) column"
        )
        reasons["core_anchor"] = f"{core_pair.source}: {core_pair.scenario}"
    else:
        factor = NAN
        verified_kwh_year = NAN
        verified_value = Range.nan()
        tod_saving = Range.nan()
        loss = Range.nan()
        reasons["verified_flex"] = "n/a — no committed scenario in this band"
        reasons["tod"] = "n/a — no committed scenario in this band"
        reasons["loss"] = "n/a — no committed scenario in this band"
        reasons["core_anchor"] = "n/a — no committed scenario in this band"

    failure = _user_value(failure_value_inr_year)
    if failure.finite:
        reasons["failure"] = "user-supplied scenario parameter, tier none (no default claim)"
    else:
        reasons["failure"] = "n/a — no sourced avoided-failure rate (tier none; no default claim)"

    if segment.key == "bridge":
        deferral = Range.same(0.0)
        reasons["deferral"] = "0 by rule: peak > 0.90 pu is above the augmentation threshold"
    elif segment.key == "post_reinforcement":
        deferral = Range.same(0.0)
        reasons["deferral"] = "0 by rule: the DT is already reinforced; no augmentation remains to defer"
    elif deferral_value_inr_year is not None:
        deferral = _user_value(deferral_value_inr_year)
        reasons["deferral"] = "user-supplied scenario parameter, tier none (no default claim)"
    else:
        deferral = Range.nan()
        reasons["deferral"] = (
            "n/a — no validated augmentation cost or deferral horizon "
            "(dispatch.ageing.dt_replacement_cost_inr is tier none)"
        )

    if resilience_pair is not None:
        resilience_factor = resilience_pair.annual_factor
        essential_year = resilience_pair.essential_eens_avoided_kwh * resilience_factor
        nonessential_year = resilience_pair.nonessential_eens_avoided_kwh * resilience_factor
        per_run = _weighted(
            (
                (resilience_pair.essential_eens_avoided_kwh, assumptions["dispatch.weights.unmet"]),
                (
                    resilience_pair.nonessential_eens_avoided_kwh,
                    assumptions["dispatch.weights.discomfort"],
                ),
            )
        )
        resilience_value = per_run.times(resilience_factor)
        reasons["resilience"] = (
            f"simulated EENS difference from {resilience_pair.scenario} "
            f"({resilience_pair.bess_topology}, {resilience_pair.bess_kwh:g} kWh); the paired "
            "no_control run also carries the battery but does not manage it, so this is the value "
            "of managed storage, not a no-battery counterfactual; stress-case annualisation, not "
            "an observed annual reliability benefit"
        )
    else:
        essential_year = NAN
        nonessential_year = NAN
        per_run = Range.nan()
        resilience_value = Range.nan()
        reasons["resilience"] = "n/a — no committed outage scenario"

    known_core = [tod_saving]
    for name, item in (("loss", loss), ("failure", failure), ("deferral", deferral)):
        if item.finite:
            known_core.append(item)
        else:
            reasons.setdefault(name, "n/a — not computed")
    finite_core = [item for item in known_core if item.finite]
    core_known = _sum(finite_core) if finite_core else Range.nan()
    core_net = (
        core_known.minus(core.annual_inr) if core_pair is not None and core_known.finite else Range.nan()
    )
    resilience_net = resilience_value.minus(resilience.annual_inr) if resilience_value.finite else Range.nan()
    total_net = core_net.plus(resilience_net) if core_net.finite and resilience_net.finite else Range.nan()

    break_even_flex = NAN
    if core_pair is not None and verified_kwh_year > 0:
        gap = core.annual_inr.point - core_known.point
        if gap > 0:
            break_even_flex = gap / verified_kwh_year
    break_even_outage_days = NAN
    if resilience_pair is not None and per_run.finite and per_run.point > 0:
        benefit_per_day = per_run.point / resilience_pair.days
        break_even_outage_days = resilience.annual_inr.point / benefit_per_day

    return SegmentResult(
        segment=segment,
        core_pair=core_pair,
        resilience_pair=resilience_pair,
        core_cost=core,
        resilience_cost=resilience,
        core_params=core_params,
        resilience_params=resilience_params,
        verified_flex_kwh_year=verified_kwh_year,
        verified_flex_value_inr_year=verified_value,
        tod_saving_inr_year=tod_saving,
        loss_reduction_inr_year=loss,
        failure_value_inr_year=failure,
        deferral_inr_year=deferral,
        resilience_value_inr_year=resilience_value,
        resilience_value_inr_per_run=per_run,
        essential_eens_avoided_kwh_year=essential_year,
        nonessential_eens_avoided_kwh_year=nonessential_year,
        core_net_inr_year=core_net,
        resilience_net_inr_year=resilience_net,
        total_net_inr_year=total_net,
        break_even_flex_inr_kwh=break_even_flex,
        break_even_outage_days_per_year=break_even_outage_days,
        reasons=reasons,
    )


def _loss_benefit(pair: PairedRun, assumptions: Mapping[str, Assumption]) -> Range:
    saved = pair.loss_saving_kwh
    if saved is None:
        return Range.nan()
    base = assumptions["tariff.grid_base_inr_kwh"]
    energy_year = saved * pair.annual_factor
    return Range(base.low, base.point, base.high).times(energy_year)


def _user_value(value: float | None) -> Range:
    if value is None or not math.isfinite(value):
        return Range.nan()
    if value < 0:
        raise ValueError("a user-supplied benefit value cannot be negative")
    return Range.same(value)


# ---------------------------------------------------------------------------
# Table rows
# ---------------------------------------------------------------------------


CSV_COLUMNS = (
    "segment",
    "label",
    "peak_band_pu",
    "role",
    "anchor_scenario",
    "anchor_peak_pu",
    "n_opt_in_relays",
    "n_pump_starters",
    "n_evse",
    "core_include_modem",
    "core_life_years",
    "core_capex_inr",
    "core_capex_annual_inr",
    "core_opex_annual_inr",
    "core_annual_inr_low",
    "core_annual_inr_point",
    "core_annual_inr_high",
    "resilience_bess_kwh",
    "resilience_pcs_kw",
    "resilience_life_years",
    "resilience_capex_inr",
    "resilience_capex_annual_inr",
    "resilience_annual_inr_low",
    "resilience_annual_inr_point",
    "resilience_annual_inr_high",
    "resilience_cost_complete",
    "verified_flex_kwh_year",
    "verified_flex_value_inr_year_low",
    "verified_flex_value_inr_year_point",
    "verified_flex_value_inr_year_high",
    "tod_saving_inr_year_low",
    "tod_saving_inr_year_point",
    "tod_saving_inr_year_high",
    "loss_reduction_inr_year",
    "failure_value_inr_year",
    "deferral_inr_year",
    "essential_eens_avoided_kwh_year",
    "nonessential_eens_avoided_kwh_year",
    "resilience_value_inr_year_low",
    "resilience_value_inr_year_point",
    "resilience_value_inr_year_high",
    "core_net_inr_year_low",
    "core_net_inr_year_point",
    "core_net_inr_year_high",
    "resilience_net_inr_year_low",
    "resilience_net_inr_year_point",
    "resilience_net_inr_year_high",
    "total_net_inr_year_low",
    "total_net_inr_year_point",
    "total_net_inr_year_high",
    "break_even_flex_inr_kwh",
    "break_even_flex_reason",
    "break_even_outage_days_per_year",
    "break_even_outage_days_reason",
    "core_cost_excludes",
    "resilience_cost_excludes",
    "loss_reason",
    "failure_reason",
    "deferral_reason",
    "core_anchor_reason",
)


def _break_even_flex_reason(result: SegmentResult) -> str:
    if result.core_pair is None:
        return "no committed core scenario"
    if not math.isfinite(result.break_even_flex_inr_kwh):
        return "not meaningful: the ToD delta already covers Core cost"
    return "verified-flex price that closes the Core gap"


def _break_even_outage_reason(result: SegmentResult) -> str:
    if result.resilience_pair is None:
        return "no committed outage scenario"
    if not math.isfinite(result.break_even_outage_days_per_year):
        return "not meaningful: no positive EENS value per outage day"
    return "six-hour outage days per year needed to cover the Resilience floor"


def table_rows(results: Sequence[SegmentResult]) -> list[dict[str, Any]]:
    """Flatten the segment results into the CSV/JSON row shape."""
    rows: list[dict[str, Any]] = []
    for result in results:
        base = {
            "segment": result.segment.key,
            "label": result.segment.label,
            "peak_band_pu": result.segment.band,
            "role": result.segment.role,
            "anchor_scenario": result.core_pair.scenario if result.core_pair else "",
            "anchor_peak_pu": (result.core_pair.baseline_peak_pu if result.core_pair else NAN),
            "verified_flex_kwh_year": result.verified_flex_kwh_year,
            "loss_reduction_inr_year": result.loss_reduction_inr_year.point,
            "failure_value_inr_year": result.failure_value_inr_year.point,
            "deferral_inr_year": result.deferral_inr_year.point,
            "essential_eens_avoided_kwh_year": result.essential_eens_avoided_kwh_year,
            "nonessential_eens_avoided_kwh_year": result.nonessential_eens_avoided_kwh_year,
            "break_even_flex_inr_kwh": result.break_even_flex_inr_kwh,
            "break_even_flex_reason": _break_even_flex_reason(result),
            "break_even_outage_days_per_year": result.break_even_outage_days_per_year,
            "break_even_outage_days_reason": _break_even_outage_reason(result),
            "core_cost_excludes": "; ".join(result.core_cost.excludes),
            "resilience_cost_excludes": "; ".join(result.resilience_cost.excludes),
            "loss_reason": result.reasons.get("loss", ""),
            "failure_reason": result.reasons.get("failure", ""),
            "deferral_reason": result.reasons.get("deferral", ""),
            "core_anchor_reason": result.reasons.get("core_anchor", ""),
        }
        base.update(
            {
                "n_opt_in_relays": result.core_params.n_opt_in_relays,
                "n_pump_starters": result.core_params.n_pump_starters,
                "n_evse": result.core_params.n_evse,
                "core_include_modem": result.core_params.include_modem,
                "core_life_years": result.core_params.life_years,
                "resilience_bess_kwh": result.resilience_params.bess_kwh,
                "resilience_pcs_kw": result.resilience_params.pcs_kw,
                "resilience_life_years": result.resilience_params.life_years,
            }
        )
        for prefix, item in (
            ("core_annual_inr", result.core_cost.annual_inr),
            ("resilience_annual_inr", result.resilience_cost.annual_inr),
            ("verified_flex_value_inr_year", result.verified_flex_value_inr_year),
            ("tod_saving_inr_year", result.tod_saving_inr_year),
            ("resilience_value_inr_year", result.resilience_value_inr_year),
            ("core_net_inr_year", result.core_net_inr_year),
            ("resilience_net_inr_year", result.resilience_net_inr_year),
            ("total_net_inr_year", result.total_net_inr_year),
        ):
            base[f"{prefix}_low"] = item.low
            base[f"{prefix}_point"] = item.point
            base[f"{prefix}_high"] = item.high
        base["core_capex_inr"] = result.core_cost.capex_inr.point
        base["core_capex_annual_inr"] = result.core_cost.capex_annual_inr.point
        base["core_opex_annual_inr"] = result.core_cost.opex_annual_inr.point
        base["resilience_capex_inr"] = result.resilience_cost.capex_inr.point
        base["resilience_capex_annual_inr"] = result.resilience_cost.capex_annual_inr.point
        base["resilience_cost_complete"] = result.resilience_cost.complete
        rows.append(base)
    return rows


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _fmt_money(value: Any, reason: str = "no committed evidence") -> str:
    if value is None or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return reason if reason.startswith("n/a") else f"n/a — {reason}"
    return f"{float(value):,.0f}"


def _fmt_num(value: Any, digits: int = 1, reason: str = "no committed evidence") -> str:
    if value is None or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return reason if reason.startswith("n/a") else f"n/a — {reason}"
    return f"{float(value):,.{digits}f}"


def _fmt_triple(row: Mapping[str, Any], prefix: str, reason: str, money: bool = True) -> str:
    values = [row.get(f"{prefix}_{part}") for part in ("low", "point", "high")]
    if any(value is None or not math.isfinite(float(value)) for value in values):
        return f"n/a — {reason}"
    if money:
        return " / ".join(f"{float(value):,.0f}" for value in values)
    return " / ".join(f"{float(value):,.1f}" for value in values)


def _triple_finite(row: Mapping[str, Any], prefix: str) -> bool:
    return all(
        row.get(f"{prefix}_{part}") is not None and math.isfinite(float(row[f"{prefix}_{part}"]))
        for part in ("low", "point", "high")
    )


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    out = [
        "| " + " | ".join(str(header) for header in headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for row in rows:
        cells = [str(cell).replace("|", "\\|").replace("\n", " ") for cell in row]
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return "" if math.isnan(value) else f"{value:.6g}"
    if isinstance(value, int):
        return str(value)
    return str(value).replace(",", ";").replace("\n", " ")


def render_csv(rows: Sequence[Mapping[str, Any]]) -> str:
    """Deterministic wide CSV: one row per segment, empty cells mean not computed."""
    lines = [",".join(CSV_COLUMNS)]
    for row in rows:
        lines.append(",".join(_csv_cell(row.get(column)) for column in CSV_COLUMNS))
    return "\n".join(lines) + "\n"


def render_markdown(
    rows: Sequence[Mapping[str, Any]],
    results: Sequence[SegmentResult],
    assumptions: Mapping[str, Assumption],
    context: Mapping[str, Any],
) -> str:
    """The generated results page. Prose is fixed template text around computed values."""
    by_segment = {row["segment"]: row for row in rows}
    lines: list[str] = [
        "# Benefit/cost model by DT loading segment",
        "",
        "<!-- Generated by `make economics` from `results/economics.csv` "
        "(src/dtg/experiments/economics.py). Do not edit by hand. -->",
        "",
        f"**{BANNER}**",
        "",
        (
            "This is the economics slide's table, not a business case. It prices **Core** and "
            "**Resilience** separately, per DT loading segment, using only the cost leaves in "
            "`config/assumptions.yaml` and the committed result tables named below. Every missing input "
            "is shown as `n/a` with a reason; no payback, IRR, market-size or observed-reliability "
            "claim is made."
        ),
        "",
        f"_{NOT_A_QUOTE}_",
        "",
        "## Headline (not a single ROI)",
        "",
    ]

    bridge = by_segment.get("bridge")
    below = by_segment.get("below_watchlist")
    if bridge is not None:
        lines.append(
            "- **Bridge (> 90 % peak pu):** Core costs "
            f"₹{_fmt_money(bridge['core_annual_inr_point'])}/yr (point; low–high "
            f"{_fmt_triple(bridge, 'core_annual_inr', 'not computed')}). The committed ToD delta is "
            f"₹{_fmt_money(bridge['tod_saving_inr_year_point'])}/yr (positive = saving), so Core does "
            "not recover on the energy bill alone. The break-even verified-flex price is "
            f"₹{_fmt_num(bridge['break_even_flex_inr_kwh'], 2, 'not meaningful')}/kWh. Resilience "
            f"costs ₹{_fmt_money(bridge['resilience_annual_inr_point'])}/yr as a **floor** (BESS O&M "
            "is excluded). The committed 6-hour daily outage pair avoids "
            f"{_fmt_num(bridge['essential_eens_avoided_kwh_year'], 1)} kWh/yr essential EENS and "
            f"{_fmt_num(bridge['nonessential_eens_avoided_kwh_year'], 1)} kWh/yr non-essential at the "
            "committed VoLLs, worth "
            f"₹{_fmt_money(bridge['resilience_value_inr_year_point'])}/yr **only if that stress "
            "outage repeated every day**; the break-even is "
            f"{_fmt_num(bridge['break_even_outage_days_per_year'], 1)} six-hour outage days/year. "
            "This is **not a BESS payback**: the paired no-control run also carries the 30 kWh "
            "battery and simply does not manage it."
        )
    if below is not None:
        lines.append(
            "- **Below watchlist (< 0.80 peak pu):** Core costs "
            f"₹{_fmt_money(below['core_annual_inr_point'])}/yr against a "
            f"₹{_fmt_money(below['tod_saving_inr_year_point'])}/yr ToD saving; the break-even "
            f"verified-flex price is ₹{_fmt_num(below['break_even_flex_inr_kwh'], 2, 'not meaningful')}"
            "/kWh. The sweep's own rule says **do not deploy** on a lightly loaded DT."
        )
    lines.append(
        "- **Approaching (0.80–0.90 pu) and post-reinforcement:** no committed scenario sits in the "
        "band and none represents a reinforced node. Costs are shown; every benefit is "
        "`n/a — no committed scenario in this band`. That is a limitation, not a zero."
    )
    lines.extend(
        [
            "",
            "## Segment definitions",
            "",
            _md_table(
                ("Segment", "Loading band", "Role", "What the model does"),
                [
                    (
                        row["label"],
                        row["peak_band_pu"],
                        row["role"],
                        row["core_anchor_reason"],
                    )
                    for row in rows
                ],
            ),
            "",
        ]
    )
    lines.extend(
        [
            (
                "The segment is the **no-control peak pu** of the paired run, not the mean: the "
                "reinforcement trigger and the thermal constraint are peak phenomena, and `peak_pu` is the "
                "only loading metric carried by every committed result file. The 0.80/0.90 bands come from "
                "a **press report** of a CEA advisory (6 Jul 2026); the primary PDF is not in this repo, so "
                "they are scenario labels, not verified regulation. Exactly 0.80 is approaching; exactly "
                "0.90 is approaching, because the reported rule is `> 90 %`."
            ),
            "",
            "## Annual cost by segment",
            "",
            _md_table(
                (
                    "Segment",
                    "Core capex ₹",
                    "Core capex ₹/yr",
                    "Core O&M ₹/yr",
                    "Core annual ₹/yr (low / point / high)",
                    "Resilience capex ₹",
                    "Resilience capex ₹/yr",
                    "Resilience annual ₹/yr (low / point / high)",
                    "Cost complete?",
                ),
                [
                    (
                        row["label"],
                        _fmt_money(row["core_capex_inr"]),
                        _fmt_money(row["core_capex_annual_inr"]),
                        _fmt_money(row["core_opex_annual_inr"]),
                        _fmt_triple(row, "core_annual_inr", "not computed"),
                        _fmt_money(row["resilience_capex_inr"]),
                        _fmt_money(row["resilience_capex_annual_inr"]),
                        _fmt_triple(row, "resilience_annual_inr", "not computed"),
                        "Core: named scope; Resilience: floor (BESS O&M excluded)"
                        if not row["resilience_cost_complete"]
                        else "yes",
                    )
                    for row in rows
                ],
            ),
            "",
            "**Core scope.** One edge gateway; `n_opt_in_relays` opt-in relays and `n_pump_starters` pump "
            "starters at `economics.capex.smart_relay_inr`; `n_evse` EVSE retrofit controllers at "
            "`economics.capex.evse_controller_inr`; the cellular modem is not added because the gateway "
            "leaf already includes it (the register says never both). O&M is 12 × (SIM + maintenance + "
            "operator FTE share). Software/SaaS, DISCOM/HES integration and financing have no leaf and are "
            "excluded, not zero.",
            "",
            "**Resilience scope.** The committed `outage_6h_30kwh_busbar` battery (30 kWh / 15 kW) at the "
            "`economics.bess.*` prices plus `bess_isolation_inr`; BESS O&M, insurance, replacement and "
            "critical-bus wiring have no leaf and are excluded, not zero. The annual figure is a floor.",
            "",
            "## Core and Resilience input counts",
            "",
            _md_table(
                (
                    "Segment",
                    "Opt-in relays",
                    "Pump starters",
                    "EVSE controllers",
                    "Modem",
                    "Core life (yr)",
                    "BESS kWh",
                    "PCS kW",
                    "BESS life (yr)",
                ),
                [
                    (
                        row["label"],
                        row["n_opt_in_relays"],
                        row["n_pump_starters"],
                        row["n_evse"],
                        "yes" if row["core_include_modem"] else "no",
                        f"{row['core_life_years']:g}",
                        f"{row['resilience_bess_kwh']:g}",
                        f"{row['resilience_pcs_kw']:g}",
                        f"{row['resilience_life_years']:g}",
                    )
                    for row in rows
                ],
            ),
            "",
            "The counts are scenario/deployment parameters, not prices: the opt-in relay count is the "
            "committed loading row's `opt_in_circuits_n`; pump starters are "
            "`neighbourhood.dt_light_pumps_count` or `pumps.count`; EVSE controllers are "
            "`ev_yard.vehicles`; the BESS size is the committed `outage_6h_30kwh_busbar` configuration "
            "and its scenario override. The asset lives are finance parameters, not leaves.",
            "",
            "## Benefits by segment",
            "",
            _md_table(
                (
                    "Segment",
                    "Verified flex kWh/yr",
                    "Flex value @ ToD premium ₹/yr (low / point / high)",
                    "ToD saving ₹/yr (low / point / high)",
                    "Loss reduction ₹/yr",
                    "Failure value ₹/yr",
                    "Deferral ₹/yr",
                    "Essential EENS avoided kWh/yr",
                    "Non-essential EENS avoided kWh/yr",
                    "Resilience value ₹/yr (low / point / high)",
                ),
                [
                    (
                        row["label"],
                        _fmt_num(row["verified_flex_kwh_year"], 1, "no committed scenario in this band"),
                        _fmt_triple(
                            row, "verified_flex_value_inr_year", "no committed scenario in this band"
                        ),
                        _fmt_triple(row, "tod_saving_inr_year", "no committed scenario in this band"),
                        _fmt_money(row["loss_reduction_inr_year"], row["loss_reason"]),
                        _fmt_money(row["failure_value_inr_year"], row["failure_reason"]),
                        _fmt_money(row["deferral_inr_year"], row["deferral_reason"]),
                        _fmt_num(row["essential_eens_avoided_kwh_year"], 1, "no committed outage scenario"),
                        _fmt_num(
                            row["nonessential_eens_avoided_kwh_year"],
                            1,
                            "no committed outage scenario",
                        ),
                        _fmt_triple(row, "resilience_value_inr_year", "no committed outage scenario"),
                    )
                    for row in rows
                ],
            ),
            "",
            "**Do not add them all.** `verified_flex_kwh` is the physical energy behind the ToD delta: its "
            "value at the evening ToD premium is an energy-only **memo** line, not a second saving. The net "
            "column uses the ToD delta, not the memo, to avoid double counting. The loss, failure and "
            "deferral lines are `n/a` because the committed evidence does not support them; see the "
            "exclusions. The Resilience value is the same in every row because it comes from the outage "
            "pair and depends on the outage schedule and critical load, not on the DT loading band; the "
            "paired no-control run also carries the 30 kWh battery but does not manage it, so the delta is "
            "the value of **managed storage**, not a no-battery counterfactual. Do not read the Resilience "
            "net as a BESS payback.",
            "",
            "## Net and break-even",
            "",
            _md_table(
                (
                    "Segment",
                    "Core net ₹/yr (low / point / high)",
                    "Resilience net ₹/yr (low / point / high)",
                    "Total net ₹/yr (low / point / high)",
                    "Break-even verified-flex ₹/kWh",
                    "Break-even 6-hour outage days/yr",
                ),
                [
                    (
                        row["label"],
                        _fmt_triple(row, "core_net_inr_year", "no committed core scenario"),
                        _fmt_triple(row, "resilience_net_inr_year", "no committed outage scenario"),
                        _fmt_triple(row, "total_net_inr_year", "one or more lines not computed"),
                        _fmt_num(row["break_even_flex_inr_kwh"], 2, "not meaningful"),
                        _fmt_num(row["break_even_outage_days_per_year"], 1, "not meaningful"),
                    )
                    for row in rows
                ],
            ),
            "",
            "**Do not read the total net as a deployment recommendation.** Core and Resilience are "
            "separately funded products; the Core net is the test for deploying Core, and it is negative in "
            "both anchored segments. The Resilience net is the reliability service, and its value depends "
            "on the outage frequency. The total net is their arithmetic sum, not a combined business case.",
            "",
            "The net column is **known-lines-only**: it excludes the `n/a` loss, failure and (below the "
            "threshold) deferral lines. Low/high are all leaf lows/highs together; net low pairs low "
            "benefits with high costs, net high the reverse. This is a scenario bracket, not a statistical "
            "confidence interval. The total net uses the stress-case annualisation of the EENS value; read "
            "the break-even outage frequency alongside it, not instead of it.",
            "",
            "## Sensitivity and finance",
            "",
        ]
    )

    finance = context.get("finance", [])
    if finance:
        lines.append(
            _md_table(
                ("Finance input", "Value", "Source / status"),
                [(item.get("item", ""), item.get("value", ""), item.get("source", "")) for item in finance],
            )
        )
        lines.append("")
    lines.extend(
        [
            (
                "Capex is straight-lined over the stated life with **no discount rate**. The life is a "
                "scenario parameter because `config/assumptions.yaml` has no finance leaf; it is not a "
                "sourced cost. All price ranges are the leaves' own `range` values."
            ),
            "",
            "## Inputs and sources",
            "",
            _md_table(
                ("Leaf", "Point", "Range", "Unit", "Tier", "Source"),
                [
                    *[
                        (
                            key,
                            f"{assumptions[key].point:,.6g}",
                            (
                                f"[{assumptions[key].low:,.6g}, {assumptions[key].high:,.6g}]"
                                if assumptions[key].low != assumptions[key].high
                                else "point only"
                            ),
                            assumptions[key].unit,
                            assumptions[key].tier,
                            assumptions[key].source,
                        )
                        for key in ASSUMPTION_KEYS
                        if key in assumptions
                    ],
                    *(
                        [
                            (
                                "tariff.grid_tod_summer_bands",
                                f"max positive band {premium['fraction']:.0%}",
                                str(premium.get("value", "")),
                                "% of base",
                                str(premium.get("tier", "A")),
                                str(premium.get("source", "")),
                            )
                        ]
                        if (premium := context.get("premium"))
                        else []
                    ),
                ],
            ),
            "",
            (
                "The BESS size, relay/EVSE/pump counts and asset lives are scenario or deployment "
                "parameters, not prices: the committed `outage_6h_30kwh_busbar` scenario sets 30 kWh / "
                "15 kW; the sweep loading rows carry the opt-in circuit counts; `ev_yard.vehicles` and "
                "`pumps.count` give the DT-REF endpoint counts. They are recorded in the manifest."
            ),
            "",
            "## Exact committed rows used",
            "",
        ]
    )

    source_rows = context.get("source_rows", [])
    if source_rows:
        lines.append(
            _md_table(
                ("Segment", "Benefit", "File", "CSV lines", "Scenario", "Controllers", "Values"),
                [
                    (
                        item.get("segment", ""),
                        item.get("benefit", ""),
                        item.get("file", ""),
                        item.get("csv_lines", ""),
                        item.get("scenario", ""),
                        item.get("controllers", ""),
                        item.get("values", ""),
                    )
                    for item in source_rows
                ],
            )
        )
    else:
        lines.append("No source rows recorded.")
    lines.extend(["", "## Evidence files", ""])

    source_files = context.get("source_results", {})
    if source_files:
        lines.append(
            _md_table(
                ("File", "SHA-256", "Manifest", "Source git SHA", "Manifest hash match", "Used for"),
                [
                    (
                        path,
                        item.get("sha256", ""),
                        item.get("manifest", ""),
                        item.get("manifest_git_sha", ""),
                        (
                            "yes"
                            if item.get("hash_checked") and item.get("outputs_match")
                            else ("not declared" if not item.get("hash_checked") else "**NO**")
                        ),
                        item.get("used_for", ""),
                    )
                    for path, item in source_files.items()
                ],
            )
        )
    lines.extend(
        [
            "",
            "## Formulas",
            "",
            _md_table(
                ("Quantity", "Formula"),
                [(name, formula) for name, formula in FORMULAS.items()],
            ),
            "",
            "## What is not included",
            "",
            *[f"- {item}" for item in EXCLUSIONS],
            "",
            "## What this model cannot answer",
            "",
            *[f"- {item}" for item in QUESTIONS],
            "",
            "## Team decisions needed",
            "",
            *[f"- {item}" for item in context.get("team_decisions", TEAM_DECISIONS)],
            "",
            "## Provenance and caveats",
            "",
            (
                "`docs/PROVENANCE.md` is not edited by this branch. The coordinator adds one AI-assisted "
                "row for the model and the source rows for any newly cited document. The CEA 80/90 % "
                "bands are press-only; the cost inputs are public list/tender prices, not quotations; the "
                "committed results are synthetic simulations, not field data."
            ),
            "",
            "See `docs/economics-method.md` for the method, `docs/economics-inputs.md` for the cost "
            "evidence and `docs/metrics.md` for the metric definitions.",
            "",
        ]
    )
    return "\n".join(lines)


def _json_safe(value: Any) -> Any:
    if isinstance(value, float):
        return None if math.isnan(value) else value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def build(
    results: Sequence[SegmentResult],
    *,
    assumptions: Mapping[str, Assumption],
    context: Mapping[str, Any],
    results_version: str | None = None,
) -> tuple[str, str, dict[str, Any]]:
    """Return ``(markdown, csv, manifest)``. No files are written and no timestamp is added."""
    rows = table_rows(results)
    markdown = render_markdown(rows, results, assumptions, context)
    csv_text = render_csv(rows)
    outputs = {
        "economics.md": _text_sha256(markdown),
        "economics.csv": _text_sha256(csv_text),
    }
    manifest = {
        "generator": "dtg.experiments.economics",
        "issue": 68,
        "synthetic": True,
        "banner": BANNER,
        "not_a_quote": NOT_A_QUOTE,
        "segments": [
            {
                "key": segment.key,
                "label": segment.label,
                "band": segment.band,
                "role": segment.role,
                "note": segment.note,
            }
            for segment in SEGMENTS
        ],
        "thresholds": {
            "watchlist_pu": WATCHLIST_PU,
            "augmentation_pu": AUGMENTATION_PU,
            "source": "press-reported CEA advisory, 6 Jul 2026; primary PDF not retrievable",
            "boundary_rule": "0.80 -> approaching; 0.90 -> approaching; > 0.90 -> bridge",
        },
        "annualisation": {
            "days_per_year": DAYS_PER_YEAR,
            "step_hours": STEP_H,
            "method": "scale the committed run to 365 days; stress-case for EENS",
            "caveat": "the committed run is 3 days, not an annual measurement",
        },
        "finance": context.get("finance", []),
        "counts": context.get("counts", {}),
        "premium": context.get("premium", {}),
        "assumptions": {key: item.as_dict() for key, item in assumptions.items()},
        "source_results": context.get("source_results", {}),
        "source_rows": context.get("source_rows", []),
        "formulas": FORMULAS,
        "exclusions": list(EXCLUSIONS),
        "questions": list(QUESTIONS),
        "team_decisions": context.get("team_decisions", list(TEAM_DECISIONS)),
        "rows": _json_safe(rows),
        "outputs": outputs,
    }
    if results_version is not None:
        manifest["results_version"] = results_version
    return markdown, csv_text, manifest
