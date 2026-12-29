"""Second-life BESS cost sensitivity for the 30 kWh critical-bus battery (#181).

Compares a new stationary LFP pack with a second-life pack, both delivering the same 30 kWh usable
over a 10-year horizon. Output per arm: capex, replacements, levelised INR per kWh delivered, NPV of
cost at the discount rate in ``bess_secondlife.discount_rate``, and (where the committed outage pair
gives it) the outage-resilience value and the break-even number of stress days per year.

SYNTHETIC sensitivity, not field data. Every input is a sourced range from
``config/assumptions.yaml`` (block ``bess_secondlife``, plus the BESS cost leaves in ``economics.bess``),
documented with URLs and tiers in ``docs/research/secondlife-bess.md``. No second-life supplier quote
was obtained. Tier-C inputs are sensitivity inputs only and are not headline claims.

No file I/O here; ``scripts/secondlife_report.py`` loads the register and the committed result tables.

Method (per arm, annual steps, year-end discounting of O&M and energy, capex at t=0)
-----------------------------------------------------------------------------------
* Pack replacement interval T = min( (SoH_start - SoH_EoL) / fade , cycle_life / cycles_per_year ,
  calendar_cap ), where the cycle term applies only to the new arm and the calendar cap only to the
  second-life arm (no sourced remaining cycle budget for second-life packs).
* Replacements in the horizon H = ceil(H / T) - 1 (a replacement exactly at year H is not counted).
* Capex(t=0) = nameplate x pack price + PCS + isolation + installation fraction x hardware.
  Second-life nameplate = usable_kwh / SoH_start, so both arms deliver the same starting usable energy.
* Replacement at t = k T costs nameplate x pack price x (1 + installation fraction) (battery block only;
  PCS and isolation are assumed to last the horizon, a stated assumption with no sourced life).
* O&M = om_frac x capex(t=0) every year.
* Delivered kWh in year y = cycles_per_year x nameplate x SoH(mid-year), SoH decaying by the fade rate
  from the last replacement.
* LCOS = PV(cost) / PV(delivered kWh). NPV of cost = -PV(cost).
* Outage value per year = (essential EENS avoided x VoLL + non-essential avoided x discomfort) x 365 /
  run_days, from the committed ``outage_6h_30kwh_busbar`` pair. That pair compares dispatch management
  with and without the same battery, so the value is the value of managed storage, not a BESS payback.
  Break-even = stress days per year at which PV(outage value) equals PV(cost).

Cost direction: ``low`` = each input at its cost-favourable bound, ``high`` = its cost-unfavourable
bound, ``central`` = point values. Cycles per day is not varied in low/high (more cycles raise both
replacements and delivered kWh, so LCOS is not monotone in it); it is reported as a separate
throughput sensitivity.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from dtg.experiments import economics as E

NAN = float("nan")
BANNER = (
    "SYNTHETIC sensitivity, not field data. Costs are sourced ranges and assumptions from "
    "config/assumptions.yaml (block bess_secondlife); no supplier quote, no measured fade, no "
    "field outage record. No payback, bankability or market claim is made."
)
HORIZON_YEARS = 10
USABLE_KWH = 30.0
CASES = ("low", "central", "high")
# Cost direction per register leaf: True = a higher value raises cost (cost-unfavourable is high).
COST_DIRECTION = {
    "economics.bess.energy_inr_kwh": True,
    "economics.bess.pcs_inr_kw": True,
    "economics.bess.installation_frac": True,
    "economics.capex.bess_isolation_inr": True,
    "bess_secondlife.secondlife_price_ratio": True,
    "bess_secondlife.repurposing_usd_kwh": True,
    "bess_secondlife.soh_start": False,
    "bess_secondlife.eol_soh_secondlife": True,
    "bess_secondlife.eol_soh_new": True,
    "bess_secondlife.capacity_fade_pp_per_yr": True,
    "bess_secondlife.cycle_life_new": False,
    "bess_secondlife.secondlife_life_cap_years": False,
    "bess_secondlife.om_frac_per_yr": True,
}
VARIED_KEYS = tuple(COST_DIRECTION)


@dataclass(frozen=True)
class ArmParams:
    """Inputs for one storage arm. Fractions are 0-1; money is INR; ``fade_per_yr`` is a fraction."""

    arm: str
    nameplate_kwh: float
    soh_start: float
    fade_per_yr: float
    eol_soh: float
    cycles_per_yr: float
    cycle_life: float | None
    life_cap_years: float | None
    pack_inr_kwh: float
    pcs_inr_kw: float
    pcs_kw: float
    isolation_inr: float
    installation_frac: float
    om_frac: float
    discount_rate: float
    horizon: int = HORIZON_YEARS

    def __post_init__(self) -> None:
        finite = (
            self.nameplate_kwh, self.soh_start, self.fade_per_yr, self.eol_soh, self.cycles_per_yr,
            self.pack_inr_kwh, self.pcs_inr_kw, self.pcs_kw, self.isolation_inr,
            self.installation_frac, self.om_frac, self.discount_rate,
        )  # fmt: skip
        if not all(math.isfinite(value) for value in finite):
            raise ValueError(f"{self.arm}: all arm inputs must be finite")
        if self.nameplate_kwh <= 0 or self.cycles_per_yr <= 0 or self.horizon <= 0:
            raise ValueError(f"{self.arm}: nameplate, cycles and horizon must be positive")
        if not 0 < self.soh_start <= 1:
            raise ValueError(f"{self.arm}: soh_start must be in (0, 1]")
        if not 0 <= self.eol_soh < self.soh_start:
            raise ValueError(f"{self.arm}: eol_soh must be below soh_start")
        if self.fade_per_yr <= 0:
            raise ValueError(f"{self.arm}: fade must be positive")
        if self.discount_rate < 0:
            raise ValueError(f"{self.arm}: discount rate must be non-negative")


def replacement_interval_years(arm: ArmParams) -> float:
    """Years between pack replacements: the tightest of the fade, cycle and calendar limits."""
    limits = [(arm.soh_start - arm.eol_soh) / arm.fade_per_yr]
    if arm.cycle_life is not None:
        limits.append(arm.cycle_life / arm.cycles_per_yr)
    if arm.life_cap_years is not None:
        limits.append(arm.life_cap_years)
    interval = min(limits)
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError(f"{arm.arm}: replacement interval must be positive and finite")
    return interval


def replacement_count(horizon: float, interval: float) -> int:
    """Replacements strictly inside the horizon: ceil(H / T) - 1, rounded to kill float noise."""
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("replacement interval must be positive and finite")
    ratio = round(horizon / interval, 9)
    return max(0, math.ceil(ratio) - 1)


def replacement_times(horizon: float, interval: float) -> list[float]:
    """Times k x T (k = 1, 2, ...) of each replacement inside the horizon."""
    return [k * interval for k in range(1, replacement_count(horizon, interval) + 1)]


def discount_factor(t: float, rate: float) -> float:
    return (1.0 + rate) ** (-t)


def annuity(horizon: int, rate: float) -> float:
    """PV of 1 INR at the end of each year 1..H."""
    return sum(discount_factor(t, rate) for t in range(1, horizon + 1))


@dataclass(frozen=True)
class ArmResult:
    arm: str
    capex_inr: float
    replacement_interval_yr: float
    n_replacements: int
    pv_capex_inr: float
    pv_replacement_inr: float
    pv_om_inr: float
    pv_cost_inr: float
    pv_kwh: float
    lcos_inr_per_kwh: float
    npv_cost_inr: float
    kwh_year1: float
    kwh_final_year: float


def arm_results(arm: ArmParams) -> ArmResult:
    """Capex, replacements, PV of cost and levelised cost for one arm (no outage value)."""
    h = arm.horizon
    energy = arm.nameplate_kwh * arm.pack_inr_kwh
    pcs = arm.pcs_kw * arm.pcs_inr_kw
    hardware = energy + pcs
    capex = hardware + arm.isolation_inr + arm.installation_frac * hardware
    interval = replacement_interval_years(arm)
    times = replacement_times(h, interval)
    replacement_cost = arm.nameplate_kwh * arm.pack_inr_kwh * (1.0 + arm.installation_frac)
    pv_replacement = sum(replacement_cost * discount_factor(t, arm.discount_rate) for t in times)
    om_per_year = arm.om_frac * capex
    pv_om = sum(om_per_year * discount_factor(y + 1, arm.discount_rate) for y in range(h))
    pv_kwh = 0.0
    kwh_year: list[float] = []
    for y in range(h):
        mid = y + 0.5
        last = max([0.0] + [t for t in times if t <= mid])
        soh = max(0.0, arm.soh_start - arm.fade_per_yr * (mid - last))
        kwh = arm.cycles_per_yr * arm.nameplate_kwh * soh
        kwh_year.append(kwh)
        pv_kwh += kwh * discount_factor(y + 1, arm.discount_rate)
    pv_capex = capex
    pv_cost = pv_capex + pv_replacement + pv_om
    lcos = pv_cost / pv_kwh if pv_kwh > 0 else NAN
    return ArmResult(
        arm=arm.arm,
        capex_inr=capex,
        replacement_interval_yr=interval,
        n_replacements=len(times),
        pv_capex_inr=pv_capex,
        pv_replacement_inr=pv_replacement,
        pv_om_inr=pv_om,
        pv_cost_inr=pv_cost,
        pv_kwh=pv_kwh,
        lcos_inr_per_kwh=lcos,
        npv_cost_inr=-pv_cost,
        kwh_year1=kwh_year[0],
        kwh_final_year=kwh_year[-1],
    )


@dataclass(frozen=True)
class OutageValue:
    value_per_run_inr: float
    run_days: float
    annual_inr: float
    per_stress_day_inr: float


def outage_value(
    essential_avoided_kwh: float,
    nonessential_avoided_kwh: float,
    run_days: float,
    *,
    unmet_inr_kwh: float,
    discomfort_inr_kwh: float,
) -> OutageValue:
    """Committed paired-run value, scaled to a year with the same convention as economics.py."""
    if not (math.isfinite(run_days) and run_days > 0):
        raise ValueError("run_days must be positive and finite")
    per_run = essential_avoided_kwh * unmet_inr_kwh + nonessential_avoided_kwh * discomfort_inr_kwh
    return OutageValue(
        value_per_run_inr=per_run,
        run_days=run_days,
        annual_inr=per_run * E.DAYS_PER_YEAR / run_days,
        per_stress_day_inr=per_run / run_days,
    )


def breakeven_stress_days_per_year(
    pv_cost_inr: float, per_stress_day_inr: float, horizon: int, rate: float
) -> float:
    """Stress days per year whose PV of outage value equals the PV of cost. NaN when no value per day."""
    if per_stress_day_inr <= 0 or not math.isfinite(per_stress_day_inr):
        return NAN
    return pv_cost_inr / (per_stress_day_inr * annuity(horizon, rate))


def pv_outage_value(value: OutageValue, horizon: int, rate: float) -> float:
    return value.annual_inr * annuity(horizon, rate)


def _pick(assumption: E.Assumption, case: str, cost_increases_with_value: bool) -> float:
    """Point, or the favourable/unfavourable bound of the register range for a low/high case."""
    if case == "central" or assumption.low == assumption.high:
        return assumption.point
    if case not in CASES:
        raise ValueError(f"unknown case {case!r}")
    high_is_unfavourable = cost_increases_with_value
    if case == "high":
        return assumption.high if high_is_unfavourable else assumption.low
    return assumption.low if high_is_unfavourable else assumption.high


def build_arms(
    cfg: Mapping[str, Any],
    *,
    case: str = "central",
    pcs_kw: float = 15.0,
    usable_kwh: float = USABLE_KWH,
    cycles_per_day: float | None = None,
    discount_rate: float | None = None,
    ratio: float | None = None,
) -> tuple[ArmParams, ArmParams]:
    """(new LFP, second-life) arms for one case, read from the register with no hardcoded values.

    Second-life price, defined once, per nameplate kWh (same system basis as the new arm):
    ``DC-block price x acquisition ratio + repurposing`` for the central and high cases. In the low case
    the ratio is taken as all-in (it already includes repurposing), so repurposing is zero there.
    ``ratio`` overrides the acquisition ratio (used by the break-even solver).
    """

    def pick(key: str) -> float:
        return _pick(E.assumption(cfg, key), case, COST_DIRECTION[key])

    cycles = (
        E.assumption(cfg, "bess_secondlife.cycles_per_day").point
        if cycles_per_day is None
        else cycles_per_day
    )
    rate = (
        E.assumption(cfg, "bess_secondlife.discount_rate").point if discount_rate is None else discount_rate
    )
    fx = E.assumption(cfg, "bess_secondlife.fx_inr_per_usd").point
    fade = pick("bess_secondlife.capacity_fade_pp_per_yr") / 100.0
    pcs_price = pick("economics.bess.pcs_inr_kw")
    isolation = pick("economics.capex.bess_isolation_inr")
    install = pick("economics.bess.installation_frac")
    om = pick("bess_secondlife.om_frac_per_yr")
    energy_new = pick("economics.bess.energy_inr_kwh")
    new = ArmParams(
        arm="new_lfp",
        nameplate_kwh=usable_kwh,
        soh_start=1.0,
        fade_per_yr=fade,
        eol_soh=E.assumption(cfg, "bess_secondlife.eol_soh_new").point,
        cycles_per_yr=cycles * E.DAYS_PER_YEAR,
        cycle_life=pick("bess_secondlife.cycle_life_new"),
        life_cap_years=None,
        pack_inr_kwh=energy_new,
        pcs_inr_kw=pcs_price,
        pcs_kw=pcs_kw,
        isolation_inr=isolation,
        installation_frac=install,
        om_frac=om,
        discount_rate=rate,
    )
    soh = pick("bess_secondlife.soh_start")
    repurposing_inr = 0.0 if case == "low" else pick("bess_secondlife.repurposing_usd_kwh") * fx
    acquisition = pick("bess_secondlife.secondlife_price_ratio") if ratio is None else ratio
    second_life = ArmParams(
        arm="second_life",
        nameplate_kwh=usable_kwh / soh,
        soh_start=soh,
        fade_per_yr=fade,
        eol_soh=pick("bess_secondlife.eol_soh_secondlife"),
        cycles_per_yr=cycles * E.DAYS_PER_YEAR,
        cycle_life=None,
        life_cap_years=pick("bess_secondlife.secondlife_life_cap_years"),
        pack_inr_kwh=energy_new * acquisition + repurposing_inr,
        pcs_inr_kw=pcs_price,
        pcs_kw=pcs_kw,
        isolation_inr=isolation,
        installation_frac=install,
        om_frac=om,
        discount_rate=rate,
    )
    return new, second_life


def check_new_arm_capex(
    cfg: Mapping[str, Any], pcs_kw: float = 15.0, usable_kwh: float = USABLE_KWH
) -> float:
    """Absolute gap between the new-arm central capex here and economics.resilience_cost (should be 0)."""
    assumptions = E.assumptions_from_config(cfg)
    reference = E.resilience_cost(
        assumptions, E.ResilienceCostParams(bess_kwh=usable_kwh, pcs_kw=pcs_kw)
    ).capex_inr.point
    new, _ = build_arms(cfg, case="central", pcs_kw=pcs_kw, usable_kwh=usable_kwh)
    return abs(arm_results(new).capex_inr - reference)


def breakeven_ratio(
    cfg: Mapping[str, Any],
    *,
    case: str = "central",
    cycles_per_day: float | None = None,
    pcs_kw: float = 15.0,
    lo: float = 0.0,
    hi: float = 2.0,
) -> float:
    """Second-life acquisition ratio at which second-life LCOS equals new-LFP LCOS, for one case.

    Second-life LCOS rises with the ratio (replacement count does not depend on price), so the root is
    found by bisection. Returns NaN when second-life is still dearer at ``lo`` (no ratio breaks even)
    and ``hi`` when it is still cheaper at ``hi`` (the root lies above the search bound).
    """
    new, _ = build_arms(cfg, case=case, pcs_kw=pcs_kw, cycles_per_day=cycles_per_day)
    target = arm_results(new).lcos_inr_per_kwh

    def gap(value: float) -> float:
        _, second = build_arms(cfg, case=case, pcs_kw=pcs_kw, cycles_per_day=cycles_per_day, ratio=value)
        return arm_results(second).lcos_inr_per_kwh - target

    if gap(lo) > 0:
        return NAN
    if gap(hi) < 0:
        return hi
    low, high = lo, hi
    for _ in range(80):
        mid = 0.5 * (low + high)
        if gap(mid) > 0:
            high = mid
        else:
            low = mid
    return 0.5 * (low + high)
