"""Causal backup and flexible-load policies for unannounced interruptions.

Both ignore the simulated forecast, future supply, future PV and unconnected EVs.
ReserveOnly is an intentionally strong reliability comparator. ReserveFlex also
considers transformer temperature, deadlines and observed interruptions.
"""

from __future__ import annotations

import time
from datetime import time as clock_time

import numpy as np
import pandas as pd

from dtg.config import value
from dtg.dispatch.assets import ControlLevel, Tier
from dtg.dispatch.types import Action, ActionKind, Escalation, Plan, WhyRecord
from dtg.schema import STEP
from dtg.thermal.headroom import headroom

STEP_H = STEP.total_seconds() / 3600


class ReserveOnly:
    """Keep as much energy as possible for the next outage, irrespective of tariff."""

    name = "reserve_only"
    needs_headroom = False
    uses_optimiser = False

    def __init__(self, cfg, plant, loadset, params, criterion, ambient_fc):
        self.plant = plant

    def _charge(self, obs, budget_kva=float("inf"), *, alert=False):
        b = self.plant.bess
        if b is None or obs.bess_soc is None:
            return []
        room = b.energy_kwh * (b.soc_max - obs.bess_soc)
        kw = min(b.p_max_kw, room / (b.eta_charge * STEP_H), budget_kva)
        if kw <= 1e-9:
            return []
        reason = ("heat alert: " if alert else "") + "replenish critical reserve"
        why = WhyRecord(b.id, Tier.T3, reason, kw, None, 0, 0, None)
        return [Action(obs.t, b.id, ActionKind.BESS_CHARGE, kw, why)]

    def plan(self, obs, forecast, headroom_kva, loads, signals):
        start = time.perf_counter()
        if not signals.supply_available[0]:
            return Plan(obs.t, [], [], "no_supply", 0.0)
        alert = signals.heat_alert is not None and bool(signals.heat_alert[0])
        return Plan(obs.t, self._charge(obs, alert=alert), [], "rule_based", time.perf_counter() - start)


class ReserveFlex(ReserveOnly):
    """Dispatch directly controlled chargers and pumps from current telemetry alone.

    Use nameplate loading as the normal target. After an interruption, take
    available charging opportunities up to the thermal limit for one day.
    Never defer the last feasible part of a request without an escalation.
    """

    name = "reserve_flex"

    def __init__(self, cfg, plant, loadset, params, criterion, ambient_fc):
        super().__init__(cfg, plant, loadset, params, criterion, ambient_fc)
        self.params, self.criterion = params, criterion
        self.hold = int(value(cfg, "dispatch.headroom_hold_steps"))
        self.heat_factor = float(value(cfg, "heat_resilience.headroom_factor"))
        self.solar_start = clock_time.fromisoformat(value(cfg, "tariff.solar_window_start"))
        self.last_outage = self.last_step = None
        self.last_dispatch_kva = 0.0
        self.applied_headroom_kva = None

    def _requests(self, obs, loads):
        """Yield mandatory and desired kW, plus a deterministic slack ordering."""
        t = obs.t
        state = self.plant.device_states(t)
        for key, f in loads.items():
            if not (
                f.control is ControlLevel.DIRECT
                and f.consent
                and f.tier >= Tier.T2
                and obs.endpoint_online.get(key, False)
            ):
                continue
            if f.load_class == "ev_charger":
                ev = state["ev"][key]
                if not ev["present"] or ev["available_kw"] <= 1e-9:
                    continue
                need = min(ev["remaining_kwh"], ev["capacity_remaining_kwh"])
                # Additional daytime presence is a bonus. Only count the main
                # continuous parking interval when deciding whether delay is safe.
                later = max(0, (f.deadline - max(t + STEP, f.earliest)) // STEP)
                desired = ev["available_kw"]
                default = desired if f.earliest <= t else 0.0
                requirement = f"{need:.2f} kWh remaining by {f.deadline:%H:%M}"
            elif f.load_class == "pump":
                start, end = f.window
                if not start <= t.time() < end:
                    continue
                until = t.replace(hour=end.hour, minute=end.minute)
                later = max(0, (until - t) // STEP - 1)
                hours = max(0.0, f.daily_run_h - state["pumps"][key]["run_minutes_today"] / 60)
                need = hours * f.p_max_kw
                desired = min(f.p_max_kw, need / STEP_H) if t.time() >= self.solar_start else 0.0
                default = None
                requirement = f"{hours:.2f} run-hours remaining by {end:%H:%M}"
            else:
                continue
            slack = later * STEP_H - need / f.p_max_kw
            mandatory = min(f.p_max_kw, max(0.0, -slack * f.p_max_kw / STEP_H))
            yield slack, key, mandatory, max(mandatory, desired), default, requirement

    def plan(self, obs, forecast, headroom_kva, loads, signals):
        start = time.perf_counter()
        t = obs.t
        if not signals.supply_available[0]:
            self.last_outage = t
            self.applied_headroom_kva = None
            self.last_dispatch_kva = 0.0
            return Plan(t, [], [], "no_supply", 0.0)

        cap = headroom(
            obs.thermal,
            np.array([obs.ambient_c]),
            self.params,
            self.criterion,
            1,
            np.array([obs.dt_kva]),
            hold_steps=self.hold,
        )[0]
        alert = signals.heat_alert is not None and bool(signals.heat_alert[0])
        if alert:
            cap *= self.heat_factor
        self.applied_headroom_kva = np.array([cap])
        # The DT meter is one interval behind. Remove the previous setpoints
        # before budgeting new ones. Scalar kVA subtraction is an estimate.
        previous = self.last_dispatch_kva if self.last_step == t - STEP else 0.0
        base = max(0.0, obs.dt_kva - previous)
        available = max(0.0, cap - base)
        actions = self._charge(obs, available, alert=alert)
        used = sum(a.kw for a in actions)
        requests = sorted(self._requests(obs, loads))
        allocated = {}
        short = []
        # Reserve all deadline-critical kW before giving anyone optional power.
        for slack, key, mandatory, *_ in requests:
            pf = loads[key].pf
            kw = min(mandatory, max(0.0, available - used) * pf)
            allocated[key] = kw
            used += kw / pf
            if kw + 1e-8 < mandatory or slack < -STEP_H - 1e-8:
                short.append(key)

        disrupted = self.last_outage is not None and t - self.last_outage <= pd.Timedelta(days=1)
        target = cap if disrupted else min(cap, self.params.rated_kva)
        for _, key, mandatory, desired, default, requirement in requests:
            f = loads[key]
            extra = min(desired - allocated[key], max(0.0, target - base - used) * f.pf)
            kw = allocated[key] + extra
            used += extra / f.pf
            reason = "preserve deadline" if mandatory > 0 else "schedule within measured thermal margin"
            if alert:
                reason = "heat alert: " + reason
            # For pumps the default relay schedule is not a measured input.
            # State the commanded contribution explicitly in the explanation.
            if default is None:
                reason += " (pump setpoint contribution)"
                default = 0.0
            why = WhyRecord(key, f.tier, reason, (kw - default) / f.pf, requirement, 0, 0, None)
            actions.append(Action(t, key, ActionKind.SHIFT, kw, why))
        self.last_dispatch_kva, self.last_step = used, t
        alerts = []
        if short or base > cap + 1e-6:
            reason = (
                "insufficient capacity for " + ", ".join(short) if short else "base exceeds thermal limit"
            )
            alerts.append(Escalation(t, "INSUFFICIENT_FLEX", reason))
        return Plan(t, actions, alerts, "rule_based", time.perf_counter() - start)
