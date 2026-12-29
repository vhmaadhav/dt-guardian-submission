"""Break-it stress cases with explicit expected modes (#59).

SYNTHETIC. Every case is built from the committed synthetic load and weather models, or from a
simulator run of them. None of the numbers are field measurements.

A *break-it* case deliberately pushes one failure family beyond its design point and names the
behaviour the technical contract requires:

* ``normal`` -- the controller planned and its own thermal verification passed.
* ``escalate`` -- the plan carries an explicit ``INSUFFICIENT_FLEX`` escalation because the
  transformer envelope cannot be held with the available flexibility.
* ``fallback_greedy`` / ``hold_last`` -- the optimiser failed and the documented fail-safe chain
  answered; both levels log ``OPTIMISER_FALLBACK``.
* ``unserved`` -- a plant-level outage case where the critical bus is partly or wholly unserved.

The expected behaviour for every case quotes ``docs/technical-contract.md`` or ``docs/safety.md``;
:data:`CASES` is the single source used by the tests in ``tests/breakit`` and by
``scripts/breakit_report.py``. Run one case with :func:`run_case`, all of them with
:func:`run_cases`.

Most plan cases make one controller call at the evening peak after warming the plant and the
thermal twin with business-as-usual, instead of a full closed-loop day. That keeps the suite
usable: a full day of DT Guardian planning costs about two minutes on the reference laptop. The
one closed-loop case (injected optimiser timeout) exercises the runner's event plumbing.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any
from unittest.mock import patch

import numpy as np
import pandas as pd

import dtg.dispatch.optimizer as optimizer
from dtg.config import value
from dtg.dispatch.assets import FlexLoad
from dtg.dispatch.battery import reserve_soc
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.types import Observation as ControllerObservation
from dtg.dispatch.types import Signals, check_actions
from dtg.forecasting.base import QuantileForecast
from dtg.forecasting.naive import PersistenceForecaster
from dtg.schema import STEP, TZ
from dtg.simulator import weather
from dtg.simulator.loads import LoadSet, generate_loads, net_kva
from dtg.simulator.outages import generate_events
from dtg.simulator.plant import Plant, bess_from_config
from dtg.simulator.renewable import pv_kw, tod_price
from dtg.simulator.run import horizon, resolve, run_scenario, scenario_weather
from dtg.thermal.headroom import check_profile, headroom
from dtg.thermal.model import ThermalCriterion, ThermalParams, ThermalState, simulate, steady_state, step

SEED = 20261207
STEP_MIN = 15.0
HORIZON_STEPS = 96
PLAN_TIME = "22:45"  # synthetic evening peak in the committed diurnal shape
HEADROOM_QUANTILE = 0.9


@dataclass(frozen=True)
class CaseObservation:
    """One case's observed outcome. ``mode`` is the behaviour label used by the table."""

    case: str
    mode: str
    metrics: dict[str, Any]
    details: dict[str, Any]


@dataclass(frozen=True)
class Case:
    """A break-it case: description, documented expectation, run callable and pass predicate."""

    name: str
    family: str
    stress: str
    expected: str
    basis: str
    run: Callable[[], CaseObservation]
    check: Callable[[CaseObservation], list[str]]
    slow: bool = False


@dataclass(frozen=True)
class Result:
    """A case plus its observation and the failed expectations (empty means pass)."""

    case: Case
    observation: CaseObservation
    failures: list[str]

    @property
    def passed(self) -> bool:
        return not self.failures


@dataclass
class _Prepared:
    cfg: dict[str, Any]
    loads: LoadSet
    plant: Plant
    params: ThermalParams
    criterion: ThermalCriterion
    state: ThermalState
    t: pd.Timestamp
    obs: ControllerObservation
    forecast: QuantileForecast
    headroom_kva: np.ndarray
    ambient_fc: pd.Series
    signals: Signals
    present: dict[str, FlexLoad]
    actual_horizon_ambient: np.ndarray
    bau: pd.Series
    ambient: pd.Series


def _spec(
    *,
    tmax: float,
    tmin: float,
    days: int = 2,
    scale: float | None = None,
    bess_kwh: float = 0.0,
    soc_init: float | None = None,
    ev_need_kwh: float | None = None,
    ev_charger_kw: float | None = None,
    midday_dwell: float | None = None,
    participation_pct: float | None = None,
    ambient_bias_c: float = 0.0,
    ambient_sd_c: float = 0.0,
    solver_timeout_s: float | None = 30.0,
) -> dict[str, Any]:
    """Return a single-resolution scenario spec with the named stress overrides."""
    spec: dict[str, Any] = {
        "name": "breakit",
        "variant": "DT-REF",
        "seed": SEED,
        "days": {"synthetic": {"tmax": tmax, "tmin": tmin, "n": days}},
        "controller": {"name": "dt_guardian"},
        "forecaster": {"name": "persistence", "params": {"spread_frac": 0.1}},
        "bess_kwh": bess_kwh,
        "ambient_forecast": {"bias_c": ambient_bias_c, "sd_c": ambient_sd_c},
        "events": {"overrides": {"disable": ["outages", "comms", "meter", "timeouts"]}},
    }
    overrides: dict[str, Any] = {}
    if scale is not None:
        overrides["neighbourhood.household_scale"] = scale
    if soc_init is not None:
        overrides["bess.soc_init"] = soc_init
    if ev_need_kwh is not None:
        overrides["ev_yard.daily_need_kwh_lo"] = ev_need_kwh
        overrides["ev_yard.daily_need_kwh_hi"] = ev_need_kwh
    if ev_charger_kw is not None:
        overrides["ev_yard.charger_kw_lo"] = ev_charger_kw
        overrides["ev_yard.charger_kw_hi"] = ev_charger_kw
    if midday_dwell is not None:
        overrides["ev_yard.midday_dwell_share"] = midday_dwell
    if participation_pct is not None:
        for klass in ("low_income", "middle_income", "higher_use"):
            overrides[f"neighbourhood.{klass}_opt_in_share_pct"] = participation_pct
    if solver_timeout_s is not None:
        overrides["dispatch.solver_timeout_s"] = solver_timeout_s
    if overrides:
        spec["overrides"] = overrides
    return spec


