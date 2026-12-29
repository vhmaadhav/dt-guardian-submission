"""Reproducible closed-loop runs. Loads and forecast errors are SYNTHETIC.

Disjoint design days are independent thermal blocks. Forecast tails repeat the last
available day; persistence has the existing first-day cold-start convention.

The loop is a stepwise core, so the RL environment (:mod:`dtg.rl.env`) runs the same plant, thermal model,
events and logging as the headline runs:

* :class:`ScenarioRun` builds everything for one scenario: weather, loads, plant, events, forecaster,
  thermal parameters and, unless the control is external, the registry controller.
* :meth:`ScenarioRun.begin_step` computes what the controller sees at step ``i`` (:class:`StepContext`).
* :meth:`ScenarioRun.plan_with` asks a controller for a plan, with the injected-timeout fallback.
* :meth:`ScenarioRun.apply` checks the plan, advances the plant and thermal state, and logs the step.
* :meth:`ScenarioRun.finish` builds the timeseries, summary, manifest and load tables.

:func:`run_scenario` is that loop driven by the scenario's controller. The heat-alert, LV feeder proxy,
binding-constraint and escalation-basis behaviour of the merged runner is carried in the stepwise core; the
regression tests (``tests/simulator/test_base_regression.py``, ``tests/simulator/test_run_regression.py``)
pin its outputs.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import platform
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from dtg.config import load_assumptions, repo_root, value
from dtg.dispatch.assets import ControlLevel, FlexLoad
from dtg.dispatch.baselines import NoControl
from dtg.dispatch.registry import build_controller, resolve_controller
from dtg.dispatch.types import Action, Observation, Plan, Signals, check_actions
from dtg.forecasting.base import QuantileForecast
from dtg.forecasting.naive import OracleForecaster, PersistenceForecaster
from dtg.schema import STEP, TIMESERIES_COLUMNS, TZ, validate_timeseries
from dtg.simulator import weather
from dtg.simulator.events import Event, write_jsonl
from dtg.simulator.heat_alert import parse_heat_alert
from dtg.simulator.import_limit import PumpBudget
from dtg.simulator.loads import LoadSet, generate_loads, net_kva
from dtg.simulator.network import (
    FEEDERS,
    VoltageModel,
    ageing_reference_c,
    bess_feeder_shares,
    binding_label,
    feeder_flows,
    feeder_pv_shares,
    kva_at_hot_spot,
    kva_at_top_oil,
    load_feeder_shares,
    normalised_slacks,
)
from dtg.simulator.outages import EventSchedule, apply_meter_faults, generate_events
from dtg.simulator.plant import EV_LOAD_CLASS, Plant, StepResult, bess_from_config
from dtg.simulator.renewable import pv_kw, tod_price
from dtg.simulator.session_metrics import ev_summary
from dtg.simulator.water import WaterState, service_config
from dtg.thermal.headroom import headroom
from dtg.thermal.model import ThermalCriterion, ThermalParams, relative_ageing, steady_state, step

LOAD_TABLES = ("loads_meta", "curtailment_by_load", "pump_run_by_day")
STEPS_PER_HORIZON = 96  # dispatch horizon in steps (24 h)
# Fixed threshold of the named summary metric ``hours_above_120c``. Deliberately not the configurable
# hot-spot criterion: the metric name promises 120 degC, so results stay comparable across criteria.
HOURS_ABOVE_THRESHOLD_C = 120.0


@dataclass
class RunResult:
    timeseries: pd.DataFrame
    events: list[Event]
    manifest: dict
    summary: dict
    out_path: Path | None
    # Per-load tables written beside timeseries.csv (see LOAD_TABLES); always present for a fresh run.
    load_tables: dict[str, pd.DataFrame] = field(default_factory=dict)


@dataclass(frozen=True)
class StepContext:
    """What the controller (or the RL policy) sees at the start of step ``i``."""

    i: int
    t: pd.Timestamp
    block: bool  # first step of a thermal block (start of a disjoint design day)
    obs: Observation
    forecast: QuantileForecast
    headroom_kva: np.ndarray  # largest load per future step (kVA); NaN when headroom is not computed
    present: dict[str, FlexLoad]
    signals: Signals
    ambient_fc_c: np.ndarray  # forecast ambient over the horizon (degC)
    supply: bool
    pv_kw: float


@dataclass(frozen=True)
class StepRecord:
    """What one applied step produced: the plant result, the logged row and the applied plan."""

    t: pd.Timestamp
    result: StepResult
    row: dict
    plan: Plan
    kva: float  # realised DT apparent power, PV netted (kVA)


def action_payload(action: Action, realised_kw: float) -> dict:
    """JSON-native ACTION event payload for one applied action.

    ``tier`` (for example ``"T2"``) is structured so metrics never parse the free-text ``why``. Logs
    written before this field existed have no ``tier``; readers fall back to ``loads_meta``.
    """
    return {
        "load_id": action.load_id,
        "kind": action.kind.value,
        "kw": action.kw,
        "tier": action.why.tier.name,
        "why": action.why.sentence(),
        "realised_kw": realised_kw,
    }


def resolve(spec):
    """Deep-copy config; overrides change existing value leaves only."""
    if isinstance(spec, (str, Path)):
        spec = yaml.safe_load(Path(spec).read_text())
    spec = copy.deepcopy(spec)
    cfg = load_assumptions()
    overrides = dict(spec.get("overrides", {}))
    for key, item in spec.get("loads", {}).items():
        if key not in ("base_source", "real_fleet_profiles", "real_fleet_member"):
            raise ValueError(f"unsupported scenario loads option {key!r}")
        overrides[f"loads.{key}"] = item
    for key, path in (
        ("bess_kwh", "bess.energy_kwh"),
        ("bess_topology", "bess.topology"),
        ("thermal_profile", "transformer.thermal_profile"),
    ):
        if key in spec:
            overrides[path] = spec[key]
    for path, val in overrides.items():
        value(cfg, path)  # reject new paths and non-leaves
        node = cfg
        for part in path.split("."):
            node = node[part]
        node["value"] = val
    return spec, cfg, overrides


def scenario_weather(spec, cfg):
    days = spec["days"]
    seed = spec.get("seed", 20261207)
    if "synthetic" in days:
        d = days["synthetic"]
        parts = [
            weather.synthetic_day(
                d["tmax"],
                d["tmin"],
                seed + i,
                day=str(pd.Timestamp("2025-05-15") + pd.Timedelta(days=i)),
                cfg=cfg,
            )
            for i in range(d.get("n", 1))
        ]
        ambient = pd.concat(parts)
        # Explicit synthetic clear-sky proxy, from committed weather at the same clock times.
        reference = weather.to_15min(weather.load_weather()).iloc[:96]
        radiation = np.tile(reference.shortwave_wm2.to_numpy(), len(parts))
        return pd.DataFrame({"temperature_c": ambient, "shortwave_wm2": radiation})
    data = weather.to_15min(weather.load_weather())
    if "pick" in days:
        return weather.pick_days(data, days["pick"], days.get("n", 1), seed, cfg)
    start, end = pd.Timestamp(days["start"], tz=TZ), pd.Timestamp(days["end"], tz=TZ)
    selected = data.loc[(data.index >= start) & (data.index < end)]
    if len(selected) != int((end - start) / STEP):
        raise ValueError("weather does not cover requested dates")
    return selected


def horizon(series, index):
    """Use aligned values, then preceding same-clock day, then last known value."""
    out = series.reindex(index)
    for lag in (1, 2):
        previous = series.reindex(index - pd.Timedelta(days=lag)).to_numpy()
        out = out.fillna(pd.Series(previous, index=index))
    return out.fillna(float(series.iloc[-1])).to_numpy()


def git_metadata():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo_root(), text=True).strip()

    return {"git_sha": git("rev-parse", "HEAD"), "git_dirty": bool(git("status", "--porcelain"))}


class ScenarioRun:
    """One scenario, advanced one 15-minute step at a time. See the module docstring for the call order.

    ``external_control`` runs without a registry controller: the caller supplies every plan (the RL
    environment does this). ``headroom`` forces the thermal headroom on or off; by default it follows the
    controller (``needs_headroom``), and external control computes it. ``controller_builder`` replaces the
    registry lookup: it is called with the keyword arguments of :func:`build_controller` (minus the name).

    Scenario key ``import_limit_kva`` enables the common pump interlock. A number sets a fixed
    upstream allowance. Explicit null checks only thermal capacity. Omitting the key preserves
    historical behaviour, including the original output schema.
    """

    def __init__(
        self,
        spec: dict | str | Path,
        *,
        external_control: bool = False,
        headroom: bool | None = None,
        controller_builder: Callable[..., Any] | None = None,
        hide_future_outages: bool = False,
        reserve_floor_fn: Callable[[pd.Timestamp, pd.DatetimeIndex], np.ndarray] | None = None,
        reserve_shortfall_penalty: float | None = None,
        weather_override: pd.DataFrame | None = None,
        loads_transform: Callable[[LoadSet], LoadSet] | None = None,
        forecaster_override: Any | None = None,
    ) -> None:
        self.started = time.perf_counter()
        self.hide_future_outages = hide_future_outages
        self.reserve_floor_fn = reserve_floor_fn
        self.reserve_shortfall_penalty = reserve_shortfall_penalty
        spec, cfg, overrides = resolve(spec)
        self.spec, self.cfg, self.overrides = spec, cfg, overrides
        self.enforce_pump_limits = "import_limit_kva" in spec
        self.import_limit_kva = spec.get("import_limit_kva")
        if self.import_limit_kva is not None:
            self.import_limit_kva = float(self.import_limit_kva)
            if not math.isfinite(self.import_limit_kva) or self.import_limit_kva < 0:
                raise ValueError("import_limit_kva must be finite and non-negative or null")
        self.seed = spec.get("seed", 20261207)
        self.alert = parse_heat_alert(spec)
        met = scenario_weather(spec, cfg) if weather_override is None else weather_override
        if met.empty:
            raise ValueError("empty scenario")
        index = met.index
        self.index = index
        self.n_steps = len(index)
        self.ambient = met.temperature_c
        self.pv = pv_kw(met.shortwave_wm2, None, self.ambient, cfg=cfg)
        loads = generate_loads(
            index, self.ambient, cfg, self.seed, spec.get("variant", "DT-REF"), heat_alert=self.alert
        )
        if loads_transform is not None:
            loads = loads_transform(loads)
        self.loads: LoadSet = loads
        self.alert_steps = self.alert.mask(index) if self.alert is not None else None
        self.vulnerable_ids = [f.id for f in loads.flex_loads if f.vulnerable]
        self.bau = net_kva(loads, self.pv)
        totals = loads.totals()
        self.bau_dt_p = totals.dt_p_kw  # uncontrolled DT active power before PV (kW), per step
        self.plant = Plant(loads, bess_from_config(cfg))
        self.flex = {f.id: f for f in loads.flex_loads}
        schedule: EventSchedule = generate_events(
            index, cfg, self.seed, list(self.flex), spec.get("events", {}).get("overrides")
        )
        self.schedule = schedule
        self.supply = schedule.supply_available(index)
        af = spec.get("ambient_forecast", {})
        self.ambient_fc = weather.ambient_forecast(
            self.ambient, af.get("bias_c", 0), af.get("sd_c"), self.seed, cfg=cfg
        )
        controller_spec = spec.get("controller", {"name": "no_control"})
        entry = resolve_controller(controller_spec["name"])
        fc_spec = spec.get("forecaster", {"name": entry.forecaster or "persistence"})
        if entry.forecaster is not None and fc_spec["name"] != entry.forecaster:
            raise ValueError(
                f"controller {entry.name!r} runs with forecaster {entry.forecaster!r}, "
                f"got {fc_spec['name']!r}"
            )
        # Fill forecast context across gaps and beyond the run for the existing forecaster API.
        extended_index = pd.date_range(index[0], index[-1] + pd.Timedelta(days=1), freq=STEP)
        extended = pd.Series(horizon(self.bau, extended_index), index=extended_index)
        factories = {"oracle": OracleForecaster, "persistence": PersistenceForecaster}
        if forecaster_override is not None:
            forecaster = forecaster_override
        elif fc_spec["name"] == "quantile_gbm":
            from dtg.forecasting.evaluation import fitted_before

            fit_before = fc_spec.get("params", {}).get("fit_before")
            forecaster = (
                fitted_before(index[0], cfg)
                if fit_before is None
                else fitted_before(index[0], cfg, fit_before=fit_before)
            )
            runner_history = pd.DataFrame(
                {"kva": extended, "ambient_c": horizon(self.ambient, extended_index)}
            )
            prior = forecaster.history.loc[forecaster.history.index < index[0], ["kva", "ambient_c"]]
            forecaster.history = pd.concat([prior, runner_history])
        elif fc_spec["name"] not in factories:
            raise ValueError(f"unknown forecaster {fc_spec['name']}")
        else:
            forecaster = factories[fc_spec["name"]](extended, **fc_spec.get("params", {}))
        self.forecaster = forecaster
        self.fc_name = fc_spec["name"]
        self.params = ThermalParams.from_config(cfg)
        self.criterion = ThermalCriterion.from_config(cfg, spec.get("criterion_mode", "normal"))
        self.controller_label = controller_spec["name"]
        self.controller_params = {**entry.params, **(controller_spec.get("params") or {})}
        # LV feeder proxy and binding-constraint inputs (#96). Feeder shares come from the BAU loads.
        self.vmodel = VoltageModel.from_config(cfg)
        self.feeder_of = loads.meta.set_index("id")["feeder"]
        self.pv_share = feeder_pv_shares(cfg)
        self.load_shares = load_feeder_shares(loads, index)
        self.bess_shares = bess_feeder_shares(
            self.plant.bess.topology if self.plant.bess else "critical_bus", self.load_shares
        )
        self.binding_tol = float(value(cfg, "dispatch.binding_tolerance"))
        self.reverse_k = float(value(cfg, "dispatch.reverse_flow_k"))
        self.ageing_ref = ageing_reference_c(self.params)
        self.alert_event_day = None
        builder_kwargs = {
            "cfg": cfg,
            "plant": self.plant,
            "loadset": loads,
            "thermal": self.params,
            "criterion": self.criterion,
            "ambient_fc": self.ambient_fc,
        }
        if external_control:
            self.controller = None
            self.controller_name = "external"
        elif controller_builder is not None:
            self.controller = controller_builder(**builder_kwargs)
            self.controller_name = self.controller.name
        else:
            self.controller = build_controller(
                controller_spec["name"], controller_spec.get("params") or {}, **builder_kwargs
            )
            self.controller_name = self.controller.name
        if headroom is not None:
            self.needs_headroom = bool(headroom)
        elif self.controller is None:
            self.needs_headroom = False
        else:
            self.needs_headroom = bool(getattr(self.controller, "needs_headroom", True))
        # The headroom is built on the controller's quantile, so the ablation applies end to end.
        self.headroom_quantile = (
            float(getattr(self.controller, "headroom_quantile", 0.9)) if self.needs_headroom else None
        )

        self.events = schedule.to_events()
        self.last_good = np.array([totals.dt_p_kw.iloc[0] - self.pv.iloc[0], totals.dt_q_kvar.iloc[0]])
        self.previous_actual = self.last_good.copy()
        self.meter_factor = apply_meter_faults(pd.Series(1.0, index=index), schedule, self.seed).to_numpy()
        self.every = int(spec.get("headroom_every_steps", 4))
        if self.every < 1:
            raise ValueError("headroom_every_steps must be positive")
        self.hr = np.full(STEPS_PER_HORIZON, np.nan)
        self.state = None
        self.lol_offset = 0.0
        self.missing_before = False
        self.rows: list[dict] = []
        # Per-load bookkeeping for the always-written load tables (metrics read these; no other effect).
        self.ev_ids = loads.meta.loc[loads.meta.load_class == EV_LOAD_CLASS, "id"].tolist()
        self.pump_ids = [
            f.id
            for f in loads.flex_loads
            if f.load_class != EV_LOAD_CLASS and f.control is ControlLevel.DIRECT
        ]
        self.circuit_ids = [f.id for f in loads.flex_loads if f.control is ControlLevel.OPT_IN]
        self.circuit_min = dict.fromkeys(self.circuit_ids, 0.0)
        self.circuit_kwh = dict.fromkeys(self.circuit_ids, 0.0)
        self.circuit_day_min: dict[tuple[str, object], float] = {}
        self.circuit_max_run = dict.fromkeys(self.circuit_ids, 0.0)
        self.pump_day_h: dict[tuple[str, object], float] = {}
        self.step_h = float(STEP / pd.Timedelta(hours=1))
        self.step_min = float(STEP / pd.Timedelta(minutes=1))
        self.spec_overrides = overrides
        self.water = None
        self.water_log = []
        if "water_profile" in spec:
            self.water_config = service_config()
            if len(self.pump_ids) != 4 or spec["water_profile"] not in self.water_config["profiles"]:
                raise ValueError("water_profile requires a declared capacity and four pumps")
            if not (index.to_series().diff().dropna() == STEP).all():
                raise ValueError("water service requires contiguous intervals")
            self.water = WaterState(self.water_config["profiles"][spec["water_profile"]], self.water_config)

    # ------------------------------------------------------------------ stepwise core

    def begin_step(self, i: int) -> StepContext:
        """Compute what the controller sees at step ``i``. Call once per step, in order, before its plan."""
        t = self.index[i]
        index = self.index
        block = i == 0 or t - index[i - 1] != STEP
        if block:
            if self.state is not None:
                self.lol_offset += self.state.loss_of_life_h
            self.state = steady_state(
                float(self.bau.iloc[i]) if self.supply.iloc[i] else 0.0,
                float(self.ambient.iloc[i]),
                self.params,
            )
            self.events.append(
                Event(t, "BLOCK_START", {"thermal_initialisation": "steady_state", "synthetic_loads": True})
            )
        missing = bool(np.isnan(self.meter_factor[i]))
        if missing and not self.missing_before:
            self.events.append(Event(t, "METER_FAULT", {"handling": "hold last good P/Q"}))
        if self.alert_steps is not None and self.alert_steps[i] and self.alert_event_day != t.date():
            self.alert_event_day = t.date()
            self.events.append(
                Event(
                    t,
                    "HEAT_ALERT",
                    {
                        "level": self.alert.level_for(t.date()),
                        "source": self.alert.source,
                        "dates": [day.isoformat() for day in self.alert.dates],
                        "headroom_factor": float(value(self.cfg, "heat_resilience.headroom_factor")),
                        "bess_reserve_extra": float(value(self.cfg, "heat_resilience.bess_reserve_extra")),
                        "cooling_centre_kw": float(value(self.cfg, "heat_resilience.cooling_centre_kw")),
                        "vulnerable_circuits_n": len(self.vulnerable_ids),
                    },
                )
            )
        if not missing:
            self.last_good = self.previous_actual * self.meter_factor[i]
        self.missing_before = missing
        features = pd.DataFrame()
        if self.fc_name == "quantile_gbm":
            future_index = pd.date_range(t, periods=STEPS_PER_HORIZON, freq=STEP)
            features = pd.DataFrame(
                {
                    "ambient_fc_c": horizon(self.ambient_fc, future_index),
                    "pv_fc_kw": horizon(self.pv, future_index),
                    "ev_request_count": 0.0,
                },
                index=future_index,
            )
            for f in self.flex.values():
                if f.load_class == "ev_charger":
                    features["ev_request_count"] += (future_index >= f.earliest) & (future_index < f.deadline)
        forecast = self.forecaster.predict(t, STEPS_PER_HORIZON, features)
        fi = forecast.index
        amb = horizon(self.ambient_fc, fi)
        if self.needs_headroom:
            if block or i % self.every == 0:
                self.hr = headroom(
                    self.state,
                    amb,
                    self.params,
                    self.criterion,
                    STEPS_PER_HORIZON,
                    forecast.at(self.headroom_quantile),
                    hold_steps=int(value(self.cfg, "dispatch.headroom_hold_steps")),
                )
            else:
                self.hr = np.r_[self.hr[1:], self.hr[-1]]
        present = {
            k: f
            for k, f in self.flex.items()
            if f.load_class != EV_LOAD_CLASS
            or (
                f.deadline > t
                and (
                    f.earliest < fi[-1] + STEP
                    or any(a < fi[-1] + STEP and b > t for a, b in f.presence_windows)
                )
            )
        }
        obs = Observation(
            t,
            math.hypot(*self.last_good),
            float(self.ambient.iloc[i]),
            self.state,
            None if self.plant.bess is None else self.plant.bess.soc,
            self.schedule.endpoint_online(t, self.flex),
        )
        supply_h = self.schedule.supply_available(fi).to_numpy().copy()
        if self.hide_future_outages and self.controller_label != "oracle":
            supply_h[1:] = True
        r_floor = None if self.reserve_floor_fn is None else self.reserve_floor_fn(t, fi)
        signals = Signals(
            tod_price(fi, self.cfg).to_numpy(),
            supply_h,
            horizon(self.pv, fi),
            heat_alert=None if self.alert is None else self.alert.mask(fi),
            reserve_soc_floor=r_floor,
            reserve_shortfall_penalty=self.reserve_shortfall_penalty,
            import_limit_kva=self.import_limit_kva,
        )
        return StepContext(
            i=i,
            t=t,
            block=block,
            obs=obs,
            forecast=forecast,
            headroom_kva=self.hr,
            present=present,
            signals=signals,
            ambient_fc_c=amb,
            supply=bool(self.supply.iloc[i]),
            pv_kw=float(self.pv.iloc[i]),
        )

    def plan_with(self, controller, ctx: StepContext) -> Plan:
        """Ask ``controller`` for the plan at ``ctx``, with the injected optimiser-timeout fallback."""
        t = ctx.t
        timeout = t in self.schedule.optimiser_timeouts
        if timeout:
            self.events.append(
                Event(
                    t,
                    "OPTIMISER_FALLBACK",
                    {
                        "injected": True,
                        "controller": controller.name,
                        "ignored": not getattr(controller, "uses_optimiser", False),
                    },
                )
            )
        try:
            if timeout and getattr(controller, "uses_optimiser", False):
                raise TimeoutError("injected optimiser timeout")
            return controller.plan(ctx.obs, ctx.forecast, ctx.headroom_kva, ctx.present, ctx.signals)
        except TimeoutError as exc:
            if hasattr(controller, "fallback"):
                return controller.fallback(
                    ctx.obs, ctx.forecast, ctx.headroom_kva, ctx.present, ctx.signals, str(exc)
                )
            plan = NoControl().plan(ctx.obs, ctx.forecast, ctx.headroom_kva, ctx.present, ctx.signals)
            self.events.append(Event(t, "OPTIMISER_FALLBACK", {"reason": str(exc)}))
            return plan

    def apply(self, ctx: StepContext, plan: Plan) -> StepRecord:
        """Check and apply ``plan`` at step ``ctx.i``, advance the thermal state and log the step."""
        t, i = ctx.t, ctx.i
        hr = ctx.headroom_kva
        check_actions(plan.actions, self.flex)
        applied = getattr(self.controller, "applied_headroom_kva", None)
        headroom_now = (
            float(applied[0])
            if applied is not None and len(applied) and np.isfinite(applied[0])
            else float(hr[0])
        )
        budget = None
        if self.enforce_pump_limits and ctx.supply:
            # A common physical check, independent of any controller's cached forecast horizon.
            thermal = headroom(
                self.state,
                np.array([self.ambient.iloc[i]]),
                self.params,
                self.criterion,
                horizon_steps=1,
                base_kva=np.zeros(1),
                hold_steps=int(value(self.cfg, "dispatch.headroom_hold_steps")),
            )
            budget = PumpBudget(
                math.inf if self.import_limit_kva is None else self.import_limit_kva,
                float(thermal[0]),
                frozenset(k for k, online in ctx.obs.endpoint_online.items() if not online),
            )
        result = self.plant.step(t, plan.actions, ctx.supply, pv_kw=ctx.pv_kw, pump_budget=budget)
        if budget is not None:
            limits = {"import_limit_kva": self.import_limit_kva, "thermal_limit_kva": budget.thermal_kva}
            if result.fixed_infeasible:
                self.events.append(
                    Event(
                        t,
                        "ESCALATION",
                        {
                            "code": "INSUFFICIENT_FLEX",
                            "basis": "fixed_load",
                            "message": "fixed load alone exceeds import or thermal capacity",
                            **limits,
                        },
                    )
                )
            if result.pump_rejected_kw:
                self.events.append(
                    Event(
                        t,
                        "PUMP_REJECTED",
                        {
                            "rejected_kw": result.pump_rejected_kw,
                            **limits,
                        },
                    )
                )
        if self.water is not None:
            slot = t.hour * 4 + t.minute // 15
            before = self.water.stock.copy()
            actual = [self.step_h * float(result.p_kw[k]) / self.flex[k].p_max_kw for k in self.pump_ids]
            missing = self.water.advance(slot, actual)
            for j, cid in enumerate(self.pump_ids):
                draw = self.water.size if slot in self.water.times[j] else 0
                self.water_log.append(
                    dict(
                        t=t,
                        load_id=cid,
                        stock_start_h=before[j],
                        draw_h=draw,
                        pumped_h=actual[j],
                        short_h=missing[j],
                        stock_end_h=self.water.stock[j],
                        spill_h=before[j] + actual[j] + missing[j] - draw - self.water.stock[j],
                    )
                )
        if self.controller is not None and hasattr(self.controller, "record"):
            self.controller.record(t, result)
        day = t.date()
        for cid in self.pump_ids:
            self.pump_day_h[(cid, day)] = self.pump_day_h.get((cid, day), 0.0) + self.step_h * float(
                result.p_kw[cid]
            ) / float(self.flex[cid].p_max_kw)
        for cid in self.circuit_ids:
            reduction = float(result.realised_kw.get(cid, 0.0)) if ctx.supply else 0.0
            if reduction > 1e-9:
                self.circuit_min[cid] += self.step_min
                self.circuit_kwh[cid] += reduction * self.step_h
                self.circuit_day_min[(cid, day)] = self.circuit_day_min.get((cid, day), 0.0) + self.step_min
            self.circuit_max_run[cid] = max(
                self.circuit_max_run[cid], float(result.state["curtailment"][cid]["curtailed_continuous_min"])
            )
        ev_kw = float(result.p_kw[self.ev_ids].sum())
        flex_kw = ev_kw + float(result.p_kw[self.pump_ids + self.circuit_ids].sum())
        actual_pv = ctx.pv_kw if ctx.supply else 0.0
        p = result.dt_p_kw - actual_pv if ctx.supply else 0.0
        q = result.dt_q_kvar if ctx.supply else 0.0
        kva = math.hypot(p, q)
        if ctx.supply:
            flows = feeder_flows(
                result.p_kw,
                result.q_kvar,
                self.feeder_of,
                actual_pv,
                self.pv_share,
                result.bess_p_kw,
                self.bess_shares.iloc[i],
            )
            volts = {f: self.vmodel.voltage_pu(f, *flows[f]) for f in FEEDERS}
            v_high, v_low = max(volts.values()), min(volts.values())
            reverse_kw = max(0.0, -p)
            if plan.binding is not None:
                binding = plan.binding
            else:
                amb_now = float(self.ambient.iloc[i])
                slacks = normalised_slacks(
                    kva=kva,
                    p_kw=p,
                    thermal_kva=min(
                        kva_at_hot_spot(self.criterion.hot_spot_max_c, amb_now, self.params),
                        kva_at_top_oil(self.criterion.top_oil_max_c, amb_now, self.params),
                        self.criterion.current_max_pu * self.params.rated_kva,
                    ),
                    ageing_kva=kva_at_hot_spot(self.ageing_ref, amb_now, self.params),
                    v_high=v_high,
                    v_low=v_low,
                    rated_kva=self.params.rated_kva,
                    reverse_flow_k=self.reverse_k,
                    model=self.vmodel,
                )
                binding = binding_label(slacks, self.binding_tol)
        else:
            v_high = v_low = float("nan")
            reverse_kw = 0.0
            binding = "none"
        # Escalation check: applied headroom on heat-alert steps only. Other steps keep the pre-#97 basis
        # (raw thermal headroom), so the default path does not gain ESCALATION events from the tightened cap.
        alert_step_now = bool(self.alert_steps[i]) if self.alert_steps is not None else False
        # A local policy may supply a fresh cap without requesting a forecast horizon.
        check_headroom = headroom_now if alert_step_now or not np.isfinite(hr[0]) else float(hr[0])
        if np.isfinite(check_headroom) and kva > check_headroom + 1e-6:
            if not any(e.code == "INSUFFICIENT_FLEX" for e in plan.escalations):
                self.events.append(
                    Event(
                        t,
                        "ESCALATION",
                        {
                            "code": "INSUFFICIENT_FLEX",
                            "message": "realised DT kVA exceeds applied headroom",
                            "actual_kva": kva,
                            "headroom_kva": check_headroom,
                            "basis": "realised",
                        },
                    )
                )
        self.previous_actual = np.array([p, q])
        self.state = step(self.state, kva, float(self.ambient.iloc[i]), self.step_min, self.params)
        for a in plan.actions:
            if a.t == t:
                self.events.append(
                    Event(t, "ACTION", action_payload(a, result.realised_kw.get(a.load_id, 0)))
                )
        for e in plan.escalations:
            self.events.append(Event(t, "ESCALATION", {"code": e.code, "message": e.message}))
        if ctx.block or t.hour == t.minute == 0:
            self.events.append(
                Event(
                    t,
                    "FORECAST",
                    {"name": self.fc_name, "p90_peak_kva": float(max(ctx.forecast.quantiles[0.9]))},
                )
            )
        row = dict.fromkeys(list(TIMESERIES_COLUMNS)[1:], np.nan)
        row.update(
            ambient_c=float(self.ambient.iloc[i]),
            ambient_fc_c=float(ctx.ambient_fc_c[0]),
            pv_kw=actual_pv,
            dt_p_kw=p,
            dt_q_kvar=q,
            dt_kva=kva,
            dt_kva_pu=kva / self.params.rated_kva,
            top_oil_c=self.state.top_oil_c,
            hot_spot_c=self.state.hot_spot_c,
            rel_ageing=relative_ageing(self.state.hot_spot_c, self.params.paper),
            loss_of_life_h=self.lol_offset + self.state.loss_of_life_h,
            headroom_kva=float(hr[0]),
            fc_p10_kva=float(ctx.forecast.quantiles[0.1][0]),
            fc_p50_kva=float(ctx.forecast.quantiles[0.5][0]),
            fc_p90_kva=float(ctx.forecast.quantiles[0.9][0]),
            tod_price_inr_kwh=float(ctx.signals.tod_price[0]),
            supply_available=bool(ctx.supply),
            bess_soc=None if self.plant.bess is None else self.plant.bess.soc,
            bess_p_kw=result.bess_p_kw,
            critical_served_kw=result.critical_served_kw,
            critical_unserved_kw=result.critical_unserved_kw,
            curtailed_kw=result.curtailed_kw,
            shifted_kw=result.shifted_kw,
            unserved_kw=float(result.unserved_kw.sum()),
            bau_kva=float(self.bau.iloc[i]),
            bau_p_kw=float(self.bau_dt_p.iloc[i]) - ctx.pv_kw,
            ev_kw=ev_kw,
            flex_kw=flex_kw,
            heat_alert=bool(self.alert_steps[i]) if self.alert_steps is not None else False,
            headroom_kva_applied=headroom_now,
        )
        row.update(
            v_proxy_max_pu=v_high,
            v_proxy_min_pu=v_low,
            reverse_flow_kw=reverse_kw,
            binding_constraint=binding,
        )
        if self.enforce_pump_limits:
            row.update(
                pv_potential_kw=ctx.pv_kw,
                import_limit_kva=self.import_limit_kva,
                thermal_limit_kva=None if budget is None else budget.thermal_kva,
                fixed_infeasible=result.fixed_infeasible,
                pump_rejected_kw=sum(result.pump_rejected_kw.values(), 0.0),
                served_load_kw=float(result.p_kw.sum()),
            )
        row["solver_status"] = plan.solver_status
        self.rows.append(row)
        return StepRecord(t=t, result=result, row=row, plan=plan, kva=kva)

    def finish(self, out_dir=None, write: bool = True) -> RunResult:
        """Build the timeseries, summary, manifest and load tables for the steps applied so far."""
        n = len(self.rows)
        index = self.index[:n]
        frame = pd.DataFrame(self.rows, index=index.rename("timestamp"))
        blocks = (frame.index.to_series().diff() != STEP).cumsum()
        for _, part in frame.groupby(blocks):
            validate_timeseries(part)
        ev = self.plant.device_states()["ev"]
        alert_days = (
            int(sum(self.alert.level_for(day) is not None for day in self.index.normalize().unique().date))
            if self.alert is not None
            else 0
        )
        heat_why_records = sum(
            1 for e in self.events if e.type == "ACTION" and "heat alert:" in str(e.payload.get("why", ""))
        )
        summary = {
            "label": "quick summary; full metrics library is #53",
            "synthetic_loads": True,
            "peak_kva": float(frame.dt_kva.max()),
            "peak_pu": float(frame.dt_kva_pu.max()),
            "max_hot_spot_c": float(frame.hot_spot_c.max()),
            "max_top_oil_c": float(frame.top_oil_c.max()),
            "hours_above_120c": float((frame.hot_spot_c > HOURS_ABOVE_THRESHOLD_C).sum() * self.step_h),
            "loss_of_life_h": float(frame.loss_of_life_h.iloc[-1]),
            "mean_ageing": float(frame.rel_ageing.mean()),
            "critical_unserved_kwh": float(frame.critical_unserved_kw.sum() * self.step_h),
            "total_unserved_kwh": float(frame.unserved_kw.sum() * self.step_h),
            "curtailed_kwh": float(frame.curtailed_kw.sum() * self.step_h),
            "shifted_kwh": float(frame.shifted_kw.sum() * self.step_h),
            "heat_alert_days": alert_days,
            "heat_alert_steps": int(self.alert_steps[:n].sum()) if self.alert_steps is not None else 0,
            "heat_alert_why_records_n": heat_why_records,
            **ev_summary(ev, index),
        }
        cfg_json = json.dumps(self.cfg, sort_keys=True, default=str)
        digest = hashlib.sha256(cfg_json.encode()).hexdigest()
        manifest = {
            "scenario": self.spec,
            "resolved_overrides": self.spec_overrides,
            "seed": self.seed,
            **git_metadata(),
            "config_sha256": digest,
            "resolved_config": self.cfg,
            "python": platform.python_version(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "controller": self.controller_name,
            "controller_label": self.controller_label,
            "controller_params": self.controller_params,
            "headroom_quantile": self.headroom_quantile,
            "heat_alert": (
                None
                if self.alert is None
                else {
                    **self.alert.manifest(),
                    "steps": int(self.alert_steps[:n].sum()),
                    "days": alert_days,
                    "dates_outside_run": self.alert.dates_outside(self.index),
                    "headroom_factor": float(value(self.cfg, "heat_resilience.headroom_factor")),
                    "bess_reserve_extra": float(value(self.cfg, "heat_resilience.bess_reserve_extra")),
                    "cooling_centre_kw": float(value(self.cfg, "heat_resilience.cooling_centre_kw")),
                    "vulnerable_circuits_n": len(self.vulnerable_ids),
                }
            ),
            "runtime_s": time.perf_counter() - self.started,
            "n_steps": len(frame),
            "forecast_tail": "repeat preceding day then last value",
            "thermal_blocks": int(blocks.max()),
        }
        if self.loads.provenance:
            manifest["load_provenance"] = self.loads.provenance
            summary["load_label"] = self.loads.provenance["label"]
            summary["base_load_source"] = "real_fleet"
        tables = {
            "loads_meta": self.loads.meta[
                [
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
                ]
            ].reset_index(drop=True),
            "curtailment_by_load": pd.DataFrame(
                [
                    {
                        "load_id": cid,
                        "tier": self.flex[cid].tier.name,
                        "curtailed_min": self.circuit_min[cid],
                        "curtailed_kwh": self.circuit_kwh[cid],
                        "max_continuous_min": self.circuit_max_run[cid],
                        "max_daily_min": max(
                            [v for (c, _), v in self.circuit_day_min.items() if c == cid], default=0.0
                        ),
                    }
                    for cid in self.circuit_ids
                ],
                columns=[
                    "load_id",
                    "tier",
                    "curtailed_min",
                    "curtailed_kwh",
                    "max_continuous_min",
                    "max_daily_min",
                ],
            ),
            "pump_run_by_day": pd.DataFrame(
                [
                    {
                        "load_id": cid,
                        "date": str(day),
                        "run_h": hours,
                        "target_run_h": self.flex[cid].daily_run_h
                        if self.flex[cid].daily_run_h is not None
                        else np.nan,
                    }
                    for (cid, day), hours in self.pump_day_h.items()
                ],
                columns=["load_id", "date", "run_h", "target_run_h"],
            ),
        }
        if self.water is not None:
            tables["water_by_lane"] = pd.DataFrame(self.water_log)
            summary["water_service"] = self.water.summary()
            manifest["water_service"] = self.water_config
        out_path = None
        self.events.sort(key=lambda e: e.t)
        if write:
            run_id = datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-" + digest[:8]
            out_path = Path(out_dir) if out_dir else repo_root() / "outputs" / self.spec["name"] / run_id
            out_path.mkdir(parents=True, exist_ok=True)
            frame.to_csv(out_path / "timeseries.csv", float_format="%.10g")
            write_jsonl(self.events, out_path / "events.jsonl")
            for filename, content in (("manifest", manifest), ("summary", summary)):
                (out_path / f"{filename}.json").write_text(json.dumps(content, indent=2, default=str) + "\n")
            for name in tables:
                tables[name].to_csv(out_path / f"{name}.csv", index=False, float_format="%.10g")
            if self.spec.get("save_loads", False):
                self.loads.p_kw.to_csv(
                    out_path / "loads_p_kw.csv.gz", compression={"method": "gzip", "mtime": 0}
                )
        return RunResult(frame, self.events, manifest, summary, out_path, tables)


def run_scenario(spec: dict | str | Path, out_dir=None, write=True) -> RunResult:
    run = ScenarioRun(spec)
    for i in range(run.n_steps):
        ctx = run.begin_step(i)
        plan = run.plan_with(run.controller, ctx)
        run.apply(ctx, plan)
    return run.finish(out_dir=out_dir, write=write)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario")
    parser.add_argument("--out")
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args()
    result = run_scenario(args.scenario, args.out, not args.no_write)
    print(json.dumps(result.summary, indent=2))
    print(f"runtime_s={result.manifest['runtime_s']:.3f}; output={result.out_path}")


if __name__ == "__main__":
    main()
