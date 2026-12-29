"""Synthetic uncontrolled load generators for the DT-REF reference neighbourhood (#22).

SYNTHETIC DATA. Every series here is a labelled model of business-as-usual demand for the reference
neighbourhood in ``docs/neighbourhood.md``. None of it is metered field data. Parameters come from
``config/assumptions.yaml``. All randomness comes from ``dtg.rng(seed, "loads", <class>)``, so the
same seed always gives the same loads.

Model, per 15-minute step (kW, with reactive power from each component's power factor):

- Household base: class base kW x normalised diurnal shape x per-household scale (lognormal, mean 1)
  x ``neighbourhood.household_scale``. The shape is normalised so its evening peak is 1.0, which makes
  the class base kW the diversified evening demand that the config notes describe. The seven shape
  parameters are fitted to the measured Prayas eMARC Uttar Pradesh summer shape (#94); they are
  synthetic-model parameters, not field measurements.
- Household cooling: ownership share x units x kW x f(T) x usage(hour) x on/off, with
  f(T) = clip((T - threshold) / (saturation - threshold), 0, 1). Air-conditioner ownership is the
  BEE/CLASP 2024 Composite-climate share (``neighbourhood.ac_ownership_pct``); coolers in the
  low-income class use ``neighbourhood.cooler_ownership_pct``. A household without the appliance has
  no cooling load from it. Usage is high 21:00-02:00, medium 13:00-18:00 and low otherwise, and
  on/off is a Bernoulli draw per household, per unit and per day, so appliances are not identical.
- Opt-in circuit: for the opt-in share of each class, and only for a household that owns the
  appliance, the cooling is a separate controllable load ``HH-<n>-AC`` (T2, OPT_IN, consent). The rest
  of that household is behavioural.
- Shops: open 09:00-22:00 on the diurnal shape. A constant 0.2 kW refrigerator runs in 40 % of shops.
- E-rickshaw yard: uncontrolled. Each vehicle charges at full power from arrival until its energy need
  is met or it departs. Arrival and departure are drawn on the 15-minute grid.
- Pumps: business-as-usual windows. Each pump runs ``pumps.daily_run_h`` from its window start.
- Critical bus: clinic (5 kW with small noise) and telecom tower (3 kW flat), tier T0. On heat-alert
  days (#97) an optional community cooling centre (``heat_resilience.cooling_centre_kw``, default 0)
  is added as a T0 critical-bus load; it exists only on alert days and is never curtailed.
- Low-income opt-in cooling circuits carry ``vulnerable=True`` (the heat-resilience group); the flag
  has no effect outside heat-alert steps.
- Street lighting: 4 kW from 18:30 to 05:30.

Feeders and phases follow ``docs/neighbourhood.md``. The household feeder split is TBD in that
document (open item 1), so households are spread evenly across F1, F2 and F3 here.
Single-phase customers are assigned A, B, C round-robin. The yard and pumps are three-phase.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import time
from typing import Any

import numpy as np
import pandas as pd

from dtg.config import value
from dtg.dispatch.assets import ControlLevel, FlexLoad, Tier
from dtg.rng import DEFAULT_SEED, rng
from dtg.schema import STEP, TZ
from dtg.simulator.heat_alert import HeatAlert
from dtg.simulator.renewable import pv_kw
from dtg.simulator.weather import load_weather, pick_days, to_15min

VARIANTS = ("DT-REF", "DT-LIGHT")
FEEDERS = ("F1", "F2", "F3")
PHASES = ("A", "B", "C")
META_COLUMNS = (
    "id",
    "load_class",
    "feeder",
    "phase",
    "tier",
    "control",
    "consent",
    "p_max_kw",
    "pf",
    "critical_bus",
    "vulnerable",
)
EV_COLUMNS = ("vehicle_id", "arrival", "departure", "energy_kwh", "charger_kw")

_STEP_NS = int(STEP.value)
_MIN_NS = 60 * 1_000_000_000
_HOUR_NS = 60 * _MIN_NS
_DAY_NS = 24 * _HOUR_NS


def correctly_rounded_hypot(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    """Elementwise ``sqrt(p**2 + q**2)`` that is correctly rounded on every platform.

    ``np.hypot`` delegates to the C library's ``hypot``, which is not required to be correctly
    rounded and differs between libm builds: Apple's libm returns the adjacent lower double for
    about 16 % of the operand pairs in the DT apparent-power range, glibc does not. The DT kVA
    therefore differed in the last bit between macOS and Linux, which surfaced as a one-ULP drift
    in the FORECAST event payload of the runner regression fixture.
    ``math.hypot`` is correctly rounded (CPython implements it with exact intermediate arithmetic),
    so the apparent power and everything derived from it are bit-reproducible across machines.
    """
    p_arr = np.asarray(p, dtype=float)
    q_arr = np.asarray(q, dtype=float)
    flat = [math.hypot(a, b) for a, b in zip(p_arr.ravel(), q_arr.ravel(), strict=True)]
    return np.array(flat, dtype=float).reshape(p_arr.shape)


@dataclass
class LoadSet:
    """Uncontrolled loads for one run. SYNTHETIC; see the module docstring.

    ``p_kw`` and ``q_kvar`` have one column per load id (``meta.id``). Power is positive for import
    from the 11 kV side. ``ev_requests`` has one row per vehicle per day. Each EV flex load is one
    such session, with id ``<vehicle_id>/<arrival date>``; the p_kw column is the vehicle id.
    """

    p_kw: pd.DataFrame
    q_kvar: pd.DataFrame
    meta: pd.DataFrame
    ev_requests: pd.DataFrame
    flex_loads: list[FlexLoad]
    provenance: dict[str, Any] = field(default_factory=dict)

    def totals(self) -> pd.DataFrame:
        """Return ``dt_p_kw``, ``dt_q_kvar`` and ``dt_kva`` per step, before PV."""
        p = self.p_kw.sum(axis=1).to_numpy()
        q = self.q_kvar.sum(axis=1).to_numpy()
        return pd.DataFrame(
            {"dt_p_kw": p, "dt_q_kvar": q, "dt_kva": correctly_rounded_hypot(p, q)},
            index=self.p_kw.index,
        )


def net_kva(loadset: LoadSet, pv_kw: pd.Series | np.ndarray | float = 0.0) -> pd.Series:
    """Return the DT apparent power in kVA with PV netted off: P_net = loads P - PV, Q unchanged.

    PV is at unity power factor, so it reduces P only. ``pv_kw`` is in kW: a Series aligned on the load
    index, an array of the same length, or a scalar.
    """
    totals = loadset.totals()
    index = loadset.p_kw.index
    if isinstance(pv_kw, pd.Series):
        pv_arr = pv_kw.reindex(index).to_numpy(dtype=float)
    else:
        pv_arr = np.broadcast_to(np.asarray(pv_kw, dtype=float), (len(index),))
    if np.isnan(pv_arr).any():
        raise ValueError("PV series does not cover the load index")
    p_net = totals["dt_p_kw"].to_numpy() - pv_arr
    kva = correctly_rounded_hypot(p_net, totals["dt_q_kvar"].to_numpy())
    return pd.Series(kva, index=index, name="net_kva")


def design_hot_inputs(
    cfg: dict[str, Any], seed: int = DEFAULT_SEED
) -> tuple[pd.DatetimeIndex, pd.Series, pd.Series]:
    """Return ``(index, ambient_c, pv_kw)`` for every design-hot day in the weather record.

    Days are those with a maximum at or above ``weather.design_hot_tmax_c``, all of them, in
    chronological order. The weather is observed Lucknow reanalysis (real data). The seed only
    controls the day order inside :func:`pick_days`.
    """
    fifteen = to_15min(load_weather())
    threshold = float(value(cfg, "weather.design_hot_tmax_c"))
    daily_max = fifteen["temperature_c"].groupby(fifteen.index.normalize()).max()
    n_days = int((daily_max >= threshold).sum())
    days = pick_days(fifteen, "design_hot", n_days, seed=seed, cfg=cfg)
    ambient = days["temperature_c"]
    pv = pv_kw(days["shortwave_wm2"], None, ambient, cfg=cfg)
    return days.index, ambient, pv


def daily_peak_kva(
    cfg: dict[str, Any],
    variant: str,
    index: pd.DatetimeIndex,
    ambient_c: pd.Series,
    pv: pd.Series,
    seed: int = DEFAULT_SEED,
) -> pd.Series:
    """Return the uncontrolled net DT kVA peak for each local day in ``index`` (synthetic loads)."""
    loads = generate_loads(index, ambient_c, cfg, seed, variant)
    kva = net_kva(loads, pv)
    return kva.groupby(kva.index.normalize()).max()


# ---------------------------------------------------------------------------- shape helpers


def _minutes_of(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def _mask(minutes: np.ndarray, start: int, end: int) -> np.ndarray:
    """True where the minute of day lies in [start, end). Wraps midnight when end <= start."""
    if start < end:
        return (minutes >= start) & (minutes < end)
    return (minutes >= start) | (minutes < end)


def _span(text: str) -> tuple[int, int]:
    start, end = text.replace("–", "-").split("-")
    return _minutes_of(start), _minutes_of(end)


DIURNAL_KEYS = (
    "diurnal_base",
    "diurnal_morning_centre_h",
    "diurnal_morning_amp",
    "diurnal_morning_sd_h",
    "diurnal_evening_centre_h",
    "diurnal_evening_amp",
    "diurnal_evening_sd_h",
)


def _bump(centre_h: float, sd_h: float, hours: np.ndarray) -> np.ndarray:
    """Circular Gaussian bump: the distance to the centre wraps around midnight."""
    distance = np.abs(hours - centre_h)
    distance = np.minimum(distance, 24.0 - distance)
    return np.exp(-0.5 * (distance / sd_h) ** 2)


def shape_parameters(cfg: dict[str, Any]) -> dict[str, float]:
    """Return the seven diurnal-shape parameters as a flat dict (the fitted-form parameterisation)."""
    return {key: float(value(cfg, f"load_model.{key}")) for key in DIURNAL_KEYS}


def _raw_shape(hours: np.ndarray, params: dict[str, float]) -> np.ndarray:
    """Unnormalised shape: a flat floor plus a morning and an evening circular Gaussian bump."""
    return (
        params["diurnal_base"]
        + params["diurnal_morning_amp"]
        * _bump(params["diurnal_morning_centre_h"], params["diurnal_morning_sd_h"], hours)
        + params["diurnal_evening_amp"]
        * _bump(params["diurnal_evening_centre_h"], params["diurnal_evening_sd_h"], hours)
    )


def diurnal_shape(minutes: np.ndarray, cfg: dict[str, Any]) -> np.ndarray:
    """Normalised diurnal shape at the given minutes of day; the evening peak equals 1.0.

    Two circular Gaussian bumps (morning 06:00-09:00, evening 19:00-23:00) on a flat floor. The
    floor is the low midday and night level. The normaliser is the maximum over a one-minute grid
    of the whole day, so the result does not depend on which minutes are passed in. The parameters
    are fitted to the measured Prayas eMARC Uttar Pradesh shape by scripts/fit_household_shape.py
    (#94); the generator itself remains synthetic.
    """
    params = shape_parameters(cfg)
    peak = float(_raw_shape(np.arange(1440) / 60.0, params).max())
    return _raw_shape(minutes / 60.0, params) / peak


def fit_diurnal_shape(
    minutes: np.ndarray,
    target: np.ndarray,
    morning_centre_h: tuple[float, float] = (5.0, 9.5),
    evening_centre_h: tuple[float, float] = (20.0, 24.0),
) -> dict[str, float]:
    """Fit the seven diurnal-shape parameters to a normalised target profile.

    Deterministic coarse grid search over the four centre/spread parameters, with the floor and the
    two amplitudes solved by linear least squares for each grid point (amplitudes are constrained
    non-negative). The score is the RMSE against the peak-normalised target on the supplied minutes,
    so the result does not depend on a random start or on the order of the input. Used by
    ``scripts/fit_household_shape.py``; the generator only reads the resulting parameters from the
    config.
    """
    hours = np.asarray(minutes, dtype=float) / 60.0
    values = np.asarray(target, dtype=float)
    if hours.shape != values.shape:
        raise ValueError("minutes and target must have the same shape")
    if not np.isfinite(values).all() or values.max() <= 0:
        raise ValueError("target must be finite with a positive peak")
    values = values / values.max()
    best: tuple[float, dict[str, float]] | None = None
    for m_c in np.arange(morning_centre_h[0], morning_centre_h[1] + 1e-9, 0.25):
        for m_sd in np.arange(0.5, 2.51, 0.25):
            moment = _bump(m_c, m_sd, hours)
            for e_c in np.arange(evening_centre_h[0], evening_centre_h[1] + 1e-9, 0.25):
                for e_sd in np.arange(1.0, 5.01, 0.25):
                    design = np.column_stack([np.ones_like(hours), moment, _bump(e_c, e_sd, hours)])
                    coefficients, *_ = np.linalg.lstsq(design, values, rcond=None)
                    if coefficients[1] < 0 or coefficients[2] < 0:
                        continue
                    model = design @ coefficients
                    if model.max() <= 0:
                        continue
                    score = float(np.sqrt(np.mean((model / model.max() - values) ** 2)))
                    if best is None or score < best[0]:
                        best = (
                            score,
                            {
                                "diurnal_base": round(float(coefficients[0]), 4),
                                "diurnal_morning_centre_h": round(float(m_c), 4),
                                "diurnal_morning_amp": round(float(coefficients[1]), 4),
                                "diurnal_morning_sd_h": round(float(m_sd), 4),
                                "diurnal_evening_centre_h": round(float(e_c), 4),
                                "diurnal_evening_amp": round(float(coefficients[2]), 4),
                                "diurnal_evening_sd_h": round(float(e_sd), 4),
                            },
                        )
    if best is None:
        raise ValueError("no non-negative shape parameters fit the target")
    return best[1]


def cooling_temperature_factor(ambient_c: np.ndarray, cfg: dict[str, Any]) -> np.ndarray:
    """f(T) = clip((T - threshold) / (saturation - threshold), 0, 1)."""
    lo = float(value(cfg, "load_model.cooling_t_threshold_c"))
    hi = float(value(cfg, "load_model.cooling_t_saturation_c"))
    return np.clip((ambient_c - lo) / (hi - lo), 0.0, 1.0)


def cooling_usage(minutes: np.ndarray, cfg: dict[str, Any]) -> np.ndarray:
    """Usage factor by time of day: high (sleep cooling), medium (afternoon), low otherwise.

    The three levels are windows on a 24 h grid, then smoothed with a circular Hann kernel of half
    width ``load_model.cooling_usage_smoothing_h``. Without the smoothing the step edges put unphysical
    discontinuities into the aggregate shape at 13:00, 18:00, 21:00 and 02:00; the kernel keeps the
    plateau values and only rounds the edges.
    """
    high = _mask(minutes, *_span(value(cfg, "load_model.cooling_high_window")))
    medium = _mask(minutes, *_span(value(cfg, "load_model.cooling_medium_window")))
    usage = np.full(minutes.shape, float(value(cfg, "load_model.cooling_usage_low")))
    usage[medium] = float(value(cfg, "load_model.cooling_usage_medium"))
    usage[high] = float(value(cfg, "load_model.cooling_usage_high"))
    half = int(round(float(value(cfg, "load_model.cooling_usage_smoothing_h")) * 60.0))
    if half < 1:
        return usage
    grid = np.arange(1440)
    high_grid = _mask(grid, *_span(value(cfg, "load_model.cooling_high_window")))
    medium_grid = _mask(grid, *_span(value(cfg, "load_model.cooling_medium_window")))
    piece = np.full(1440, float(value(cfg, "load_model.cooling_usage_low")))
    piece[medium_grid] = float(value(cfg, "load_model.cooling_usage_medium"))
    piece[high_grid] = float(value(cfg, "load_model.cooling_usage_high"))
    kernel = np.hanning(2 * half + 1)
    kernel /= kernel.sum()
    smooth = np.convolve(np.r_[piece[-half:], piece, piece[:half]], kernel, mode="valid")
    return smooth[np.asarray(minutes, dtype=int) % 1440]


def _reactive(p: np.ndarray, pf: float) -> np.ndarray:
    """q = p tan(acos(pf)): the reactive power that goes with real power p at power factor pf."""
    return p * math.tan(math.acos(pf))


# ---------------------------------------------------------------------------- load classes


@dataclass
class _Column:
    """One load id: its series, metadata and (if controllable) its flex-load description."""

    id: str
    load_class: str
    feeder: str
    phase: str
    tier: str
    control: ControlLevel
    consent: bool
    pf: float
    p: np.ndarray
    q: np.ndarray
    critical_bus: bool = False
    vulnerable: bool = False
    p_max_kw: float | None = None
    flex: FlexLoad | None = None


@dataclass(frozen=True)
class _HouseholdClass:
    stream: str
    load_class: str
    count: int
    base_kw: float
    base_pf: float
    units: int
    unit_kw: float
    cool_pf: float
    opt_in_pct: float
    tier: str
    cooling: str  # "ac" or "cooler": which ownership share applies
    vulnerable: bool = False  # low-income households are the heat-vulnerable group (#97)


def _counts(cfg: dict[str, Any], variant: str) -> dict[str, int]:
    if variant == "DT-REF":
        return {
            "low": int(value(cfg, "neighbourhood.low_income_count")),
            "middle": int(value(cfg, "neighbourhood.middle_income_count")),
            "higher": int(value(cfg, "neighbourhood.higher_use_count")),
            "shops": int(value(cfg, "neighbourhood.shops_count")),
            "pumps": int(value(cfg, "pumps.count")),
            "vehicles": int(value(cfg, "ev_yard.vehicles")),
        }
    yards = int(value(cfg, "neighbourhood.dt_light_yard_count"))
    return {
        "low": int(value(cfg, "neighbourhood.dt_light_low_income_count")),
        "middle": int(value(cfg, "neighbourhood.dt_light_middle_income_count")),
        "higher": int(value(cfg, "neighbourhood.dt_light_higher_use_count")),
        "shops": int(value(cfg, "neighbourhood.dt_light_shops_count")),
        "pumps": int(value(cfg, "neighbourhood.dt_light_pumps_count")),
        "vehicles": yards * int(value(cfg, "ev_yard.vehicles")),
    }


def _household_classes(cfg: dict[str, Any], counts: dict[str, int]) -> list[_HouseholdClass]:
    n = "neighbourhood."
    return [
        _HouseholdClass(
            stream="household_low_income",
            load_class="household_low_income",
            count=counts["low"],
            base_kw=float(value(cfg, n + "low_income_load_kw")),
            base_pf=float(value(cfg, n + "low_income_pf")),
            units=1,
            unit_kw=float(value(cfg, n + "low_income_cooling_kw")),
            cool_pf=float(value(cfg, n + "middle_income_ac_pf")),
            opt_in_pct=float(value(cfg, n + "low_income_opt_in_share_pct")),
            tier=str(value(cfg, n + "low_income_tier")),
            cooling="cooler",
            vulnerable=True,
        ),
        _HouseholdClass(
            stream="household_middle_income",
            load_class="household_middle_income",
            count=counts["middle"],
            base_kw=float(value(cfg, n + "middle_income_base_kw")),
            base_pf=float(value(cfg, n + "middle_income_pf")),
            units=int(value(cfg, n + "middle_income_ac_units")),
            unit_kw=float(value(cfg, n + "middle_income_ac_kw")),
            cool_pf=float(value(cfg, n + "middle_income_ac_pf")),
            opt_in_pct=float(value(cfg, n + "middle_income_opt_in_share_pct")),
            tier=str(value(cfg, n + "middle_income_tier")),
            cooling="ac",
        ),
        _HouseholdClass(
            stream="household_higher_use",
            load_class="household_higher_use",
            count=counts["higher"],
            base_kw=float(value(cfg, n + "higher_use_base_kw")),
            base_pf=float(value(cfg, n + "higher_use_pf")),
            units=int(value(cfg, n + "higher_use_ac_units")),
            unit_kw=float(value(cfg, n + "higher_use_ac_kw")),
            cool_pf=float(value(cfg, n + "higher_use_ac_pf")),
            opt_in_pct=float(value(cfg, n + "higher_use_opt_in_share_pct")),
            tier=str(value(cfg, n + "higher_use_tier")),
            cooling="ac",
        ),
    ]


def _owner_counts(specs: list[_HouseholdClass], cfg: dict[str, Any]) -> dict[str, int]:
    """Return how many households in each class own the cooling appliance.

    ``neighbourhood.ac_ownership_pct`` is the share of ALL households that own at least one
    air-conditioner (BEE/CLASP 2024, Composite climate zone). It is allocated across the
    AC-eligible classes in proportion to their household counts, with the household count as a cap,
    by largest remainder so the total is exact and does not depend on a random draw. Coolers use
    ``neighbourhood.cooler_ownership_pct`` of the cooler class only.
    """
    total_households = sum(spec.count for spec in specs)
    ac_specs = [spec for spec in specs if spec.units > 0 and spec.unit_kw > 0 and spec.cooling == "ac"]
    eligible = sum(spec.count for spec in ac_specs)
    ac_total = min(
        int(round(float(value(cfg, "neighbourhood.ac_ownership_pct")) / 100.0 * total_households)), eligible
    )
    if ac_total < 0:
        raise ValueError("neighbourhood.ac_ownership_pct must be non-negative")
    shares = [ac_total * spec.count / eligible for spec in ac_specs] if eligible else []
    counts = {spec.stream: 0 for spec in specs}
    if ac_specs:
        allocated = [
            min(int(math.floor(share)), spec.count) for share, spec in zip(shares, ac_specs, strict=True)
        ]
        remainder = ac_total - sum(allocated)
        order = sorted(
            range(len(ac_specs)),
            key=lambda i: (-(shares[i] - math.floor(shares[i])), i),
        )
        for i in order:
            if remainder == 0:
                break
            if allocated[i] < ac_specs[i].count:
                allocated[i] += 1
                remainder -= 1
        for spec, count in zip(ac_specs, allocated, strict=True):
            counts[spec.stream] = count
    cooler_pct = float(value(cfg, "neighbourhood.cooler_ownership_pct"))
    for spec in specs:
        if spec.units > 0 and spec.unit_kw > 0 and spec.cooling == "cooler":
            counts[spec.stream] = min(int(round(cooler_pct / 100.0 * spec.count)), spec.count)
    return counts


def appliance_owner_counts(cfg: dict[str, Any], variant: str = "DT-REF") -> dict[str, int]:
    """Return the number of households in each class that own their cooling appliance.

    The counts follow ``neighbourhood.ac_ownership_pct`` and ``neighbourhood.cooler_ownership_pct``
    (measured BEE/CLASP shares, #94), allocated deterministically. The rest of each class carries the
    base load only.
    """
    specs = _household_classes(cfg, _counts(cfg, variant))
    return _owner_counts(specs, cfg)


def _household_block(
    spec: _HouseholdClass,
    first_k: int,
    first_number: int,
    n_owners: int,
    shape: np.ndarray,
    f_t: np.ndarray,
    usage: np.ndarray,
    day_codes: np.ndarray,
    n_days: int,
    scale_mult: float,
    scale_sd: float,
    cfg: dict[str, Any],
    seed: int,
    *,
    real_base: bool = False,
) -> list[_Column]:
    """Columns for one household class. ``first_k`` is the global household index of its first member.

    ``n_owners`` households in the class own the cooling appliance (air-conditioner or cooler, per
    ``spec.cooling``); the others carry no cooling load from it. Opt-in circuits are drawn only among
    owners, so a circuit never controls an appliance the household does not have.
    """
    n = spec.count
    if n == 0:
        return []
    if not 0 <= n_owners <= n:
        raise ValueError(f"{spec.stream}: {n_owners} appliance owners outside 0..{n}")
    gen = rng(seed, "loads", spec.stream)
    scale = scale_mult * np.exp(scale_sd * gen.standard_normal(n) - 0.5 * scale_sd * scale_sd)
    base = shape[:, None] * (spec.base_kw * scale)[None, :]
    if real_base:
        base = np.zeros_like(base)  # measured fleet replaces base; synthetic cooling stays an overlay
    owned = np.zeros(n, dtype=bool)
    owned[gen.permutation(n)[:n_owners]] = True
    if spec.units > 0 and spec.unit_kw > 0:
        p_on = float(value(cfg, "load_model.cooling_unit_on_probability"))
        on = gen.random((n_days, n, spec.units)) < p_on
        cool = (spec.unit_kw * (f_t * usage)[:, None, None] * on[day_codes] * owned[None, :, None]).sum(
            axis=2
        ) * scale[None, :]
    else:
        cool = np.zeros_like(base)
    n_opt = min(int(math.floor(spec.opt_in_pct / 100.0 * n + 0.5)), int(owned.sum()))
    opt = np.zeros(n, dtype=bool)
    if n_opt:
        opt[gen.permutation(np.flatnonzero(owned))[:n_opt]] = True

    t2_cont = float(value(cfg, "curtailment_limits.t2_opt_in_max_continuous_min"))
    t2_daily = float(value(cfg, "curtailment_limits.t2_opt_in_max_daily_min"))
    columns: list[_Column] = []
    for j in range(n):
        k = first_k + j
        feeder = FEEDERS[(k // 3) % 3]
        phase = PHASES[k % 3]
        hh_id = f"HH-{first_number + j:03d}"
        if opt[j]:
            columns.append(
                _Column(
                    id=hh_id,
                    load_class=spec.load_class,
                    feeder=feeder,
                    phase=phase,
                    tier=spec.tier,
                    control=ControlLevel.BEHAVIOURAL,
                    consent=False,
                    pf=spec.base_pf,
                    p=base[:, j],
                    q=_reactive(base[:, j], spec.base_pf),
                )
            )
            ac_kw = spec.units * spec.unit_kw
            flex = FlexLoad(
                id=f"{hh_id}-AC",
                load_class="household_ac_opt_in",
                feeder=feeder,
                phase=phase,
                tier=Tier[spec.tier],
                control=ControlLevel.OPT_IN,
                consent=True,
                p_max_kw=ac_kw,
                pf=spec.cool_pf,
                max_curtail_continuous_min=t2_cont,
                max_curtail_daily_min=t2_daily,
                vulnerable=spec.vulnerable,
            )
            columns.append(
                _Column(
                    id=f"{hh_id}-AC",
                    load_class="household_ac_opt_in",
                    feeder=feeder,
                    phase=phase,
                    tier=spec.tier,
                    control=ControlLevel.OPT_IN,
                    consent=True,
                    pf=spec.cool_pf,
                    p=cool[:, j],
                    q=_reactive(cool[:, j], spec.cool_pf),
                    p_max_kw=ac_kw,
                    flex=flex,
                    vulnerable=spec.vulnerable,
                )
            )
        else:
            columns.append(
                _Column(
                    id=hh_id,
                    load_class=spec.load_class,
                    feeder=feeder,
                    phase=phase,
                    tier=spec.tier,
                    control=ControlLevel.BEHAVIOURAL,
                    consent=False,
                    pf=spec.base_pf,
                    p=base[:, j] + cool[:, j],
                    q=_reactive(base[:, j], spec.base_pf) + _reactive(cool[:, j], spec.cool_pf),
                )
            )
    return columns


def _shop_block(
    cfg: dict[str, Any],
    n: int,
    first_phase: int,
    shape: np.ndarray,
    minutes: np.ndarray,
    scale_sd: float,
    seed: int,
) -> list[_Column]:
    if n == 0:
        return []
    gen = rng(seed, "loads", "shop")
    scale = np.exp(scale_sd * gen.standard_normal(n) - 0.5 * scale_sd * scale_sd)
    open_mask = _mask(
        minutes,
        _minutes_of(value(cfg, "neighbourhood.shops_open_time")),
        _minutes_of(value(cfg, "neighbourhood.shops_close_time")),
    )
    n_fridge = int(
        math.floor(float(value(cfg, "neighbourhood.shops_refrigeration_share_pct")) / 100.0 * n + 0.5)
    )
    fridge = np.zeros(n, dtype=bool)
    fridge[gen.permutation(n)[:n_fridge]] = True
    load_kw = float(value(cfg, "neighbourhood.shops_load_kw"))
    fridge_kw = float(value(cfg, "neighbourhood.shops_refrigeration_kw"))
    pf = float(value(cfg, "neighbourhood.shops_pf"))
    p_all = (shape * open_mask)[:, None] * (load_kw * scale)[None, :] + fridge_kw * fridge[None, :]
    tier = str(value(cfg, "neighbourhood.shops_tier"))
    return [
        _Column(
            id=f"SHOP-{i + 1:02d}",
            load_class="shop",
            feeder="F2",
            phase=PHASES[(first_phase + i) % 3],
            tier=tier,
            control=ControlLevel.BEHAVIOURAL,
            consent=False,
            pf=pf,
            p=p_all[:, i],
            q=_reactive(p_all[:, i], pf),
        )
        for i in range(n)
    ]


def _ev_block(
    cfg: dict[str, Any],
    index: pd.DatetimeIndex,
    days: pd.DatetimeIndex,
    n_vehicles: int,
    seed: int,
) -> tuple[list[_Column], pd.DataFrame, list[FlexLoad]]:
    """E-rickshaw yard, uncontrolled: one session per vehicle per day, charging from arrival.

    Arrival is drawn on the 15-minute grid in 19:00-22:30 and departure on the grid in 06:00-08:00
    the next morning. Energy need and charger power are uniform between their config bounds
    (``ev_yard.daily_need_kwh_lo``/``_hi`` and ``ev_yard.charger_kw_lo``/``_hi``, read by
    value only). Charging
    runs at full power from arrival until the need is met or the vehicle departs. Power is averaged
    over each 15-minute step, so the delivered energy is exact.
    """
    if n_vehicles == 0:
        return [], pd.DataFrame(columns=list(EV_COLUMNS)), []
    gen = rng(seed, "loads", "ev_yard")
    n_days = len(days)
    arrival_slot = gen.integers(0, 15, size=(n_days, n_vehicles))
    departure_slot = gen.integers(0, 9, size=(n_days, n_vehicles))
    need_lo, need_hi = (
        float(value(cfg, "ev_yard.daily_need_kwh_lo")),
        float(value(cfg, "ev_yard.daily_need_kwh_hi")),
    )
    ch_lo, ch_hi = (float(value(cfg, "ev_yard.charger_kw_lo")), float(value(cfg, "ev_yard.charger_kw_hi")))
    need = gen.uniform(need_lo, need_hi, size=(n_days, n_vehicles))
    charger = gen.uniform(ch_lo, ch_hi, size=(n_days, n_vehicles))

    day_ns = days.as_unit("ns").asi8
    arr_ns = day_ns[:, None] + (19 * 60 + 15 * arrival_slot) * _MIN_NS
    dep_ns = day_ns[:, None] + _DAY_NS + (6 * 60 + 15 * departure_slot) * _MIN_NS
    capacity = float(value(cfg, "ev_yard.battery_usable_kwh"))
    charge_ns = np.round(np.minimum(need, capacity) / charger * _HOUR_NS).astype(np.int64)
    end_ns = np.minimum(arr_ns + charge_ns, dep_ns)

    arr_f = arr_ns.reshape(-1)
    end_f = end_ns.reshape(-1)
    dep_f = dep_ns.reshape(-1)
    ch_f = charger.reshape(-1)
    veh = np.tile(np.arange(n_vehicles), n_days)
    width = int(np.ceil((dep_f - arr_f).max() / _STEP_NS))
    steps = arr_f[:, None] + _STEP_NS * np.arange(width)[None, :]
    overlap = np.clip(np.minimum(steps + _STEP_NS, end_f[:, None]) - steps, 0, _STEP_NS) / _STEP_NS

    index_ns = index.as_unit("ns").asi8
    pos = np.searchsorted(index_ns, steps)
    pos_c = np.minimum(pos, len(index_ns) - 1)
    hit = (pos < len(index_ns)) & (index_ns[pos_c] == steps) & (overlap > 0)
    power = ch_f[:, None] * overlap
    cells = pos_c[hit] * n_vehicles + np.broadcast_to(veh[:, None], steps.shape)[hit]
    p_ev = np.bincount(cells, weights=power[hit], minlength=len(index) * n_vehicles)
    p_ev = p_ev.reshape(len(index), n_vehicles)

    pf = float(value(cfg, "ev_yard.pf"))
    tier = str(value(cfg, "ev_yard.tier"))
    max_charger = charger.max(axis=0)
    columns = [
        _Column(
            id=f"EV-{v + 1:02d}",
            load_class="ev_charger",
            feeder="F2",
            phase="ABC",
            tier=tier,
            control=ControlLevel.DIRECT,
            consent=True,
            pf=pf,
            p=p_ev[:, v],
            q=_reactive(p_ev[:, v], pf),
            p_max_kw=float(max_charger[v]),
        )
        for v in range(n_vehicles)
    ]

    sessions_veh = np.array([f"EV-{v + 1:02d}" for v in veh])
    arrival = pd.DatetimeIndex(pd.to_datetime(arr_f, unit="ns", utc=True)).tz_convert(TZ)
    departure = pd.DatetimeIndex(pd.to_datetime(dep_f, unit="ns", utc=True)).tz_convert(TZ)
    ev_requests = pd.DataFrame(
        {
            "vehicle_id": sessions_veh,
            "arrival": arrival,
            "departure": departure,
            "energy_kwh": need.reshape(-1),
            "charger_kw": ch_f,
        }
    )

    flex: list[FlexLoad] = []
    day_labels = [f"{d:%Y-%m-%d}" for d in days]
    dwell = rng(seed, "loads", "midday_dwell").random(n_vehicles) < float(
        value(cfg, "ev_yard.midday_dwell_share")
    )
    dwell_start, dwell_end = _span(value(cfg, "ev_yard.midday_dwell_window"))
    for s in range(len(arr_f)):
        day_label = day_labels[s // n_vehicles]
        flex.append(
            FlexLoad(
                id=f"{sessions_veh[s]}/{day_label}",
                load_class="ev_charger",
                feeder="F2",
                phase="ABC",
                tier=Tier.T3,
                control=ControlLevel.DIRECT,
                consent=True,
                p_max_kw=float(ch_f[s]),
                pf=pf,
                energy_need_kwh=float(need.reshape(-1)[s]),
                energy_capacity_kwh=capacity,
                presence_windows=(
                    (
                        arrival[s].normalize() + pd.Timedelta(minutes=dwell_start),
                        arrival[s].normalize() + pd.Timedelta(minutes=dwell_end),
                    ),
                )
                if dwell[veh[s]]
                else (),
                earliest=arrival[s],
                deadline=departure[s],
            )
        )
    return columns, ev_requests, flex


def _pump_block(
    cfg: dict[str, Any], n_pumps: int, minutes: np.ndarray
) -> tuple[list[_Column], list[FlexLoad]]:
    if n_pumps == 0:
        return [], []
    windows = [_span(text) for text in str(value(cfg, "pumps.bau_windows")).split(",")]
    allowed_start, allowed_end = _span(value(cfg, "pumps.window"))
    run_min = int(round(float(value(cfg, "pumps.daily_run_h")) * 60))
    rating = float(value(cfg, "pumps.rating_kw"))
    pf = float(value(cfg, "pumps.pf"))
    tier = str(value(cfg, "pumps.tier"))
    columns: list[_Column] = []
    flex: list[FlexLoad] = []
    for k in range(n_pumps):
        start, end = windows[k * len(windows) // n_pumps]
        if end - start < run_min:
            raise ValueError(f"pump window {start}-{end} min is shorter than the daily run of {run_min} min")
        if start < allowed_start or end > allowed_end:
            raise ValueError("pumps.bau_windows must lie inside pumps.window")
        p = rating * ((minutes >= start) & (minutes < start + run_min)).astype(float)
        pump_id = f"PUMP-{k + 1}"
        columns.append(
            _Column(
                id=pump_id,
                load_class="pump",
                feeder="F3",
                phase="ABC",
                tier=tier,
                control=ControlLevel.DIRECT,
                consent=True,
                pf=pf,
                p=p,
                q=_reactive(p, pf),
                p_max_kw=rating,
            )
        )
        flex.append(
            FlexLoad(
                id=pump_id,
                load_class="pump",
                feeder="F3",
                phase="ABC",
                tier=Tier.T3,
                control=ControlLevel.DIRECT,
                consent=True,
                p_max_kw=rating,
                pf=pf,
                daily_run_h=float(value(cfg, "pumps.daily_run_h")),
                window=(
                    time(allowed_start // 60, allowed_start % 60),
                    time(allowed_end // 60, allowed_end % 60),
                ),
            )
        )
    return columns, flex


def _check_index(index: pd.DatetimeIndex) -> None:
    if not isinstance(index, pd.DatetimeIndex) or index.tz is None or str(index.tz) != TZ:
        raise ValueError(f"index must be a tz-aware DatetimeIndex in {TZ}")
    if len(index) == 0:
        raise ValueError("index is empty")
    if not index.is_monotonic_increasing or index.has_duplicates:
        raise ValueError("index must be sorted and unique")
    if (index.as_unit("ns").asi8 % _STEP_NS).any():
        raise ValueError(f"index must lie on the {STEP} grid")


# ---------------------------------------------------------------------------- public generator


def generate_loads(
    index: pd.DatetimeIndex,
    ambient_c: pd.Series,
    cfg: dict[str, Any],
    seed: int,
    variant: str = "DT-REF",
    *,
    heat_alert: HeatAlert | None = None,
) -> LoadSet:
    """Generate uncontrolled synthetic loads for ``index`` (15-minute, Asia/Kolkata).

    ``ambient_c`` is the ambient temperature in degC on the same index. ``variant`` is ``"DT-REF"``
    (reference neighbourhood, with the e-rickshaw yard and four pumps) or ``"DT-LIGHT"`` (200
    customers, no yard, two pumps; household load also multiplied by ``neighbourhood.dt_light_scale``;
    every household load is multiplied by ``loads.mc_load_multiplier``, 1.0 unless the Monte Carlo
    draws it). All numbers come from ``cfg`` (see ``config/assumptions.yaml``). SYNTHETIC: not field data.

    ``heat_alert`` (#97) adds a cooling centre when ``heat_resilience.cooling_centre_kw`` is positive:
    a T0 critical-bus load that exists only on alert days. It also marks low-income opt-in cooling
    circuits as vulnerable. With no alert (the default) the load set is exactly the pre-#97 one.
    """
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant {variant!r}; expected one of {VARIANTS}")
    _check_index(index)
    ambient = ambient_c.reindex(index)
    if ambient.isna().any():
        raise ValueError("ambient_c must cover every timestamp in index")

    minutes = index.hour.to_numpy() * 60 + index.minute.to_numpy()
    day_codes, days = pd.factorize(index.normalize())
    n_days = len(days)
    shape = diurnal_shape(minutes, cfg)
    f_t = cooling_temperature_factor(ambient.to_numpy(dtype=float), cfg)
    usage = cooling_usage(minutes, cfg)
    scale_sd = float(value(cfg, "neighbourhood.per_customer_scale_sd"))
    scale_mult = float(value(cfg, "neighbourhood.household_scale"))
    if variant == "DT-LIGHT":
        scale_mult *= float(value(cfg, "neighbourhood.dt_light_scale"))
    # Joint load-level multiplier (#115): 1.0 in nominal runs; the Monte Carlo draws it instead of the
    # calibrated scales, which are tuned to the calibration target and must not be sampled alone.
    scale_mult *= float(value(cfg, "loads.mc_load_multiplier"))
    base_source = str(value(cfg, "loads.base_source"))
    if base_source not in ("synthetic", "real_fleet"):
        raise ValueError(f"unknown loads.base_source {base_source!r}")
    real_base = base_source == "real_fleet"
    provenance = {}
    counts = _counts(cfg, variant)
    specs = _household_classes(cfg, counts)
    owners = _owner_counts(specs, cfg)

    columns: list[_Column] = []
    household_k = 0
    for spec in specs:
        columns.extend(
            _household_block(
                spec,
                first_k=household_k,
                first_number=household_k + 1,
                n_owners=owners[spec.stream],
                shape=shape,
                f_t=f_t,
                usage=usage,
                day_codes=day_codes,
                n_days=n_days,
                scale_mult=scale_mult,
                scale_sd=scale_sd,
                cfg=cfg,
                seed=seed,
                real_base=real_base,
            )
        )
        household_k += spec.count

    single_phase = household_k
    if not real_base:
        columns.extend(_shop_block(cfg, counts["shops"], single_phase, shape, minutes, scale_sd, seed))
    else:
        from dtg.simulator.real_fleet import load_profile

        measured, provenance = load_profile(index, cfg)
        pf = float(value(cfg, "neighbourhood.low_income_pf"))
        for feeder in FEEDERS:
            power = measured[feeder].to_numpy(dtype=float)
            columns.append(
                _Column(
                    id=f"REAL-FLEET-{feeder}",
                    load_class="real_fleet_base",
                    feeder=feeder,
                    phase="ABC",
                    tier=str(value(cfg, "neighbourhood.low_income_tier")),
                    control=ControlLevel.BEHAVIOURAL,
                    consent=False,
                    pf=pf,
                    p=power,
                    q=_reactive(power, pf),
                )
            )
    single_phase += counts["shops"]

    ev_columns, ev_requests, ev_flex = _ev_block(cfg, index, days, counts["vehicles"], seed)
    columns.extend(ev_columns)

    pump_columns, pump_flex = _pump_block(cfg, counts["pumps"], minutes)
    columns.extend(pump_columns)

    clinic_gen = rng(seed, "loads", "clinic")
    clinic_kw = float(value(cfg, "critical.clinic_load_kw"))
    clinic_sd = float(value(cfg, "critical.clinic_noise_sd_kw"))
    clinic_pf = float(value(cfg, "critical.clinic_pf"))
    clinic_p = np.clip(clinic_kw + clinic_sd * clinic_gen.standard_normal(len(index)), 0.0, None)
    telecom_pf = float(value(cfg, "critical.telecom_pf"))
    telecom_p = np.full(len(index), float(value(cfg, "critical.telecom_load_kw")))
    critical_tier = str(value(cfg, "critical.clinic_tier"))
    for cid, p, pf, rated in (
        ("CLINIC", clinic_p, clinic_pf, clinic_kw),
        ("TELECOM", telecom_p, telecom_pf, float(value(cfg, "critical.telecom_load_kw"))),
    ):
        columns.append(
            _Column(
                id=cid,
                load_class="critical",
                feeder="F3",
                phase=PHASES[single_phase % 3],
                tier=critical_tier,
                control=ControlLevel.BEHAVIOURAL,
                consent=False,
                pf=pf,
                p=p,
                q=_reactive(p, pf),
                critical_bus=True,
                p_max_kw=rated,
            )
        )
        single_phase += 1

    centre_kw = float(value(cfg, "heat_resilience.cooling_centre_kw"))
    if centre_kw > 0:
        if heat_alert is None:
            raise ValueError(
                "heat_resilience.cooling_centre_kw > 0 requires a heat_alert input; the cooling "
                "centre is a heat-alert-day load"
            )
        centre_pf = float(value(cfg, "heat_resilience.cooling_centre_pf"))
        centre_p = centre_kw * heat_alert.mask(index).astype(float)
        columns.append(
            _Column(
                id="COOLING-CENTRE",
                load_class="cooling_centre",
                feeder="F3",
                phase=PHASES[single_phase % 3],
                tier=critical_tier,
                control=ControlLevel.BEHAVIOURAL,
                consent=False,
                pf=centre_pf,
                p=centre_p,
                q=_reactive(centre_p, centre_pf),
                critical_bus=True,
                p_max_kw=centre_kw,
            )
        )
        single_phase += 1

    light_kw = float(value(cfg, "neighbourhood.lighting_load_kw"))
    light_pf = float(value(cfg, "neighbourhood.lighting_pf"))
    light_on = _minutes_of(value(cfg, "neighbourhood.lighting_on_time"))
    light_off = _minutes_of(value(cfg, "neighbourhood.lighting_off_time"))
    light_p = light_kw * _mask(minutes, light_on, light_off).astype(float)
    columns.append(
        _Column(
            id="LIGHTING",
            load_class="street_lighting",
            feeder=str(value(cfg, "neighbourhood.lighting_feeder")),
            phase="ABC",
            tier=str(value(cfg, "neighbourhood.lighting_tier")),
            control=ControlLevel.BEHAVIOURAL,
            consent=False,
            pf=light_pf,
            p=light_p,
            q=_reactive(light_p, light_pf),
            p_max_kw=light_kw,
        )
    )

    for column in columns:
        if column.p_max_kw is None:
            column.p_max_kw = float(column.p.max())
    flex = [c.flex for c in columns if c.flex is not None] + ev_flex + pump_flex

    ids = [c.id for c in columns]
    p_kw = pd.DataFrame(np.column_stack([c.p for c in columns]), index=index, columns=ids)
    q_kvar = pd.DataFrame(np.column_stack([c.q for c in columns]), index=index, columns=ids)
    meta = pd.DataFrame(
        [
            {
                "id": c.id,
                "load_class": c.load_class,
                "feeder": c.feeder,
                "phase": c.phase,
                "tier": c.tier,
                "control": c.control.value,
                "consent": c.consent,
                "p_max_kw": float(c.p_max_kw),
                "pf": c.pf,
                "critical_bus": c.critical_bus,
                "vulnerable": c.vulnerable,
            }
            for c in columns
        ],
        columns=list(META_COLUMNS),
    )
    return LoadSet(
        p_kw=p_kw,
        q_kvar=q_kvar,
        meta=meta,
        ev_requests=ev_requests,
        flex_loads=flex,
        provenance=provenance,
    )