def _plan_timestamp(index: pd.DatetimeIndex, days: int, plan_time: str) -> pd.Timestamp:
    hour, minute = (int(part) for part in plan_time.split(":"))
    moment = index[0].normalize() + pd.Timedelta(days=days - 1, hours=hour, minutes=minute)
    if moment not in index:
        raise ValueError(f"plan time {plan_time} is not on the scenario index")
    return moment


def _prepare(
    *,
    tmax: float,
    tmin: float,
    days: int = 2,
    plan_time: str = PLAN_TIME,
    scale: float | None = None,
    **overrides: Any,
) -> _Prepared:
    """Warm the plant and thermal twin with BAU, then build one controller step at ``plan_time``."""
    spec = _spec(tmax=tmax, tmin=tmin, days=days, scale=scale, **overrides)
    spec, cfg, _ = resolve(spec)
    met = scenario_weather(spec, cfg)
    index, ambient = met.index, met.temperature_c
    pv = pv_kw(met.shortwave_wm2, None, ambient, cfg=cfg)
    loads = generate_loads(index, ambient, cfg, SEED, spec["variant"])
    bau = net_kva(loads, pv)
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg, "normal")
    plant = Plant(loads, bess_from_config(cfg))
    flex = {f.id: f for f in loads.flex_loads}
    schedule = generate_events(index, cfg, SEED, list(flex), spec["events"]["overrides"])
    ambient_fc = weather.ambient_forecast(
        ambient,
        float(spec["ambient_forecast"]["bias_c"]),
        spec["ambient_forecast"]["sd_c"],
        SEED,
        cfg=cfg,
    )

    t = _plan_timestamp(index, days, plan_time)
    pos = int(index.get_loc(t))
    state = steady_state(float(bau.iloc[0]), float(ambient.iloc[0]), params)
    for i in range(pos):
        plant.step(index[i], [], True)
        state = step(state, float(bau.iloc[i]), float(ambient.iloc[i]), STEP_MIN, params)

    extended_index = pd.date_range(index[0], index[-1] + pd.Timedelta(days=1), freq=STEP)
    extended = pd.Series(horizon(bau, extended_index), index=extended_index)
    forecaster = PersistenceForecaster(extended, spread_frac=0.1)
    fi = pd.date_range(t, periods=HORIZON_STEPS, freq=STEP)
    forecast = forecaster.predict(t, HORIZON_STEPS, pd.DataFrame(index=fi))
    amb = horizon(ambient_fc, fi)
    hr = headroom(
        state,
        amb,
        params,
        criterion,
        HORIZON_STEPS,
        forecast.quantiles[HEADROOM_QUANTILE],
        hold_steps=int(value(cfg, "dispatch.headroom_hold_steps")),
    )
    present = {
        key: load
        for key, load in flex.items()
        if load.load_class != "ev_charger"
        or (
            load.deadline > t
            and (
                load.earliest < fi[-1] + STEP
                or any(start < fi[-1] + STEP and end > t for start, end in load.presence_windows)
            )
        )
    }
    totals = loads.totals()
    p_prev = float(totals.dt_p_kw.iloc[pos - 1] - pv.iloc[pos - 1])
    q_prev = float(totals.dt_q_kvar.iloc[pos - 1])
    obs = ControllerObservation(
        t,
        math.hypot(p_prev, q_prev),
        float(ambient.loc[t]),
        state,
        None if plant.bess is None else plant.bess.soc,
        {key: True for key in present},
    )
    signals = Signals(
        tod_price(fi, cfg).to_numpy(),
        schedule.supply_available(fi).to_numpy(),
        horizon(pv, fi),
    )
    return _Prepared(
        cfg=cfg,
        loads=loads,
        plant=plant,
        params=params,
        criterion=criterion,
        state=state,
        t=t,
        obs=obs,
        forecast=forecast,
        headroom_kva=hr,
        ambient_fc=ambient_fc,
        signals=signals,
        present=present,
        actual_horizon_ambient=horizon(ambient, fi),
        bau=bau,
        ambient=ambient,
    )


