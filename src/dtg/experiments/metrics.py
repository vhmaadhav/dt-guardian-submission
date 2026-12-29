"""Metrics from a finished run: transformer, reliability, grid, customer, fairness, forecast and commercial.

Every value is computed from the run's own outputs, either from an in-memory :class:`RunResult` or from an
output directory (``timeseries.csv``, ``events.jsonl``, ``manifest.json``, ``summary.json`` and the per-load
tables). :data:`METRICS` is the single source of truth for keys, units and definitions; ``docs/metrics.md``
is generated from it (``make metrics-docs``) and a test fails when it is stale.

Conventions (see ``docs/metrics.md`` for each key):

* A 15-minute step is 0.25 h and 15 min. Energy is power x 0.25 h.
* ``dt_p_kw`` and ``dt_kva`` are net of PV, as written by the runner. ``pv_kw`` is zero during an outage.
* A metric whose inputs are absent from a run (or undefined for it, for example no opt-in circuits) is NaN,
  and the matching ``*_reason`` key says why. It is never reported as zero.
* The EV block comes from :func:`dtg.simulator.session_metrics.ev_summary`, which the runner stores in the
  summary. The eligibility rules are therefore defined in one place.
* The thermal criterion is always the normal one (``thermal_criterion.normal_*``), whatever mode the run used.
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from dtg.config import value
from dtg.dispatch import fairness
from dtg.schema import STEP, TZ
from dtg.simulator.events import ACTION, read_jsonl
from dtg.simulator.import_limit import energy_flows
from dtg.simulator.renewable import renewable_window, tod_price
from dtg.simulator.run import LOAD_TABLES, RunResult
from dtg.thermal.model import ThermalCriterion

STEP_H = float(STEP / pd.Timedelta(hours=1))
STEP_MIN = float(STEP / pd.Timedelta(minutes=1))
NAN = float("nan")
EPS = 1e-9
NOMINAL_COVERAGE_PCT = 80.0  # the forecast band is p10 to p90
TOP_BAU_SHARE = 0.10  # verified flexibility: the highest 10 % of supplied BAU-load steps
CUSTOMER_CLASSES = ("household_low_income", "household_middle_income", "household_higher_use", "shop")
TIMESERIES_EXTRAS = ("bau_p_kw", "ev_kw", "flex_kw")  # written by the runner beside the schema columns
NETWORK_COLUMNS = ("v_proxy_max_pu", "v_proxy_min_pu", "reverse_flow_kw", "binding_constraint")
BINDING_LABELS = ("thermal", "ageing", "reverse_flow", "voltage_high", "voltage_low", "none")


@dataclass(frozen=True)
class Metric:
    family: str
    unit: str
    definition: str
    source: str


FAMILIES = {
    "transformer": "Transformer safety",
    "reliability": "Reliability (primary: essential unserved energy and customer-minutes)",
    "grid": "Grid",
    "network": "Network (LV feeder proxy, reverse flow, binding constraint)",
    "customer": "Customer",
    "fairness": "Fairness (opt-in circuits)",
    "forecast": "Forecast",
    "commercial": "Commercial",
    "reason": "Reasons for NaN values",
}

_TS = "timeseries"
_CRIT = "config: thermal_criterion.normal_*"

METRICS: dict[str, Metric] = {
    # ---- transformer safety
    "max_hot_spot_c": Metric(
        "transformer", "°C", "Largest hot-spot temperature over the run.", f"{_TS}: hot_spot_c"
    ),
    "max_top_oil_c": Metric(
        "transformer", "°C", "Largest top-oil temperature over the run.", f"{_TS}: top_oil_c"
    ),
    "loss_of_life_h": Metric(
        "transformer",
        "h",
        "Cumulative loss of life at the end of the run (hours at 98 °C equivalent, carried across thermal "
        "blocks).",
        f"{_TS}: loss_of_life_h (maximum, which is the last value)",
    ),
    "mean_relative_ageing_pu": Metric(
        "transformer",
        "pu",
        "Mean relative ageing rate V over all steps (1.0 at 98 °C hot-spot).",
        f"{_TS}: rel_ageing",
    ),
    "ageing_cost_inr": Metric(
        "transformer",
        "INR",
        "Economic ageing cost of the run: replacement cost divided by design life, times loss of life (the "
        "same formula as dispatch.optimizer.economic_step_cost_inr).",
        "config: dispatch.ageing.dt_replacement_cost_inr, dispatch.ageing.design_life_h; loss_of_life_h",
    ),
    "minutes_over_normal_criterion_min": Metric(
        "transformer",
        "min",
        "Minutes in which any normal limit is exceeded: hot-spot above 120 °C, top-oil above 105 °C or "
        "dt_kva_pu above 1.5.",
        f"{_TS}: hot_spot_c, top_oil_c, dt_kva_pu; {_CRIT}",
    ),
    "minutes_over_hot_spot_min": Metric(
        "transformer",
        "min",
        "Minutes with hot-spot above the normal limit (120 °C).",
        f"{_TS}: hot_spot_c; {_CRIT}",
    ),
    "minutes_over_top_oil_min": Metric(
        "transformer",
        "min",
        "Minutes with top-oil above the normal limit (105 °C).",
        f"{_TS}: top_oil_c; {_CRIT}",
    ),
    "minutes_over_current_min": Metric(
        "transformer",
        "min",
        "Minutes with dt_kva_pu above the normal current limit (1.5 pu).",
        f"{_TS}: dt_kva_pu; {_CRIT}",
    ),
    "insufficient_flex_events_n": Metric(
        "transformer",
        "count",
        "Number of ESCALATION events with code INSUFFICIENT_FLEX (one per step in which realised kVA "
        "exceeds the applied headroom, or a planner escalation).",
        "events.jsonl: ESCALATION",
    ),
    # ---- reliability
    "essential_eens_kwh": Metric(
        "reliability",
        "kWh",
        "Essential energy not supplied: T0 critical-bus demand that is unserved, integrated over the run.",
        f"{_TS}: critical_unserved_kw",
    ),
    "essential_customer_min_lost": Metric(
        "reliability",
        "customer-min",
        "T0 connections times the minutes in which their demand is unserved. A connection counts as "
        "interrupted in a step when any of its critical demand is unserved.",
        f"{_TS}: critical_unserved_kw; loads_meta: critical_bus (T0 connections)",
    ),
    "essential_connections_n": Metric(
        "reliability",
        "count",
        "Number of T0 connections on the critical bus (clinic, telecom in the reference DT).",
        "loads_meta: critical_bus",
    ),
    "critical_bus_availability_pct": Metric(
        "reliability",
        "%",
        "Share of critical-bus demand served over the run: served / (served + unserved).",
        f"{_TS}: critical_served_kw, critical_unserved_kw",
    ),
    "total_unserved_kwh": Metric(
        "reliability",
        "kWh",
        "All demand not served over the run (main bus and critical bus), integrated.",
        f"{_TS}: unserved_kw",
    ),
    "outage_min": Metric(
        "reliability",
        "min",
        "Minutes with upstream supply unavailable.",
        f"{_TS}: supply_available",
    ),
    "customer_connections_n": Metric(
        "reliability",
        "count",
        "Main-bus customer connections: households and shops (pumps, the e-rickshaw yard and street "
        "lighting are not counted).",
        "loads_meta: load_class",
    ),
    "customer_min_lost_all": Metric(
        "reliability",
        "customer-min",
        "Customer-minutes lost on the main bus: outage minutes times main-bus customer connections.",
        f"{_TS}: supply_available; loads_meta: load_class",
    ),
    # ---- grid
    "peak_kva": Metric("grid", "kVA", "Largest DT apparent power (net of PV).", f"{_TS}: dt_kva"),
    "peak_pu": Metric("grid", "pu", "Largest DT apparent power per unit of rating.", f"{_TS}: dt_kva_pu"),
    "losses_kwh": Metric(
        "grid",
        "kWh",
        "DT copper (load) loss over the run: P_LL,rated x sum of K^2 x 0.25 h, with K = dt_kva_pu "
        "(IEC 60076-7 per-unit loading). The no-load loss is excluded: it is the same for every controller. "
        "Synthetic-load estimate; LV feeder line losses are not included (deferred to OpenDSS). NaN when the "
        "active thermal profile has no p_ll_rated_w.",
        f"{_TS}: dt_kva_pu; config: thermal_profiles.<active profile>.p_ll_rated_w",
    ),
    "peak_import_kw": Metric(
        "grid", "kW", "Largest net real-power import from the DT (net of PV).", f"{_TS}: dt_p_kw"
    ),
    "hours_above_1pu_h": Metric(
        "grid", "h", "Hours in which DT apparent power exceeds 1.0 pu.", f"{_TS}: dt_kva_pu"
    ),
    "load_shifted_kwh": Metric(
        "grid",
        "kWh",
        "Energy moved by SHIFT actions: sum of |consumption - BAU| over the run.",
        f"{_TS}: shifted_kw",
    ),
    "flex_kwh_solar_window_kwh": Metric(
        "grid",
        "kWh",
        "Energy consumed by controlled loads (EV sessions, pumps and opt-in circuits) between 09:00 and "
        "16:00.",
        f"{_TS}: flex_kw in renewable_window; config: tariff.solar_window_start/end",
    ),
    "pv_self_consumption_kwh": Metric(
        "grid",
        "kWh",
        "PV energy used on site: PV output minus the reverse flow (PV exported when net import is negative).",
        f"{_TS}: pv_kw, dt_p_kw",
    ),
    "renewable_aligned_kwh": Metric(
        "grid",
        "kWh",
        "Renewable-aligned energy: flexible kWh in the solar window plus PV self-consumption over the run.",
        "flex_kwh_solar_window_kwh + pv_self_consumption_kwh",
    ),
    "tod_energy_cost_inr": Metric(
        "grid",
        "INR",
        "Time-of-day energy cost, grid and EV categories. Per step: EV kW at the EV price; the rest of net "
        "import (floored at zero) at the grid ToD price. Proxy, not a bill.",
        f"{_TS}: dt_p_kw, ev_kw, tod_price_inr_kwh; tod_price(category=grid, ev)",
    ),
    "reverse_flow_h": Metric(
        "grid", "h", "Hours with net real power below zero (PV export from the DT).", f"{_TS}: dt_p_kw"
    ),
    "min_net_kw": Metric(
        "grid", "kW", "Smallest net real power (most negative reverse flow).", f"{_TS}: dt_p_kw"
    ),
    # ---- network (#96). Feeder voltages are a proxy (dtg.simulator.network), not a power-flow solution.
    "reverse_flow_hours": Metric(
        "network",
        "h",
        "Hours with reverse flow: net export from the DT (reverse_flow_kw > 0). Same as reverse_flow_h, "
        "kept under the reverse-flow name used by the PV scenarios.",
        f"{_TS}: reverse_flow_kw",
    ),
    "max_reverse_flow_kw": Metric(
        "network",
        "kW",
        "Largest net export from the DT (magnitude of the reverse flow).",
        f"{_TS}: reverse_flow_kw",
    ),
    "voltage_violation_minutes": Metric(
        "network",
        "min",
        "Minutes in which the worst feeder voltage proxy is above network.voltage.v_max_pu or below "
        "network.voltage.v_min_pu.",
        f"{_TS}: v_proxy_max_pu, v_proxy_min_pu; config: network.voltage.v_max_pu, v_min_pu",
    ),
    "pv_curtailed_kwh": Metric(
        "network",
        "kWh",
        "PV energy curtailed. Always 0 in v1: PV curtailment is not a control lever, and no run writes a "
        "curtailment column.",
        "by construction (no PV curtailment action in v1)",
    ),
    **{
        f"binding_constraint_share_{label}": Metric(
            "network",
            "fraction",
            f"Fraction of steps in which '{label}' is the binding constraint (smallest slack below "
            "dispatch.binding_tolerance). Steps are counted over the whole run; outage steps are 'none'.",
            f"{_TS}: binding_constraint; config: dispatch.binding_tolerance",
        )
        for label in BINDING_LABELS
    },
    # ---- customer
    "curtailed_kwh": Metric(
        "customer", "kWh", "Energy reduced below BAU by CURTAIL actions, integrated.", f"{_TS}: curtailed_kw"
    ),
    "max_consecutive_interruption_min": Metric(
        "customer",
        "min",
        "Longest continuous curtailment of any opt-in circuit (plant counter, carried across the run).",
        "curtailment_by_load: max_continuous_min",
    ),
    "ev_completion_pct": Metric(
        "customer",
        "%",
        "Share of eligible EV sessions (observed arrival to departure, not truncated) that received their "
        "full energy requirement.",
        "summary.json: ev_completion_pct (session_metrics.ev_summary)",
    ),
    "ev_eligible_sessions_n": Metric(
        "customer",
        "count",
        "Eligible EV sessions in the completion denominator.",
        "summary.json: ev_eligible_sessions",
    ),
    "ev_unmet_kwh": Metric(
        "customer",
        "kWh",
        "EV energy requirement not delivered by eligible sessions: requested minus delivered.",
        "summary.json: ev_requested_kwh, ev_delivered_kwh",
    ),
    "pump_shortfall_h": Metric(
        "customer",
        "h",
        "Pump run-hours missing against the daily target, summed over pump-days (days with a target).",
        "pump_run_by_day: run_h, target_run_h",
    ),
    # ---- fairness
    "fairness_spread_min": Metric(
        "fairness",
        "min",
        "Largest minus smallest total curtailment minutes across opt-in circuits.",
        "curtailment_by_load: curtailed_min; dispatch.fairness.indices",
    ),
    "fairness_worst_served_min": Metric(
        "fairness",
        "min",
        "Total curtailment minutes of the most-curtailed opt-in circuit.",
        "curtailment_by_load: curtailed_min; dispatch.fairness.indices",
    ),
    "fairness_jain_index": Metric(
        "fairness",
        "-",
        "Jain fairness index of per-circuit curtailment minutes: 1 is equal, 1/n is one circuit taking "
        "everything. NaN when total opt-in curtailment is below dispatch.fairness_min_curtailment_kwh "
        "(see fairness_reason).",
        "curtailment_by_load: curtailed_min, curtailed_kwh; dispatch.fairness.indices",
    ),
    "fairness_gini_index": Metric(
        "fairness",
        "-",
        "Gini coefficient of per-circuit curtailment minutes: 0 is equal.",
        "curtailment_by_load: curtailed_min; dispatch.fairness.indices",
    ),
    # ---- forecast
    "forecast_coverage_pct": Metric(
        "forecast",
        "%",
        "Share of steps where the realised BAU net kVA lies inside the controller's p10 to p90 band for "
        "that step.",
        f"{_TS}: fc_p10_kva, fc_p90_kva, bau_kva",
    ),
    "forecast_coverage_gap_pp": Metric(
        "forecast",
        "pp",
        "Achieved coverage minus the nominal 80 % of the p10 to p90 band (percentage points).",
        "forecast_coverage_pct",
    ),
    "forecast_mean_width_kva": Metric(
        "forecast", "kVA", "Mean width of the p10 to p90 band.", f"{_TS}: fc_p90_kva - fc_p10_kva"
    ),
    # ---- commercial
    "verified_flex_kwh": Metric(
        "commercial",
        "kWh",
        "Verified flexibility energy: BAU minus actual load-side net demand (BESS excluded), summed over "
        "the supplied steps in the top 10 % of BAU kVA. Can be negative: after an outage the plant delivers "
        "EV energy deferred by the outage at charger power, which the BAU profile does not model "
        "(seen in no_control outage runs).",
        f"{_TS}: bau_p_kw, dt_p_kw, bess_p_kw, bau_kva, supply_available",
    ),
    "verified_flex_mean_kw": Metric(
        "commercial",
        "kW",
        "Mean BAU-minus-actual load-side demand over the same top-10 % steps.",
        "as verified_flex_kwh",
    ),
    "verified_flex_steps_n": Metric(
        "commercial", "count", "Steps in the top-10 % BAU set.", "as verified_flex_kwh"
    ),
    # ---- reasons
    "network_reason": Metric(
        "reason", "text", "Why network and binding-constraint metrics are NaN, or 'available'.", "timeseries"
    ),
    "forecast_reason": Metric(
        "reason", "text", "Why forecast metrics are NaN, or 'available'.", "timeseries"
    ),
    "circuit_reason": Metric(
        "reason",
        "text",
        "Why max-interruption metrics are NaN, or 'available'.",
        "curtailment_by_load",
    ),
    "fairness_reason": Metric(
        "reason",
        "text",
        "Why fairness metrics are NaN, or 'available'. Below dispatch.fairness_min_curtailment_kwh total "
        "curtailment the indices are undefined and the reason states the threshold.",
        "curtailment_by_load: curtailed_kwh",
    ),
    "ev_reason": Metric(
        "reason", "text", "Why EV completion metrics are NaN, or 'available'.", "summary.json"
    ),
    "losses_reason": Metric(
        "reason",
        "text",
        "Why losses_kwh is NaN, or 'available'.",
        "config: thermal_profiles.<active profile>.p_ll_rated_w; timeseries: dt_kva_pu",
    ),
    "pump_reason": Metric("reason", "text", "Why pump shortfall is NaN, or 'available'.", "pump_run_by_day"),
    "connection_reason": Metric(
        "reason", "text", "Why connection-based reliability metrics are NaN, or 'available'.", "loads_meta"
    ),
}


# ---------------------------------------------------------------------------- inputs


def load_run(out_dir: str | Path) -> RunResult:
    """Read a finished run from its output directory (written by :func:`dtg.simulator.run.run_scenario`)."""
    root = Path(out_dir)
    frame = pd.read_csv(root / "timeseries.csv", index_col=0)
    frame.index = pd.to_datetime(frame.index, utc=True).tz_convert(TZ).rename("timestamp")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    events = read_jsonl(root / "events.jsonl")
    tables = {
        name: pd.read_csv(root / f"{name}.csv") for name in LOAD_TABLES if (root / f"{name}.csv").exists()
    }
    return RunResult(frame, events, manifest, summary, root, tables)


def _as_run(run: RunResult | str | Path) -> RunResult:
    return run if isinstance(run, RunResult) else load_run(run)


def _require_extras(ts: pd.DataFrame) -> None:
    missing = [c for c in TIMESERIES_EXTRAS if c not in ts.columns]
    if missing:
        raise ValueError(f"run timeseries lacks {missing}; re-run the scenario with the current runner")


def _criterion(run: RunResult) -> ThermalCriterion:
    return ThermalCriterion.from_config(run.manifest["resolved_config"], "normal")


# ---------------------------------------------------------------------------- families


def transformer_safety(run: RunResult) -> dict[str, float]:
    ts = run.timeseries
    cfg = run.manifest["resolved_config"]
    crit = _criterion(run)
    hot = ts.hot_spot_c > crit.hot_spot_max_c
    oil = ts.top_oil_c > crit.top_oil_max_c
    current = ts.dt_kva_pu > crit.current_max_pu
    replacement = float(value(cfg, "dispatch.ageing.dt_replacement_cost_inr"))
    design_life = float(value(cfg, "dispatch.ageing.design_life_h"))
    lol = float(ts.loss_of_life_h.max())
    flex_events = sum(
        1 for e in run.events if e.type == "ESCALATION" and e.payload.get("code") == "INSUFFICIENT_FLEX"
    )
    return {
        "max_hot_spot_c": float(ts.hot_spot_c.max()),
        "max_top_oil_c": float(ts.top_oil_c.max()),
        "loss_of_life_h": lol,
        "mean_relative_ageing_pu": float(ts.rel_ageing.mean()),
        "ageing_cost_inr": replacement / design_life * lol,
        "minutes_over_normal_criterion_min": float((hot | oil | current).sum() * STEP_MIN),
        "minutes_over_hot_spot_min": float(hot.sum() * STEP_MIN),
        "minutes_over_top_oil_min": float(oil.sum() * STEP_MIN),
        "minutes_over_current_min": float(current.sum() * STEP_MIN),
        "insufficient_flex_events_n": float(flex_events),
    }


def reliability(run: RunResult) -> dict[str, Any]:
    ts = run.timeseries
    meta = run.load_tables.get("loads_meta")
    supply = ts.supply_available.astype(bool)
    unserved_critical = ts.critical_unserved_kw > EPS
    demand_critical = float(ts.critical_served_kw.sum() + ts.critical_unserved_kw.sum())
    out: dict[str, Any] = {
        "essential_eens_kwh": float(ts.critical_unserved_kw.sum() * STEP_H),
        "critical_bus_availability_pct": (
            100.0 * float(ts.critical_served_kw.sum()) / demand_critical if demand_critical > 0 else NAN
        ),
        "total_unserved_kwh": float(ts.unserved_kw.sum() * STEP_H),
        "outage_min": float((~supply).sum() * STEP_MIN),
    }
    if meta is None:
        out.update(
            essential_connections_n=NAN,
            essential_customer_min_lost=NAN,
            customer_connections_n=NAN,
            customer_min_lost_all=NAN,
            connection_reason="loads_meta not in run outputs; re-run the scenario",
        )
        return out
    t0 = int(meta.critical_bus.astype(bool).sum())
    customers = int(meta.load_class.isin(CUSTOMER_CLASSES).sum())
    out.update(
        essential_connections_n=float(t0),
        essential_customer_min_lost=float(t0 * STEP_MIN * unserved_critical.sum()),
        customer_connections_n=float(customers),
        customer_min_lost_all=float(customers * out["outage_min"]),
        connection_reason="available",
    )
    return out


def service_energy(ts: pd.DataFrame, cfg: dict) -> dict[str, float]:
    """Source-resolved service report for a full 15-minute run, before CSV rounding.

    PV generation is realised AC output. Potential minus generation measures curtailment,
    including PV unavailable to an islanded critical bus. The legacy tariff/PV composite
    stays in :func:`grid` for reproduction only. Storage losses are conversion losses.
    """
    if ts.empty:
        raise ValueError("empty service trace")
    if not ts.supply_available.all() and "pv_potential_kw" not in ts:
        raise ValueError("outage curtailment needs pv_potential_kw")
    capacity = float(value(cfg, "bess.energy_kwh"))
    eta_c = float(value(cfg, "bess.eta_charge"))
    eta_d = float(value(cfg, "bess.eta_discharge"))
    initial = float(value(cfg, "bess.soc_init")) * capacity
    previous = initial
    totals: dict[str, float] = {}
    max_residual = 0.0
    for row in ts.itertuples():
        pv, net, bess = row.pv_kw, row.dt_p_kw, row.bess_p_kw
        if not row.supply_available and (pv != 0 or net != 0 or bess < 0):
            raise ValueError("inconsistent grid or PV power during outage")
        potential = getattr(row, "pv_potential_kw", pv)
        if not math.isfinite(potential) or potential < pv:
            raise ValueError("PV potential must cover generation")
        load = getattr(row, "served_load_kw", net + pv + bess)
        charge, discharge = max(-bess, 0.0), max(bess, 0.0)
        flows = energy_flows(pv, load, charge, discharge)
        flows["pv_curtailed_kw"] = potential - pv
        flows["pv_potential_kw"] = potential
        flows["storage_loss_kw"] = charge * (1 - eta_c) + discharge * (1 / eta_d - 1)
        for key, kw in flows.items():
            totals[key + "h"] = totals.get(key + "h", 0.0) + kw * STEP_H

        stored = row.bess_soc * capacity if capacity else 0.0
        delta = (charge * eta_c - discharge / eta_d) * STEP_H
        storage_error = abs(stored - previous - delta)
        grid_error = abs(flows["import_kw"] - flows["export_kw"] - net) * STEP_H
        if not math.isfinite(storage_error + grid_error) or max(storage_error, grid_error) >= 1e-6:
            raise ValueError(f"energy residual at {row.Index} exceeds tolerance")
        max_residual = max(max_residual, storage_error, grid_error)
        previous = stored
    in_window = renewable_window(ts.index, cfg).to_numpy()
    totals.update(
        flex_kwh_solar_window_kwh=float(ts.flex_kw[in_window].sum() * STEP_H),
        storage_change_kwh=previous - initial,
        max_residual_kwh=max_residual,
    )
    return totals


def grid(run: RunResult) -> dict[str, float]:
    ts = run.timeseries
    cfg = run.manifest["resolved_config"]
    _require_extras(ts)
    in_window = renewable_window(ts.index, cfg).to_numpy()
    flex_solar = float(ts.flex_kw[in_window].sum() * STEP_H)
    pv_self = float(np.clip(ts.pv_kw - np.clip(-ts.dt_p_kw, 0.0, None), 0.0, None).sum() * STEP_H)
    grid_price = tod_price(ts.index, cfg, "grid").to_numpy()
    ev_price = tod_price(ts.index, cfg, "ev").to_numpy()
    grid_part = np.clip(ts.dt_p_kw.to_numpy() - ts.ev_kw.to_numpy(), 0.0, None)
    cost = float((grid_part * grid_price + ts.ev_kw.to_numpy() * ev_price).sum() * STEP_H)
    return {
        "peak_kva": float(ts.dt_kva.max()),
        "peak_pu": float(ts.dt_kva_pu.max()),
        "peak_import_kw": float(ts.dt_p_kw.max()),
        "hours_above_1pu_h": float((ts.dt_kva_pu > 1.0).sum() * STEP_H),
        "load_shifted_kwh": float(ts.shifted_kw.sum() * STEP_H),
        "flex_kwh_solar_window_kwh": flex_solar,
        "pv_self_consumption_kwh": pv_self,
        "renewable_aligned_kwh": flex_solar + pv_self,
        "tod_energy_cost_inr": cost,
        "reverse_flow_h": float((ts.dt_p_kw < 0).sum() * STEP_H),
        "min_net_kw": float(ts.dt_p_kw.min()),
    }


def losses(run: RunResult) -> dict[str, Any]:
    """DT copper load loss: ``P_LL,rated * sum(K^2) * 0.25 h`` with ``K = dt_kva_pu``.

    The rated load loss comes from the active thermal profile (``p_ll_rated_w``, converted to kW). The
    no-load loss is constant and not included. A missing profile leaf or a NaN loading gives NaN with a
    reason.
    """
    cfg = run.manifest["resolved_config"]
    profile = str(value(cfg, "transformer.thermal_profile"))
    leaves = cfg.get("thermal_profiles", {}).get(profile, {})
    if "p_ll_rated_w" not in leaves:
        return {"losses_kwh": NAN, "losses_reason": f"thermal profile {profile!r} has no p_ll_rated_w"}
    k = run.timeseries.dt_kva_pu.to_numpy(dtype=float)
    if not np.isfinite(k).all():
        return {"losses_kwh": NAN, "losses_reason": "dt_kva_pu contains non-finite values"}
    p_ll_kw = float(value(cfg, f"thermal_profiles.{profile}.p_ll_rated_w")) / 1000.0
    return {"losses_kwh": float(p_ll_kw * np.sum(k * k) * STEP_H), "losses_reason": "available"}


def customer(run: RunResult) -> dict[str, Any]:
    ts = run.timeseries
    summary = run.summary
    circuits = run.load_tables.get("curtailment_by_load")
    pumps = run.load_tables.get("pump_run_by_day")
    out: dict[str, Any] = {"curtailed_kwh": float(ts.curtailed_kw.sum() * STEP_H)}
    if circuits is None:
        out.update(
            max_consecutive_interruption_min=NAN, circuit_reason="curtailment_by_load not in run outputs"
        )
    elif circuits.empty:
        out.update(max_consecutive_interruption_min=NAN, circuit_reason="no opt-in circuits in this run")
    else:
        out.update(
            max_consecutive_interruption_min=float(circuits.max_continuous_min.max()),
            circuit_reason="available",
        )
    if "ev_completion_pct" not in summary:
        out.update(
            ev_completion_pct=NAN,
            ev_eligible_sessions_n=NAN,
            ev_unmet_kwh=NAN,
            ev_reason="summary has no ev_* block",
        )
    elif summary["ev_completion_pct"] is None:
        out.update(
            ev_completion_pct=NAN,
            ev_eligible_sessions_n=float(summary["ev_eligible_sessions"]),
            ev_unmet_kwh=NAN,
            ev_reason="no eligible EV sessions (all truncated by the run boundary or a gap)",
        )
    else:
        out.update(
            ev_completion_pct=float(summary["ev_completion_pct"]),
            ev_eligible_sessions_n=float(summary["ev_eligible_sessions"]),
            ev_unmet_kwh=float(summary["ev_requested_kwh"]) - float(summary["ev_delivered_kwh"]),
            ev_reason="available",
        )
    if pumps is None:
        out.update(pump_shortfall_h=NAN, pump_reason="pump_run_by_day not in run outputs")
    elif pumps.empty:
        out.update(pump_shortfall_h=NAN, pump_reason="no pumps in this run")
    else:
        targeted = pumps.dropna(subset=["target_run_h"])
        shortfall = np.clip(targeted.target_run_h - targeted.run_h, 0.0, None).sum()
        out.update(pump_shortfall_h=float(shortfall), pump_reason="available")
    return out


FAIRNESS_KEYS = (
    "fairness_spread_min",
    "fairness_worst_served_min",
    "fairness_jain_index",
    "fairness_gini_index",
)


def fairness_from_circuits(circuits: pd.DataFrame | None, min_curtailment_kwh: float) -> dict[str, Any]:
    """Fairness over per-circuit curtailment, undefined (NaN with a reason) below a total-energy floor.

    Jain and Gini compare shares of the total, so with almost no curtailment one 15-minute step decides the
    index (results-v1: 0.09 with 0.1 kWh curtailed), and with none the old code returned 1.0 as if it were
    equal. Below ``min_curtailment_kwh`` total curtailed energy the indices are therefore NaN. The threshold
    is inclusive: a total equal to it is reported.
    """
    if circuits is None or circuits.empty:
        return {**dict.fromkeys(FAIRNESS_KEYS, NAN), "fairness_reason": "no opt-in circuits in this run"}
    total_kwh = float(circuits.curtailed_kwh.sum())
    if total_kwh < min_curtailment_kwh:
        return {
            **dict.fromkeys(FAIRNESS_KEYS, NAN),
            "fairness_reason": f"curtailment below {min_curtailment_kwh:g} kWh; fairness undefined",
        }
    index = fairness.indices(circuits.curtailed_min.to_numpy(dtype=float))
    return {
        "fairness_spread_min": index["spread"],
        "fairness_worst_served_min": index["worst_served"],
        "fairness_jain_index": index["jain"],
        "fairness_gini_index": index["gini"],
        "fairness_reason": "available",
    }


def fairness_indices(run: RunResult) -> dict[str, Any]:
    threshold = float(value(run.manifest["resolved_config"], "dispatch.fairness_min_curtailment_kwh"))
    return fairness_from_circuits(run.load_tables.get("curtailment_by_load"), threshold)


def network(run: RunResult) -> dict[str, Any]:
    ts = run.timeseries
    cfg = run.manifest["resolved_config"]
    missing = [c for c in NETWORK_COLUMNS if c not in ts.columns]
    if missing:
        nan_keys = {"reverse_flow_hours": NAN, "max_reverse_flow_kw": NAN, "voltage_violation_minutes": NAN}
        nan_keys.update(dict.fromkeys((f"binding_constraint_share_{x}" for x in BINDING_LABELS), NAN))
        return {
            **nan_keys,
            "pv_curtailed_kwh": 0.0,
            "network_reason": f"run lacks {missing}; re-run the scenario with the current runner",
        }
    reverse = ts.reverse_flow_kw.fillna(0.0).to_numpy(dtype=float)
    vmax, vmin = float(value(cfg, "network.voltage.v_max_pu")), float(value(cfg, "network.voltage.v_min_pu"))
    high = (ts.v_proxy_max_pu > vmax + EPS).to_numpy()
    low = (ts.v_proxy_min_pu < vmin - EPS).to_numpy()
    out: dict[str, Any] = {
        "reverse_flow_hours": float((reverse > EPS).sum() * STEP_H),
        "max_reverse_flow_kw": float(reverse.max()) if len(reverse) else NAN,
        "voltage_violation_minutes": float((high | low).sum() * STEP_MIN),
        "pv_curtailed_kwh": 0.0,
        "network_reason": "available",
    }
    labels = ts.binding_constraint.astype(str)
    for label in BINDING_LABELS:
        out[f"binding_constraint_share_{label}"] = float((labels == label).mean()) if len(labels) else NAN
    return out


def action_tiers(run: RunResult) -> dict[str, str]:
    """Load id -> tier label such as ``"T2"``, read from structure and never from the ``why`` prose.

    The ACTION event's ``tier`` field wins. Logs written before that field existed fall back to the
    ``loads_meta`` table, matching the EV session id ``vehicle/date`` on its vehicle (``split("/")[0]``,
    as the plant does). Loads ``loads_meta`` also lists are included even without an ACTION. A load found
    in neither source is absent, so its tier is unknown, not guessed.
    """
    meta = run.load_tables.get("loads_meta")
    meta_tiers: dict[str, str] = {}
    if meta is not None and {"id", "tier"} <= set(meta.columns):
        meta_tiers = {
            str(i): t for i, t in zip(meta["id"], meta["tier"], strict=True) if isinstance(t, str) and t
        }
    tiers: dict[str, str] = {}
    unresolved: list[str] = []
    for event in run.events:
        if event.type != ACTION:
            continue
        load_id, tier = event.payload.get("load_id"), event.payload.get("tier")
        if not isinstance(load_id, str):
            continue
        if isinstance(tier, str) and tier:
            tiers.setdefault(load_id, tier)
        else:
            unresolved.append(load_id)
    for load_id in unresolved:
        found = meta_tiers.get(load_id, meta_tiers.get(load_id.split("/")[0]))
        if found is not None:
            tiers.setdefault(load_id, found)
    for load_id, tier in meta_tiers.items():
        tiers.setdefault(load_id, tier)
    return tiers


def forecast(run: RunResult) -> dict[str, Any]:
    ts = run.timeseries
    nan_keys = {"forecast_coverage_pct": NAN, "forecast_coverage_gap_pp": NAN, "forecast_mean_width_kva": NAN}
    if not {"fc_p10_kva", "fc_p90_kva"} <= set(ts.columns):
        return {**nan_keys, "forecast_reason": "no forecast quantiles in timeseries"}
    lo, hi, realised = ts.fc_p10_kva, ts.fc_p90_kva, ts.bau_kva
    valid = lo.notna() & hi.notna() & realised.notna()
    if not valid.any():
        return {**nan_keys, "forecast_reason": "forecast quantiles are all NaN"}
    inside = ((realised >= lo) & (realised <= hi))[valid]
    coverage = 100.0 * float(inside.mean())
    return {
        "forecast_coverage_pct": coverage,
        "forecast_coverage_gap_pp": coverage - NOMINAL_COVERAGE_PCT,
        "forecast_mean_width_kva": float((hi - lo)[valid].mean()),
        "forecast_reason": "available",
    }


def commercial(run: RunResult) -> dict[str, float]:
    ts = run.timeseries
    _require_extras(ts)
    supplied = ts.supply_available.astype(bool)
    nan_out = {"verified_flex_kwh": NAN, "verified_flex_mean_kw": NAN, "verified_flex_steps_n": 0.0}
    if not supplied.any():
        return nan_out
    threshold = float(ts.bau_kva[supplied].quantile(1.0 - TOP_BAU_SHARE))
    selected = supplied & (ts.bau_kva >= threshold)
    load_side_actual = ts.dt_p_kw + ts.bess_p_kw  # BESS discharge is not demand-side flexibility
    reduction = (ts.bau_p_kw - load_side_actual)[selected]
    return {
        "verified_flex_kwh": float(reduction.sum() * STEP_H),
        "verified_flex_mean_kw": float(reduction.mean()),
        "verified_flex_steps_n": float(selected.sum()),
    }


# ---------------------------------------------------------------------------- public API


def compute(run: RunResult | str | Path) -> dict[str, Any]:
    """Every metric in :data:`METRICS` for one run (a RunResult or an output directory), in registry order."""
    run = _as_run(run)
    values: dict[str, Any] = {}
    values.update(transformer_safety(run))
    values.update(reliability(run))
    values.update(grid(run))
    values.update(losses(run))
    values.update(network(run))
    values.update(customer(run))
    values.update(fairness_indices(run))
    values.update(forecast(run))
    values.update(commercial(run))
    if set(values) != set(METRICS):
        extra, missing = sorted(set(values) - set(METRICS)), sorted(set(METRICS) - set(values))
        raise RuntimeError(f"metric registry mismatch: undocumented {extra}, not computed {missing}")
    return {key: values[key] for key in METRICS}


def _numeric(value_: Any) -> bool:
    return isinstance(value_, (int, float)) and not isinstance(value_, bool)


def compare(run: RunResult | str | Path, baseline: RunResult | str | Path) -> dict[str, float]:
    """Run minus baseline for every numeric metric, plus the percentage change of the baseline.

    Keys: ``<metric>_delta`` (same unit as the metric) and ``<metric>_pct`` (100 x delta / |baseline|,
    NaN when the baseline is zero or NaN). ``peak_import_reduction_kw`` is the baseline peak minus the run
    peak, so a positive value is a reduction.
    """
    return compare_values(compute(run), compute(baseline))


def compare_values(a: dict[str, Any], b: dict[str, Any]) -> dict[str, float]:
    """:func:`compare` on two :func:`compute` results (run ``a``, baseline ``b``)."""
    out: dict[str, float] = {}
    for key, metric in METRICS.items():
        if metric.family == "reason" or not (_numeric(a[key]) and _numeric(b[key])):
            continue
        delta = float(a[key]) - float(b[key])
        base = float(b[key])
        out[f"{key}_delta"] = delta
        out[f"{key}_pct"] = 100.0 * delta / abs(base) if (np.isfinite(base) and abs(base) > 1e-9) else NAN
    out["peak_import_reduction_kw"] = float(b["peak_import_kw"]) - float(a["peak_import_kw"])
    return out


def render_markdown() -> str:
    """The body of ``docs/metrics.md``, generated from :data:`METRICS`."""
    lines = [
        "# Run metrics",
        "",
        "<!-- Generated from src/dtg/experiments/metrics.py (METRICS). Do not edit by hand; run `make "
        "metrics-docs`. -->",
        "",
        "Every metric is computed from a finished run's outputs (`timeseries.csv`, `events.jsonl`, "
        "`manifest.json`,",
        "`summary.json` and the per-load tables `loads_meta.csv`, `curtailment_by_load.csv`, "
        "`pump_run_by_day.csv`).",
        "The primary reliability metrics are `essential_eens_kwh` and `essential_customer_min_lost`.",
        "SYNTHETIC loads: values are properties of the simulator, not field data.",
        "",
        "Conventions: a step is 15 min (0.25 h); `dt_p_kw` and `dt_kva` are net of PV; a NaN value always "
        "has a",
        "matching `*_reason` key; the normal thermal criterion is used throughout.",
        "",
    ]
    for family, title in FAMILIES.items():
        rows = [(key, m) for key, m in METRICS.items() if m.family == family]
        if not rows:
            continue
        lines += [f"## {title}", "", "| Key | Unit | Definition | Source |", "|---|---|---|---|"]
        lines += [f"| `{key}` | {m.unit} | {m.definition} | {m.source} |" for key, m in rows]
        lines.append("")
    lines += [
        "## Comparison (`compare(run, baseline)`)",
        "",
        "For each numeric metric above: `<key>_delta` (run minus baseline, same unit) and `<key>_pct`",
        "(100 x delta / |baseline|). `peak_import_reduction_kw` is baseline peak import minus run peak "
        "import.",
        "",
        "## Not computed",
        "",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m dtg.experiments.metrics OUT_DIR", file=sys.stderr)
        return 2
    print(json.dumps(compute(args[0]), indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