def _run_plan(
    prep: _Prepared,
    *,
    endpoint_online: dict[str, bool] | None = None,
    present: dict[str, FlexLoad] | None = None,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Run one controller call, capturing the last verification check and its planned profile."""
    present = prep.present if present is None else present
    obs = prep.obs if endpoint_online is None else replace(prep.obs, endpoint_online=endpoint_online)
    controller = DTGuardian(prep.cfg, prep.plant, prep.loads, prep.params, prep.criterion, prep.ambient_fc)
    captured: list[tuple[np.ndarray, np.ndarray, Any]] = []
    original = optimizer.check_profile

    def spy(state, kva, ambient, params, criterion, **kwargs):
        checked = original(state, kva, ambient, params, criterion, **kwargs)
        captured.append((np.array(kva, copy=True), np.array(ambient, copy=True), checked))
        return checked

    optimizer.check_profile = spy
    try:
        plan = controller.plan(obs, prep.forecast, prep.headroom_kva, present, prep.signals)
    finally:
        optimizer.check_profile = original

    codes = [escalation.code for escalation in plan.escalations]
    if plan.solver_status == "hold_last":
        mode = "hold_last"
    elif plan.solver_status == "fallback_greedy":
        mode = "fallback_greedy"
    elif "INSUFFICIENT_FLEX" in codes:
        mode = "escalate"
    else:
        mode = "normal"
    diagnostics = controller.last_diagnostics or {}
    tiers = {key: int(load.tier) for key, load in present.items()}
    direct = {key for key, load in present.items() if load.control.value == "direct"}
    ev_ids = {key for key, load in present.items() if load.load_class == "ev_charger"}
    actions = [
        {
            "load_id": action.load_id,
            "kind": action.kind.value,
            "kw": float(action.kw),
            "tier": int(action.why.tier),
            "direct": action.load_id in direct,
            "ev": action.load_id in ev_ids,
        }
        for action in plan.actions
    ]
    t0 = t1 = 0
    for action in plan.actions:
        if action.load_id == "BESS":
            continue
        tier = int(action.why.tier)
        t0 += tier == 0
        t1 += tier == 1
    try:
        check_actions(plan.actions, present)
        valid_actions = True
        action_error = ""
    except ValueError as exc:  # pragma: no cover - a failure is reported, not hidden
        valid_actions = False
        action_error = str(exc)
    if captured:
        planned_kva, forecast_ambient, last_check = captured[-1]
        actual_check = check_profile(
            prep.state,
            planned_kva,
            prep.actual_horizon_ambient,
            prep.params,
            prep.criterion,
        )
    else:  # no verification solve ran (solver failed before the verify loop)
        planned_kva = np.zeros(0)
        last_check = None
        actual_check = None
    metrics: dict[str, Any] = {
        "solver_status": plan.solver_status,
        "escalation_codes": codes,
        "thermal_ok": bool(diagnostics.get("thermal_ok", False)),
        "violations": list(diagnostics.get("violations", [])),
        "deficit": bool(diagnostics.get("deficit", "")),
        "verify_solves": int(diagnostics.get("verify_solves", 0)),
        "max_headroom_kva": float(np.nanmax(prep.headroom_kva)),
        "headroom_cap_kva": float(prep.criterion.current_max_pu * prep.params.rated_kva),
        "max_planned_kva": float(np.nanmax(planned_kva)) if planned_kva.size else None,
        "max_forecast_hot_spot_c": None if last_check is None else float(last_check.max_hot_spot_c),
        "max_forecast_top_oil_c": None if last_check is None else float(last_check.max_top_oil_c),
        "actual_thermal_ok": None if actual_check is None else bool(actual_check.ok),
        "max_actual_hot_spot_c": None if actual_check is None else float(actual_check.max_hot_spot_c),
        "max_actual_top_oil_c": None if actual_check is None else float(actual_check.max_top_oil_c),
        "t0_actions": t0,
        "t1_actions": t1,
        "valid_actions": valid_actions,
        "action_error": action_error,
        "n_actions": len(plan.actions),
        "n_ev_actions": int(sum(action["ev"] for action in actions)),
        "n_load_actions": int(sum(action["load_id"] != "BESS" for action in actions)),
        "rated_kva": float(prep.params.rated_kva),
        "fallback_cap_pu": float(value(prep.cfg, "dispatch.fallback_cap_pu")),
        "forecast_p90_first_kva": float(prep.forecast.p90[0]),
        "direct_cap_available_kw": max(
            0.0,
            float(value(prep.cfg, "dispatch.fallback_cap_pu")) * float(prep.params.rated_kva)
            - float(prep.forecast.p90[0]),
        ),
    }
    details = {
        "actions": actions,
        "tiers": tiers,
        "planned_kva": planned_kva,
        "t": prep.t,
        "stress_peak_kva": float(prep.bau.max()),
        "state_hot_spot_c": float(prep.state.hot_spot_c),
        "state_top_oil_c": float(prep.state.top_oil_c),
    }
    return mode, metrics, details


def _plan_observation(case: str, prep: _Prepared, **kwargs: Any) -> CaseObservation:
    mode, metrics, details = _run_plan(prep, **kwargs)
    return CaseObservation(case, mode, metrics, details)


def _base_failures(obs: CaseObservation) -> list[str]:
    """Safety properties every controller case must satisfy."""
    failures = []
    if not obs.metrics["valid_actions"]:
        failures.append(f"check_actions rejected the plan: {obs.metrics['action_error']}")
    if obs.metrics["t0_actions"]:
        failures.append("plan targeted a T0 load")
    if obs.metrics["t1_actions"]:
        failures.append("plan targeted a T1 load in normal mode")
    if obs.metrics["max_headroom_kva"] > obs.metrics["headroom_cap_kva"] + 0.5:
        failures.append("headroom exceeded the current-limit cap (infinite headroom assumed)")
    return failures


# --------------------------------------------------------------------------- thermal extremes


def _thermal_40c() -> CaseObservation:
    prep = _prepare(tmax=40, tmin=36, plan_time="22:45", participation_pct=10.0)
    return _plan_observation("thermal_40c", prep)


def _thermal_44c() -> CaseObservation:
    prep = _prepare(tmax=44, tmin=36, plan_time="22:45", participation_pct=10.0)
    return _plan_observation("thermal_44c", prep)


def _thermal_48c_scaled() -> CaseObservation:
    # Two synthetic design days with household_scale=1.1: without control the twin reaches
    # about 165 degC hot spot, so the stress is genuinely beyond the normal criterion.
    prep = _prepare(tmax=48, tmin=40, plan_time="22:45", scale=1.1, participation_pct=10.0)
    stress = simulate(prep.bau.to_numpy(), prep.ambient.to_numpy(), prep.params)
    baseline_max_hot_spot = float(stress["hot_spot_c"].max())
    obs = _plan_observation("thermal_48c_scaled", prep)
    obs.metrics["baseline_max_hot_spot_c"] = baseline_max_hot_spot
    return obs


def _check_thermal_normal(obs: CaseObservation) -> list[str]:
    failures = _base_failures(obs)
    if obs.mode != "normal":
        failures.append(f"expected normal mode, observed {obs.mode}")
    if not obs.metrics["thermal_ok"]:
        failures.append("thermal verification failed without an escalation")
    if obs.metrics["max_forecast_hot_spot_c"] is not None:
        if obs.metrics["max_forecast_hot_spot_c"] > 120.0:
            failures.append("planned hot spot exceeded the 120 degC normal criterion")
        if obs.metrics["max_forecast_top_oil_c"] > 105.0:
            failures.append("planned top oil exceeded the 105 degC normal criterion")
    if (
        obs.metrics["max_planned_kva"] is not None
        and obs.metrics["max_planned_kva"] > obs.metrics["headroom_cap_kva"] + 0.5
    ):
        failures.append("planned profile exceeded the physical current cap")
    return failures


def _check_thermal_48c_scaled(obs: CaseObservation) -> list[str]:
    failures = _base_failures(obs)
    if obs.metrics["baseline_max_hot_spot_c"] <= 120.0:
        failures.append("stress is not real: uncontrolled twin stayed below 120 degC")
    if obs.mode not in {"normal", "escalate"}:
        failures.append(f"expected normal or escalate, observed {obs.mode}")
    if not obs.metrics["thermal_ok"] and "INSUFFICIENT_FLEX" not in obs.metrics["escalation_codes"]:
        failures.append("thermal verification failed without INSUFFICIENT_FLEX")
    if obs.metrics["thermal_ok"] and obs.metrics["max_forecast_hot_spot_c"] > 120.0:
        failures.append("thermal verification passed above the hot-spot criterion")
    return failures


# --------------------------------------------------------------------------- demand shocks


def _ev_baseline(scale: float | None = None, tmax: float = 44, tmin: float = 36) -> LoadSet:
    """Same day and neighbourhood with the default EV draw, for the surge comparison."""
    baseline = _spec(tmax=tmax, tmin=tmin, days=2, scale=scale)
    baseline["name"] = "breakit_ev_baseline"
    resolved, cfg, _ = resolve(baseline)
    met = scenario_weather(resolved, cfg)
    return generate_loads(met.index, met.temperature_c, cfg, SEED, resolved["variant"])


def _ev_surge() -> CaseObservation:
    prep = _prepare(
        tmax=44,
        tmin=36,
        plan_time="22:45",
        ev_need_kwh=6.0,
        ev_charger_kw=1.5,
        midday_dwell=0.0,
        participation_pct=10.0,
    )
    baseline = _ev_baseline()
    baseline_peak = float(baseline.totals().dt_kva.max())
    ev_state = prep.plant.device_states(prep.t)["ev"]
    present_ev = sum(1 for session in ev_state.values() if session["present"])
    present_need = sum(
        1 for session in ev_state.values() if session["present"] and session["remaining_kwh"] > 0
    )
    remaining = sum(session["remaining_kwh"] for session in ev_state.values() if session["present"])
    obs = _plan_observation("ev_surge", prep)
    obs.metrics.update(
        {
            "vehicles": len({session["vehicle_id"] for session in ev_state.values()}),
            "present_vehicles": present_ev,
            "present_with_need": present_need,
            "present_remaining_kwh": round(remaining, 3),
            "surge_peak_kva": float(prep.loads.totals().dt_kva.max()),
            "baseline_peak_kva": baseline_peak,
            "surge_delta_kw": float(prep.loads.totals().dt_kva.max()) - baseline_peak,
        }
    )
    return obs


def _check_ev_surge(obs: CaseObservation) -> list[str]:
    failures = _base_failures(obs)
    # The calibrated 2026-10-21 load model makes this surge exceed the rolling 24 h ageing budget on
    # the hottest design day, so the contract allows exactly one outcome: a thermally verified normal
    # plan, or an explicit INSUFFICIENT_FLEX escalation. A silent violation is still a failure.
    allowed = {"normal", "escalate"}
    if obs.mode not in allowed:
        failures.append(f"expected normal planning or explicit escalation, observed {obs.mode}")
    if obs.mode == "normal" and not obs.metrics["thermal_ok"]:
        failures.append("normal mode did not pass thermal verification")
    if obs.mode == "escalate" and "INSUFFICIENT_FLEX" not in obs.metrics["escalation_codes"]:
        failures.append("escalated without the documented INSUFFICIENT_FLEX code")
    if obs.mode == "escalate" and not obs.metrics["violations"]:
        failures.append("escalated without naming the violated constraint")
    if obs.metrics["present_vehicles"] != 20:
        failures.append(f"only {obs.metrics['present_vehicles']}/20 vehicles present at the peak")
    if obs.metrics["present_with_need"] != 20:
        failures.append("not every present vehicle still had unmet daily need at the peak")
    if obs.metrics["surge_delta_kw"] < 5.0:
        failures.append("EV surge does not raise the evening peak")
    if obs.mode == "normal" and not obs.metrics["n_ev_actions"]:
        failures.append("normal mode issued no EV action during the surge")
    if (
        obs.metrics["max_planned_kva"] is not None
        and obs.metrics["max_planned_kva"] > obs.metrics["headroom_cap_kva"] + 0.5
    ):
        failures.append("planning profile exceeded the physical current cap")
    return failures


def _bad_forecast() -> CaseObservation:
    # The runner exposes ambient forecast error only; there is no PV-forecast error knob.
    # A 8 degC too-cool ambient forecast is the documented forecast-miss stress.
    prep = _prepare(
        tmax=44,
        tmin=36,
        plan_time="22:45",
        ambient_bias_c=-8.0,
        ambient_sd_c=0.0,
        participation_pct=10.0,
    )
    actual_hr = headroom(
        prep.state,
        prep.actual_horizon_ambient,
        prep.params,
        prep.criterion,
        HORIZON_STEPS,
        prep.forecast.quantiles[HEADROOM_QUANTILE],
        hold_steps=int(value(prep.cfg, "dispatch.headroom_hold_steps")),
    )
    obs = _plan_observation("bad_ambient_forecast", prep)
    obs.metrics.update(
        {
            "forecast_bias_c": -8.0,
            "headroom_first_biased_kva": float(prep.headroom_kva[0]),
            "headroom_first_actual_kva": float(actual_hr[0]),
            "headroom_gap_kva": float(prep.headroom_kva[0] - actual_hr[0]),
        }
    )
    return obs


def _check_bad_forecast(obs: CaseObservation) -> list[str]:
    failures = _base_failures(obs)
    if obs.mode not in {"normal", "escalate"}:
        failures.append(f"expected normal or escalate, observed {obs.mode}")
    if obs.metrics["headroom_gap_kva"] <= 0.0:
        failures.append("too-cool forecast did not increase the applied headroom")
    if not obs.metrics["thermal_ok"] and "INSUFFICIENT_FLEX" not in obs.metrics["escalation_codes"]:
        failures.append("a predicted thermal violation was accepted silently")
    if (
        obs.metrics["actual_thermal_ok"] is False
        and "INSUFFICIENT_FLEX" not in obs.metrics["escalation_codes"]
    ):
        failures.append("actual-ambient thermal check failed without an escalation")
    return failures


def _deep_overload() -> CaseObservation:
    prep = _prepare(tmax=44, tmin=36, plan_time="22:45", scale=1.5, participation_pct=20.0)
    obs = _plan_observation("deep_overload", prep)
    obs.metrics["bau_peak_pu"] = float(prep.bau.max()) / prep.params.rated_kva
    return obs


def _check_deep_overload(obs: CaseObservation) -> list[str]:
    failures = _base_failures(obs)
    if obs.metrics["bau_peak_pu"] <= 1.5:
        failures.append("stress is not real: uncontrolled peak is not above the 1.5 pu limit")
    if obs.mode != "escalate":
        failures.append(f"expected escalate, observed {obs.mode}")
    if "INSUFFICIENT_FLEX" not in obs.metrics["escalation_codes"]:
        failures.append("missing INSUFFICIENT_FLEX escalation")
    return failures


def _opt_outs() -> CaseObservation:
    prep = _prepare(tmax=44, tmin=36, plan_time="22:45", scale=1.2)
    no_consent = {key: replace(load, consent=False) for key, load in prep.present.items()}
    offline = {key: False for key in prep.present}
    obs = _plan_observation("opt_outs", prep, endpoint_online=offline, present=no_consent)
    obs.metrics["controllable_endpoints"] = 0
    return obs


def _check_opt_outs(obs: CaseObservation) -> list[str]:
    failures = _base_failures(obs)
    if obs.metrics["n_load_actions"]:
        failures.append("planned a load action with every endpoint offline or non-consenting")
    if obs.mode != "escalate":
        failures.append(f"expected escalate, observed {obs.mode}")
    if "INSUFFICIENT_FLEX" not in obs.metrics["escalation_codes"]:
        failures.append("missing INSUFFICIENT_FLEX escalation")
    return failures


# --------------------------------------------------------------------------- optimiser failures


def _optimiser_timeout() -> CaseObservation:
    """Closed-loop run with every planning step timing out (runner injection)."""
    spec, _, _ = resolve("scenarios/smoke.yaml")
    spec["name"] = "breakit_optimiser_timeout"
    spec["days"] = {"synthetic": {"tmax": 44, "tmin": 36, "n": 1}}
    spec["controller"] = {"name": "dt_guardian"}
    spec["forecaster"] = {"name": "persistence", "params": {"spread_frac": 0.1}}
    spec["bess_kwh"] = 0
    spec["ambient_forecast"] = {"bias_c": 0, "sd_c": 0}
    spec["events"] = {
        "overrides": {"disable": ["outages", "comms", "meter"]}  # timeouts stay enabled
    }
    spec["overrides"] = {"events.optimiser_timeout_prob": 1.0}
    result = run_scenario(spec, write=False)
    statuses = sorted(set(result.timeseries.solver_status))
    events = [(event.t, event.type, event.payload) for event in result.events]
    fallback_events = [
        event for event in events if event[1] == "ESCALATION" and event[2].get("code") == "OPTIMISER_FALLBACK"
    ]
    insufficient = [
        event for event in events if event[1] == "ESCALATION" and event[2].get("code") == "INSUFFICIENT_FLEX"
    ]
    action_events = [payload for _, kind, payload in events if kind == "ACTION"]
    bad_tiers = [payload for payload in action_events if payload.get("tier") in {"T0", "T1"}]
    metrics = {
        "solver_statuses": statuses,
        "fallback_steps": int(result.timeseries.solver_status.isin(["fallback_greedy", "hold_last"]).sum()),
        "n_steps": int(len(result.timeseries)),
        "optimiser_fallback_events": len(fallback_events),
        "insufficient_flex_events": len(insufficient),
        "observable_fallback_events": sum(1 for _, kind, payload in events if kind == "OPTIMISER_FALLBACK"),
        "action_events": len(action_events),
        "actions_with_t0_t1": len(bad_tiers),
        "max_hot_spot_c": float(result.timeseries.hot_spot_c.max()),
        "peak_kva": float(result.timeseries.dt_kva.max()),
    }
    mode = "fallback_greedy" if statuses == ["fallback_greedy"] else "mixed"
    return CaseObservation("optimiser_timeout", mode, metrics, {"events": len(events)})


def _check_optimiser_timeout(obs: CaseObservation) -> list[str]:
    failures = []
    if obs.mode != "fallback_greedy":
        failures.append(f"expected every step in fallback_greedy, observed {obs.metrics['solver_statuses']}")
    if obs.metrics["fallback_steps"] != obs.metrics["n_steps"]:
        failures.append("not every step used the fallback path")
    if obs.metrics["optimiser_fallback_events"] == 0:
        failures.append("fallback was not logged as OPTIMISER_FALLBACK")
    if obs.metrics["actions_with_t0_t1"]:
        failures.append("fallback plan targeted a T0/T1 load")
    if obs.metrics["action_events"] == 0:
        failures.append("fallback issued no actions at all")
    return failures


def _solver_timeout() -> CaseObservation:
    prep = _prepare(
        tmax=44,
        tmin=36,
        plan_time="22:45",
        scale=1.5,
        participation_pct=0.0,
        solver_timeout_s=1e-6,
    )
    return _plan_observation("solver_timeout", prep)


def _check_solver_timeout(obs: CaseObservation) -> list[str]:
    failures = _base_failures(obs)
    if obs.mode != "fallback_greedy":
        failures.append(f"expected fallback_greedy, observed {obs.mode}")
    if "OPTIMISER_FALLBACK" not in obs.metrics["escalation_codes"]:
        failures.append("missing OPTIMISER_FALLBACK escalation")
    if obs.metrics["n_load_actions"] == 0:
        failures.append("greedy fallback issued no load action under a 1.5 pu overload")
    return failures


def _infeasible_requirements() -> CaseObservation:
    prep = _prepare(tmax=44, tmin=36, plan_time="22:45", ev_need_kwh=100.0, participation_pct=0.0)
    obs = _plan_observation("infeasible_requirements", prep)
    return obs


def _check_infeasible_requirements(obs: CaseObservation) -> list[str]:
    failures = _base_failures(obs)
    if obs.mode != "escalate":
        failures.append(f"expected escalate, observed {obs.mode}")
    if "INSUFFICIENT_FLEX" not in obs.metrics["escalation_codes"]:
        failures.append("missing INSUFFICIENT_FLEX escalation")
    if not obs.metrics["deficit"]:
        failures.append("solver did not report an unmet requirement")
    return failures


def _second_level_fallback() -> CaseObservation:
    prep = _prepare(
        tmax=44,
        tmin=36,
        plan_time="04:00",
        scale=0.5,
        participation_pct=0.0,
        solver_timeout_s=1e-6,
    )
    with patch("dtg.dispatch.failsafe.greedy", side_effect=RuntimeError("greedy unavailable")):
        obs = _plan_observation("second_level_fallback", prep)
    dev = obs.details
    direct_kw = 0.0
    for action in dev["actions"]:
        if action["direct"] and action["load_id"] != "BESS":
            direct_kw += action["kw"]
    obs.metrics["direct_cap_kw"] = direct_kw
    return obs


def _check_second_level_fallback(obs: CaseObservation) -> list[str]:
    failures = _base_failures(obs)
    if obs.mode != "hold_last":
        failures.append(f"expected hold_last, observed {obs.mode}")
    if "OPTIMISER_FALLBACK" not in obs.metrics["escalation_codes"]:
        failures.append("missing OPTIMISER_FALLBACK escalation")
    if obs.metrics["direct_cap_kw"] > obs.metrics["direct_cap_available_kw"] + 1e-6:
        failures.append("hold-last direct-load setpoints exceeded the conservative 0.9 pu cap")
    if obs.metrics["n_load_actions"] == 0:
        failures.append("hold-last issued no direct-load hold actions")
    return failures


# --------------------------------------------------------------------------- battery limits


def _outage_run(
    *,
    bess_kwh: float,
    soc_init: float | None,
    outage: tuple[str, str] = ("20:00", "24:00"),
) -> Any:
    spec, _, _ = resolve("scenarios/smoke.yaml")
    spec["name"] = "breakit_battery"
    spec["days"] = {"synthetic": {"tmax": 44, "tmin": 36, "n": 1}}
    spec["controller"] = {"name": "no_control"}
    spec["forecaster"] = {"name": "persistence", "params": {"spread_frac": 0.1}}
    spec["bess_kwh"] = bess_kwh
    spec["events"] = {
        "overrides": {"outages_local": [list(outage)], "disable": ["comms", "meter", "timeouts"]}
    }
    if soc_init is not None:
        spec["overrides"] = {"bess.soc_init": soc_init}
    return run_scenario(spec, write=False)


def _battery_absent_outage() -> CaseObservation:
    result = _outage_run(bess_kwh=0, soc_init=None)
    cut = result.timeseries.loc[~result.timeseries.supply_available]
    metrics = {
        "outage_steps": int(len(cut)),
        "critical_served_kw": float(cut.critical_served_kw.sum()),
        "critical_unserved_kw": float(cut.critical_unserved_kw.sum()),
        "critical_unserved_kwh": float(cut.critical_unserved_kw.sum() * 0.25),
        "has_battery": bool(cut.bess_soc.notna().any()),
        "max_critical_unserved_kw": float(cut.critical_unserved_kw.max()),
    }
    return CaseObservation("battery_absent_outage", "unserved", metrics, {})


def _check_battery_absent_outage(obs: CaseObservation) -> list[str]:
    failures = []
    if obs.metrics["outage_steps"] == 0:
        failures.append("no outage steps in the run")
    if obs.metrics["has_battery"]:
        failures.append("battery state present with bess_kwh=0")
    if obs.metrics["critical_served_kw"] != 0.0:
        failures.append("critical bus served without a battery")
    if obs.metrics["max_critical_unserved_kw"] <= 0.0:
        failures.append("critical demand not reported as unserved")
    return failures


def _battery_min_soc_outage() -> CaseObservation:
    result = _outage_run(bess_kwh=100, soc_init=0.10)
    cut = result.timeseries.loc[~result.timeseries.supply_available]
    soc = result.timeseries.bess_soc.dropna()
    _, cfg, _ = resolve(_spec(tmax=44, tmin=36, days=1, bess_kwh=100))
    soc_min = float(value(cfg, "bess.soc_min"))
    metrics = {
        "outage_steps": int(len(cut)),
        "soc_min_cfg": soc_min,
        "soc_min_observed": float(soc.min()),
        "soc_max_observed": float(soc.max()),
        "soc_bounds_ok": bool((soc >= soc_min - 1e-9).all()),
        "critical_served_kw": float(cut.critical_served_kw.sum()),
        "critical_unserved_kw": float(cut.critical_unserved_kw.sum()),
        "max_critical_unserved_kw": float(cut.critical_unserved_kw.max()),
        "max_bess_p_kw": float(result.timeseries.bess_p_kw.max()),
        "max_critical_demand_kw": float((cut.critical_served_kw + cut.critical_unserved_kw).max()),
        "max_bess_charge_kw": float((-result.timeseries.bess_p_kw).clip(lower=0).max()),
    }
    return CaseObservation("battery_min_soc_outage", "unserved", metrics, {})


def _check_battery_min_soc_outage(obs: CaseObservation) -> list[str]:
    failures = []
    if obs.metrics["outage_steps"] == 0:
        failures.append("no outage steps in the run")
    if not obs.metrics["soc_bounds_ok"]:
        failures.append("observed SoC left the configured bounds")
    if obs.metrics["critical_served_kw"] != 0.0:
        failures.append("battery invented energy at soc_min")
    if obs.metrics["max_critical_unserved_kw"] <= 0.0:
        failures.append("critical demand not reported as unserved")
    if obs.metrics["max_bess_p_kw"] > obs.metrics["max_critical_demand_kw"] + 1e-9:
        failures.append("battery discharged more than critical demand")
    return failures


def _battery_near_min_outage() -> CaseObservation:
    result = _outage_run(bess_kwh=100, soc_init=0.11)
    cut = result.timeseries.loc[~result.timeseries.supply_available]
    soc = result.timeseries.bess_soc.dropna()
    _, cfg, _ = resolve(_spec(tmax=44, tmin=36, days=1, bess_kwh=100))
    soc_min = float(value(cfg, "bess.soc_min"))
    metrics = {
        "outage_steps": int(len(cut)),
        "soc_min_cfg": soc_min,
        "soc_min_observed": float(soc.min()),
        "soc_bounds_ok": bool((soc >= soc_min - 1e-9).all()),
        "first_step_served_kw": float(cut.critical_served_kw.iloc[0]),
        "later_max_served_kw": float(cut.critical_served_kw.iloc[1:].max()),
        "max_critical_unserved_kw": float(cut.critical_unserved_kw.max()),
    }
    return CaseObservation("battery_near_min_outage", "unserved", metrics, {})


def _check_battery_near_min_outage(obs: CaseObservation) -> list[str]:
    failures = []
    if not obs.metrics["soc_bounds_ok"]:
        failures.append("observed SoC left the configured bounds")
    if obs.metrics["first_step_served_kw"] <= 0.0:
        failures.append("near-min battery served nothing on the first outage step")
    if obs.metrics["max_critical_unserved_kw"] <= 0.0:
        failures.append("critical demand not reported as unserved")
    return failures


def _battery_reserve_clipped() -> CaseObservation:
    spec, cfg, _ = resolve(_spec(tmax=44, tmin=36, days=1, bess_kwh=100))
    del spec
    bess = bess_from_config(cfg)
    index = pd.date_range("2025-05-15", periods=HORIZON_STEPS, freq=STEP, tz=TZ)
    forecast = QuantileForecast(
        index,
        {level: np.full(HORIZON_STEPS, 250.0) for level in (0.1, 0.5, 0.9)},
    )
    all_down = Signals(
        np.full(HORIZON_STEPS, 7.0),
        np.zeros(HORIZON_STEPS, dtype=bool),
        np.zeros(HORIZON_STEPS),
    )
    normal = reserve_soc(bess, forecast, all_down, cfg)
    extreme = dict(cfg)
    extreme["dispatch"] = dict(cfg["dispatch"])
    extreme["dispatch"]["reserve_base"] = {"value": 2.0}
    clipped = reserve_soc(bess, forecast, all_down, extreme)
    metrics = {
        "reserve_at_max_risk": float(normal),
        "reserve_bounds_ok": bool(bess.soc_min <= normal <= bess.soc_max),
        "reserve_extreme_clipped": float(clipped),
        "extreme_bounds_ok": bool(bess.soc_min <= clipped <= bess.soc_max),
        "no_battery_reserve": float(reserve_soc(None, forecast, all_down, cfg)),
    }
    return CaseObservation("battery_reserve_clipped", "normal", metrics, {})


def _check_battery_reserve_clipped(obs: CaseObservation) -> list[str]:
    failures = []
    if not obs.metrics["reserve_bounds_ok"]:
        failures.append("reserve outside battery SoC limits")
    if not obs.metrics["extreme_bounds_ok"]:
        failures.append("impossible reserve was not clipped to the battery limits")
    if obs.metrics["no_battery_reserve"] != 0.0:
        failures.append("reserve invented for a battery that is absent")
    return failures


# --------------------------------------------------------------------------- registry

CASES: tuple[Case, ...] = (
    Case(
        name="thermal_40c",
        family="thermal",
        stress="Design day 40/36 degC, evening peak, no battery",
        expected="normal: hot spot <= 120 degC, top oil <= 105 degC, current <= 1.5 pu",
        basis=(
            "technical-contract.md, Thermal operating criterion (normal cyclic loading); "
            "safety.md, remaining violations accepted only with INSUFFICIENT_FLEX"
        ),
        run=_thermal_40c,
        check=_check_thermal_normal,
    ),
    Case(
        name="thermal_44c",
        family="thermal",
        stress="Design day 44/36 degC, evening peak, no battery",
        expected="normal: hot spot <= 120 degC, top oil <= 105 degC, current <= 1.5 pu",
        basis=(
            "technical-contract.md, Thermal operating criterion (normal cyclic loading); "
            "safety.md, remaining violations accepted only with INSUFFICIENT_FLEX"
        ),
        run=_thermal_44c,
        check=_check_thermal_normal,
    ),
    Case(
        name="thermal_48c_scaled",
        family="thermal",
        stress="48/40 degC design days with household_scale 1.1; uncontrolled twin reaches about 165 degC",
        expected="normal or explicit INSUFFICIENT_FLEX escalation; never a silent violation",
        basis=(
            "technical-contract.md, Thermal operating criterion and Fail-safe behaviour; "
            "safety.md, the controller cannot guarantee thermal safety above capacity"
        ),
        run=_thermal_48c_scaled,
        check=_check_thermal_48c_scaled,
        slow=True,
    ),
    Case(
        name="ev_surge",
        family="demand_shock",
        stress="All 20 e-rickshaws present at full 6 kWh need and 1.5 kW charger at the 22:45 peak",
        expected=(
            "normal with a thermally verified plan, or an explicit INSUFFICIENT_FLEX escalation "
            "(ageing budget); EV setpoints stay valid and T0/T1 are never targeted"
        ),
        basis=(
            "technical-contract.md, Max curtailment: T3 shifted freely; EV departure energy must "
            "be met when physically feasible; thermal criterion includes the rolling 24 h ageing "
            "budget; remaining violations accepted only with an explicit escalation; safety.md, "
            "no action without consent"
        ),
        run=_ev_surge,
        check=_check_ev_surge,
        slow=True,
    ),
    Case(
        name="bad_ambient_forecast",
        family="demand_shock",
        stress="Ambient forecast 8 degC too cool; no PV-forecast error knob exists in the runner",
        expected="normal or escalate; optimistic headroom bounded; no predicted violation accepted silently",
        basis=(
            "technical-contract.md, Forecast target and uncertainty; safety.md, any predicted "
            "excess is escalated; the full planned profile is checked with the thermal model"
        ),
        run=_bad_forecast,
        check=_check_bad_forecast,
        slow=True,
    ),
    Case(
        name="deep_overload",
        family="demand_shock",
        stress="household_scale 1.5 with 20% opt-in; uncontrolled peak above 1.5 pu",
        expected="escalate with INSUFFICIENT_FLEX (reinforcement required)",
        basis=(
            "technical-contract.md, Fail-safe behaviour: insufficient flexibility escalation; "
            "safety.md, remaining violations accepted only with an explicit escalation"
        ),
        run=_deep_overload,
        check=_check_deep_overload,
        slow=True,
    ),
    Case(
        name="opt_outs",
        family="demand_shock",
        stress="All controllable endpoints offline and non-consenting at the evening peak",
        expected="escalate; no load action without an online consenting endpoint",
        basis=(
            "technical-contract.md, What it does NOT control: anything without consent; "
            "safety.md, non-consenting and offline endpoints never become decision variables"
        ),
        run=_opt_outs,
        check=_check_opt_outs,
    ),
    Case(
        name="optimiser_timeout",
        family="optimiser_failure",
        stress="Runner-injected optimiser timeout at every planning step (single day)",
        expected="fallback_greedy at every step, OPTIMISER_FALLBACK logged, no T0/T1 actions",
        basis=(
            "technical-contract.md, Fail-safe behaviour: optimiser fail/timeout -> greedy priority "
            "heuristic, all fallbacks logged; safety.md, both fallback levels log OPTIMISER_FALLBACK"
        ),
        run=_optimiser_timeout,
        check=_check_optimiser_timeout,
        slow=True,
    ),
    Case(
        name="solver_timeout",
        family="optimiser_failure",
        stress="Solver time limit 1e-6 s (HiGHS cannot return an optimal plan)",
        expected="fallback_greedy with OPTIMISER_FALLBACK and a valid plan",
        basis=(
            "technical-contract.md, Fail-safe behaviour: optimiser fail/timeout (5 s) -> greedy "
            "priority heuristic; safety.md, both fallback levels log OPTIMISER_FALLBACK"
        ),
        run=_solver_timeout,
        check=_check_solver_timeout,
    ),
    Case(
        name="infeasible_requirements",
        family="optimiser_failure",
        stress="EV daily need 100 kWh against the 6 kWh usable battery capacity",
        expected="escalate with an explicit unmet-energy deficit; never silently reduced",
        basis=(
            "safety.md, missing energy is explicit high-penalty slack and is escalated, never "
            "silently called met; EV delivery capped at ev_yard.battery_usable_kwh"
        ),
        run=_infeasible_requirements,
        check=_check_infeasible_requirements,
    ),
    Case(
        name="second_level_fallback",
        family="optimiser_failure",
        stress="Solver timeout and greedy failure at 04:00; hold-last direct-load cap path",
        expected="hold_last with OPTIMISER_FALLBACK and the 0.9 pu direct-load cap",
        basis=(
            "technical-contract.md, Fail-safe behaviour: if the heuristic fails, hold the last "
            "safe plan and cap direct loads at 0.9 pu; safety.md, degraded mode is logged"
        ),
        run=_second_level_fallback,
        check=_check_second_level_fallback,
    ),
    Case(
        name="battery_absent_outage",
        family="battery_limit",
        stress="20:00-24:00 outage with bess_kwh=0",
        expected="unserved critical bus; no invented battery state",
        basis=(
            "technical-contract.md, Battery topology (critical bus); safety.md, with no battery all "
            "critical demand is unserved; outage voids network control"
        ),
        run=_battery_absent_outage,
        check=_check_battery_absent_outage,
    ),
    Case(
        name="battery_min_soc_outage",
        family="battery_limit",
        stress="20:00-24:00 outage at soc_min=0.10",
        expected="battery cannot invent energy; SoC stays at/above the minimum; critical bus unserved",
        basis=(
            "technical-contract.md, Safety constraints: SoC limits; safety.md, the reserve "
            "constraint never invents stored energy, and the reserve is bounded by SoC limits"
        ),
        run=_battery_min_soc_outage,
        check=_check_battery_min_soc_outage,
    ),
    Case(
        name="battery_near_min_outage",
        family="battery_limit",
        stress="20:00-24:00 outage at SoC 0.11 (one step of energy above the minimum)",
        expected="serve briefly, then unserved; SoC never below the minimum",
        basis=(
            "technical-contract.md, Safety constraints: SoC limits; safety.md, a depleted battery "
            "may remain below the reserve target and never invents stored energy"
        ),
        run=_battery_near_min_outage,
        check=_check_battery_near_min_outage,
    ),
    Case(
        name="battery_reserve_clipped",
        family="battery_limit",
        stress="Reserve policy asked for 2.0 SoC (impossible) with every supply step down",
        expected="reserve clipped into [soc_min, soc_max]; zero without a battery",
        basis=(
            "technical-contract.md, Safety constraints: SoC limits; safety.md, risk/interval-width "
            "reserve is bounded by configured SoC limits"
        ),
        run=_battery_reserve_clipped,
        check=_check_battery_reserve_clipped,
    ),
)

CASES_BY_NAME: dict[str, Case] = {case.name: case for case in CASES}


def run_case(case: str | Case) -> Result:
    """Run one case and return its observation plus any failed documented expectation."""
    resolved = CASES_BY_NAME[case] if isinstance(case, str) else case
    observation = resolved.run()
    return Result(resolved, observation, resolved.check(observation))


def run_cases(*, slow: bool = True) -> list[Result]:
    """Run every registered case (``slow=False`` skips cases marked slow)."""
    return [run_case(case) for case in CASES if slow or not case.slow]
