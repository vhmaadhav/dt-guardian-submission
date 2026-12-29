"""Rolling 96-step PuLP/HiGHS dispatch with explicit soft thermal/energy deficits.

Asset BAU shapes and PV are idealised scheduled profiles in this simulator. Total
net demand is uncertain; its chosen quantile is converted to kW by forecast PF.
PV is already netted in that quantile and is never subtracted a second time.
"""

from __future__ import annotations

import time
from dataclasses import replace

import numpy as np
import pandas as pd
import pulp

from dtg.config import value
from dtg.dispatch.assets import BESS_LV_BUSBAR, ControlLevel, Tier, eligible_assets, presence_mask
from dtg.dispatch.battery import heat_reserve_extra, reserve_soc
from dtg.dispatch.fairness import BurdenTracker
from dtg.dispatch.types import Action, ActionKind, Escalation, Plan, WhyRecord
from dtg.forecasting.base import REQUIRED_QUANTILES
from dtg.schema import STEP
from dtg.simulator.loads import correctly_rounded_hypot
from dtg.simulator.network import (
    FEEDERS,
    VoltageModel,
    ageing_reference_c,
    bess_feeder_shares,
    binding_label,
    feeder_pv_shares,
    kva_at_hot_spot,
    load_feeder_shares,
    normalised_slacks,
)
from dtg.simulator.renewable import tod_price
from dtg.thermal.headroom import check_profile
from dtg.thermal.model import relative_ageing, steady_state


def lower_hull(xs, ys):
    """Vertices of the lower convex hull of points sorted by x (monotone chain)."""
    hull: list[tuple[float, float]] = []
    for x, y in zip(xs, ys, strict=True):
        while (
            len(hull) >= 2
            and (hull[-1][0] - hull[-2][0]) * (y - hull[-2][1])
            - (hull[-1][1] - hull[-2][1]) * (x - hull[-2][0])
            <= 0
        ):
            hull.pop()
        hull.append((float(x), float(y)))
    return hull


def economic_step_cost_inr(cfg, params, kva, ambient_c):
    """Exact economic ageing cost of one step at ``kva`` (INR).

    Replacement cost / design life x V x step hours.

    V is the relative ageing rate at the steady-state hot spot for this loading and ambient.
    """
    life_cost = float(value(cfg, "dispatch.ageing.dt_replacement_cost_inr")) / float(
        value(cfg, "dispatch.ageing.design_life_h")
    )
    step_hours = float(value(cfg, "dispatch.weights.step_hours"))
    hot_spot = steady_state(float(kva), float(ambient_c), params).hot_spot_c
    return life_cost * step_hours * float(relative_ageing(hot_spot, params.paper))


def aligned(series, index):
    """Scripted asset profile with same-clock prior-day tail padding."""
    out = series.reindex(index)
    prior = series.reindex(index - pd.Timedelta(days=1)).to_numpy()
    return out.fillna(pd.Series(prior, index=index)).fillna(0.0).to_numpy()


def highs_solver(cfg):
    """HiGHS for the dispatch MILPs. The node budget is the deterministic limit; the wall-clock limit is
    only a safety net, so solver outcomes do not depend on CPU contention or the number of workers."""
    return pulp.HiGHS(
        msg=False,
        threads=1,
        timeLimit=float(value(cfg, "dispatch.solver_timeout_s")),
        random_seed=int(value(cfg, "dispatch.solver_seed")),
        mip_max_nodes=int(value(cfg, "dispatch.solver_mip_max_nodes")),
    )


def highs_failure(status, elapsed_s, cfg):
    """The TimeoutError for a non-Optimal HiGHS status, worded by which limit stopped the solve."""
    limit = float(value(cfg, "dispatch.solver_timeout_s"))
    if status == pulp.LpSolveStatus.TimeLimit or elapsed_s >= limit:
        return TimeoutError(
            f"HiGHS status {status.name}: wall-clock safety net ({limit:g} s) reached after {elapsed_s:.2f} s"
        )
    if status == pulp.LpSolveStatus.SolutionLimit:
        nodes = int(value(cfg, "dispatch.solver_mip_max_nodes"))
        return TimeoutError(f"HiGHS status {status.name}: deterministic node budget ({nodes} nodes) reached")
    return TimeoutError(f"HiGHS status {status.name}")


class DTGuardian:
    name = "dt_guardian"
    needs_headroom = True
    uses_optimiser = True  # injected optimiser timeouts apply to this controller only

    def __init__(self, cfg, plant, loadset, params, criterion, ambient_fc, **options):
        self.cfg, self.plant, self.loadset = cfg, plant, loadset
        self._feeder_shares = load_feeder_shares(loadset, loadset.p_kw.index)
        self.step_hours = float(value(cfg, "dispatch.weights.step_hours"))
        self.step_minutes = float(value(cfg, "dispatch.weights.step_minutes"))
        if (
            self.step_minutes != float(STEP / pd.Timedelta(minutes=1))
            or self.step_hours != self.step_minutes / 60
        ):
            raise ValueError("objective step conversions must match the physical dispatch grid")
        self.params, self.criterion, self.ambient_fc = params, criterion, ambient_fc
        self.use_quantile = float(options.get("use_quantile", 0.9))
        if not min(REQUIRED_QUANTILES) <= self.use_quantile <= max(REQUIRED_QUANTILES):
            raise ValueError("use_quantile must lie between the shipped forecast quantiles 0.1 and 0.9")
        # The runner builds the thermal headroom on this quantile too, so the ablation applies end to end.
        self.headroom_quantile = self.use_quantile
        self.ageing_mode = str(options.get("ageing_mode", value(cfg, "dispatch.ageing.mode")))
        if self.ageing_mode not in ("hinge", "economic"):
            raise ValueError(f"dispatch.ageing.mode must be 'hinge' or 'economic', got {self.ageing_mode!r}")
        self.fairness_weight = float(options.get("fairness_weight", value(cfg, "dispatch.weights.fairness")))
        # The post-solve verification loop must run at least once: it is what defines ``checked`` and
        # therefore whether the plan may be reported ``optimal`` (audit 2026-11-06, finding 19). A zero or
        # negative value would leave ``checked`` undefined and raise UnboundLocalError outside the solver
        # exception handler. Reject it here, at construction, where the config key can be named.
        self.verify_iterations = int(value(cfg, "dispatch.verify_iterations"))
        if self.verify_iterations < 1:
            raise ValueError(
                "dispatch.verify_iterations must be at least 1 (got "
                f"{self.verify_iterations}); the post-solve thermal verification must run at least once"
            )
        # Heat-resilience mode (#97). Read once; used only when Signals.heat_alert is present.
        self.heat_headroom_factor = float(value(cfg, "heat_resilience.headroom_factor"))
        self.burden = BurdenTracker()
        self.last_safe = []
        self.cached = {}
        self.last_solve = None
        self.last_diagnostics = {}
        self.binding_by_t = {}
        self.network_flags = {
            "reverse_flow": False,
            "voltage": False,
            "reverse_flow_kw": 0.0,
            "voltage_pu": 0.0,
        }
        self.applied_headroom_kva = None
        self._alert_now = False
        self.all_flex = {f.id: f for f in loadset.flex_loads}

    def context(self, obs, forecast, loads):
        index = forecast.index
        state = self.plant.device_states(obs.t)
        eligible = eligible_assets(loads, obs.endpoint_online)
        bau = {}
        for key, f in eligible.items():
            if f.load_class == "ev_charger":
                # BAU comparator is the fixed uncontrolled LoadSet session schedule,
                # never the controller's changed remaining requirement.
                a = aligned(self.loadset.p_kw[key.split("/")[0]], index)
                a = a * ((index >= f.earliest) & (index < f.deadline))
            else:
                a = aligned(self.loadset.p_kw[key], index)
            bau[key] = a
        totals = self.loadset.totals()
        p = aligned(totals.dt_p_kw, index)
        q = aligned(totals.dt_q_kvar, index)
        # Net PF includes PV, supplied separately by plan().
        return state, eligible, bau, p, q

    def make_action(
        self, obs, key, kind, kw, impact=0.0, reason="thermal headroom", met=None, heat_alert=None
    ):
        """Build one action. ``heat_alert`` defaults to the mode state of the current planning step.

        On a heat-alert step the reason is prefixed with ``heat alert:`` so every action affected by
        the mode carries an explainable why-record (#97).
        """
        if heat_alert is None:
            heat_alert = self._alert_now
        if heat_alert and not reason.startswith("heat alert:"):
            reason = "heat alert: " + reason
        if key == "BESS":
            tier, requirement, burden, median = Tier.T3, "critical-bus outage reserve", 0.0, 0.0
        else:
            f = self.all_flex[key]
            tier = f.tier
            if getattr(self, "_explanation_t", None) != obs.t:
                self._explanation_state = self.plant.device_states(obs.t)
                self._explanation_t = obs.t
            s = self._explanation_state
            requirement = None
            if key in s["ev"]:
                requirement = f"needs {s['ev'][key]['remaining_kwh']:.2f} kWh by {f.deadline:%H:%M}"
            elif f.daily_run_h is not None:
                requirement = f"{f.daily_run_h:g} run-hours per day in allowed window"
            burden = s["curtailment"].get(key, {}).get("curtailed_min_today", 0.0)
            tier_ids = [
                k for k, v in self.all_flex.items() if v.tier == tier and v.control is ControlLevel.OPT_IN
            ]
            median = (
                float(
                    np.median([s["curtailment"].get(k, {}).get("curtailed_min_today", 0.0) for k in tier_ids])
                )
                if tier_ids
                else 0.0
            )
        return Action(
            obs.t,
            key,
            kind,
            max(0.0, float(kw)),
            WhyRecord(key, tier, reason, float(impact), requirement, burden, median, met),
        )

    def record(self, t, result):
        for key, reduction in result.realised_kw.items():
            f = self.all_flex.get(key)
            if f and f.control is ControlLevel.OPT_IN and reduction > 1e-8 and result.supply_available:
                self.burden.add(t, key, self.step_minutes, reduction * self.step_hours)

    @property
    def heat_alert_active(self) -> bool:
        """True when the current planning step is a heat-alert step (#97)."""
        return bool(self._alert_now)

    def _headroom_cap(self, headroom_kva, signals):
        """Effective thermal headroom: the thermal headroom shrunk by the heat-resilience factor.

        With no heat alert, or no alert step in this horizon, the returned array equals the input.
        On alert steps ``heat_resilience.headroom_factor`` (a value <= 1) multiplies the headroom, so
        the optimiser plans with a larger thermal margin. Validation of the factor range lives in the
        assumptions register and its tests.
        """
        cap = np.array(headroom_kva, copy=True)
        mask = signals.heat_alert_mask()
        if mask is None:
            return cap
        if mask.shape != cap.shape:
            raise ValueError(f"heat_alert shape {mask.shape} does not match headroom shape {cap.shape}")
        cap[mask] *= self.heat_headroom_factor
        return cap

    def plan(self, obs, forecast, headroom_kva, loads, signals):
        started = time.perf_counter()
        mask = signals.heat_alert_mask()
        self._alert_now = bool(mask[0]) if mask is not None else False
        self.applied_headroom_kva = self._headroom_cap(headroom_kva, signals)
        if not signals.supply_available[0]:
            # No solve happens here, so this is not an optimal solve; it is an untouched outage step.
            return Plan(obs.t, [], [], "no_supply", 0.0)
        every = int(value(self.cfg, "dispatch.replan_every_steps"))
        # Cached holds are reissued and checked against current health and curtailment counters.
        if self.last_solve is not None and obs.t - self.last_solve < every * STEP and obs.t in self.cached:
            actions = self.safe_actions(self.cached[obs.t], obs, loads, heat_alert=self._alert_now)
            return Plan(obs.t, actions, [], "cached", 0.0, binding=self.binding_by_t.get(obs.t))
        try:
            cap = self.applied_headroom_kva.copy()
            # Guaranteed at least once by the constructor check on dispatch.verify_iterations.
            for _iteration in range(self.verify_iterations):
                plans, profile, deficit = self.solve(obs, forecast, cap, loads, signals)
                ambient = aligned(self.ambient_fc, forecast.index)
                checked = check_profile(obs.thermal, profile, ambient, self.params, self.criterion)
                if checked.ok:
                    break
                bad = np.flatnonzero(
                    (checked.trajectory.hot_spot_c > self.criterion.hot_spot_max_c)
                    | (checked.trajectory.top_oil_c > self.criterion.top_oil_max_c)
                    | (profile > self.criterion.current_max_pu * self.params.rated_kva)
                )
                if not len(bad):
                    bad = np.argsort(profile)[-max(1, len(profile) // 4) :]
                cap[bad] *= 1 - value(self.cfg, "dispatch.tighten_fraction")
            escalations = []
            if deficit or not checked.ok:
                message = (
                    "cannot keep DT inside envelope with available flexibility — reinforcement required; "
                    + ", ".join(checked.violations)
                    + (f"; {deficit}" if deficit else "")
                )
                if self._alert_now:
                    message = "heat alert: " + message
                escalations.append(Escalation(obs.t, "INSUFFICIENT_FLEX", message))
            flags = self.network_flags
            if flags["reverse_flow"]:
                escalations.append(
                    Escalation(
                        obs.t,
                        "REVERSE_FLOW",
                        "net export above the reverse-flow cap in next hour (reverse_flow_k x rating); "
                        f"worst {flags['reverse_flow_kw']:.1f} kW over cap",
                    )
                )
            if flags["voltage"]:
                escalations.append(
                    Escalation(
                        obs.t,
                        "VOLTAGE",
                        "voltage proxy outside limits in next hour; "
                        f"worst {flags['voltage_pu']:.4f} pu excursion",
                    )
                )
            self.last_diagnostics = {
                "verify_solves": _iteration + 1,
                "thermal_ok": checked.ok,
                "violations": checked.violations,
                "deficit": deficit,
                "reverse_flow_slack": flags["reverse_flow"],
                "voltage_slack": flags["voltage"],
            }
            self.cached = plans
            self.last_solve = obs.t
            self.applied_headroom_kva = cap
            actions = self.safe_actions(plans.get(obs.t, []), obs, loads, heat_alert=self._alert_now)
            if checked.ok and not deficit:
                self.last_safe = actions
            # The solve completed, but "optimal" additionally claims the plan passed verification. When
            # the tighten loop exhausted without doing so, report that honestly instead of overstating
            # solver success in solver_status_counts (audit 2026-11-06, finding 3).
            status = "optimal" if checked.ok else "thermal_unverified"
            return Plan(
                obs.t,
                actions,
                escalations,
                status,
                time.perf_counter() - started,
                binding=self.binding_by_t.get(obs.t),
            )
        except (TimeoutError, pulp.PulpSolverError, RuntimeError) as exc:
            return self.fallback(obs, forecast, headroom_kva, loads, signals, f"{type(exc).__name__}: {exc}")

    def safe_actions(self, actions, obs, loads, heat_alert=False):
        """Filter actions against tier, consent, health and curtailment counters.

        ``heat_alert`` drops any CURTAIL of a vulnerable cooling circuit: during heat-alert steps
        those circuits are protected even if a cached or fallback plan still contains the action
        (#97). The filter is inert when no alert is active.
        """
        eligible = eligible_assets(loads, obs.endpoint_online)
        counters = self.plant.device_states(obs.t)["curtailment"]
        result = []
        for a in actions:
            if a.load_id == "BESS":
                result.append(replace(a, t=obs.t))
                continue
            if a.load_id not in eligible:
                continue
            vulnerable = getattr(eligible[a.load_id], "vulnerable", False)
            if heat_alert and a.kind is ActionKind.CURTAIL and vulnerable:
                continue
            if a.kind is ActionKind.CURTAIL and a.load_id in counters:
                c = counters[a.load_id]
                if (
                    c["curtailed_min_today"] + self.step_minutes > c["max_curtail_daily_min"]
                    or c["curtailed_continuous_min"] + self.step_minutes > c["max_curtail_continuous_min"]
                ):
                    continue
            result.append(replace(a, t=obs.t))
        return result

    def fallback(self, obs, forecast, headroom_kva, loads, signals, reason="injected timeout"):
        from dtg.dispatch.failsafe import fallback

        # The fallback must plan against the same margin as the optimiser, never the raw headroom.
        mask = signals.heat_alert_mask()
        self._alert_now = bool(mask[0]) if mask is not None else False
        headroom_kva = self._headroom_cap(headroom_kva, signals)
        self.applied_headroom_kva = np.array(headroom_kva, copy=True)
        return fallback(self, obs, forecast, headroom_kva, loads, signals, reason)

    def ageing_lines(self, index, pf):
        """Convex piecewise-linear economic ageing cost per step, as lines in net DT load (kW).

        For each step, V (relative ageing) is evaluated at the steady-state hot spot for each breakpoint
        loading (``dispatch.ageing.breakpoints_pu`` x rated kVA) at that step's forecast ambient. The lower
        convex hull of (kVA, V) gives the segments; each segment is an affine function of net kW through
        kVA = kW / pf (per-step pf). The cost is their maximum (an epigraph in the MILP). Steady state
        ignores thermal inertia, so the cost is a planning approximation. Between breakpoints the fit is an
        upper bound on the convex V; outside the breakpoint range the end segments are extended, which
        under-estimates V (loads below 0.5 pu and above 1.6 pu are costed less than the exact curve).
        """
        ambient = aligned(self.ambient_fc, index)
        rated = float(self.params.rated_kva)
        kvas = np.asarray(value(self.cfg, "dispatch.ageing.breakpoints_pu"), dtype=float) * rated
        life_cost = float(value(self.cfg, "dispatch.ageing.dt_replacement_cost_inr")) / float(
            value(self.cfg, "dispatch.ageing.design_life_h")
        )
        scale = life_cost * self.step_hours
        lines = []
        for k in range(len(index)):
            values = [
                float(
                    relative_ageing(
                        steady_state(kva, float(ambient[k]), self.params).hot_spot_c, self.params.paper
                    )
                )
                for kva in kvas
            ]
            hull = lower_hull(kvas, values)
            step_lines = []
            for (x1, y1), (x2, y2) in zip(hull, hull[1:], strict=False):
                slope = (y2 - y1) / (x2 - x1)
                intercept = y1 - slope * x1  # V = slope * kVA + intercept
                step_lines.append((scale * slope / float(pf[k]), scale * intercept))
            lines.append(step_lines)
        return lines

    def _planned_network(self, index, cap, profile, pnet, feeder_exprs, signals, val, vmodel):
        """Binding-constraint label per planned step from the solved plan (see dtg.simulator.network)."""
        ambient = aligned(self.ambient_fc, index)
        ref = ageing_reference_c(self.params)
        rf_k = float(value(self.cfg, "dispatch.reverse_flow_k"))
        tol = float(value(self.cfg, "dispatch.binding_tolerance"))
        labels = []
        for k in range(len(index)):
            if not signals.supply_available[k] or k not in feeder_exprs:
                labels.append("none")
                continue
            p_feeder, q_feeder = feeder_exprs[k]
            volts = [
                vmodel.voltage_pu(feeder, val(p_feeder[feeder]), val(q_feeder[feeder])) for feeder in FEEDERS
            ]
            slacks = normalised_slacks(
                kva=float(profile[k]),
                p_kw=val(pnet[k]),
                thermal_kva=float(cap[k]),
                ageing_kva=kva_at_hot_spot(ref, float(ambient[k]), self.params),
                v_high=max(volts),
                v_low=min(volts),
                rated_kva=float(self.params.rated_kva),
                reverse_flow_k=rf_k,
                model=vmodel,
            )
            labels.append(binding_label(slacks, tol))
        return labels

    def solve(self, obs, forecast, cap, loads, signals):
        """Minimise cost with explicit grid-unit conversions.

        Comfort cost = discomfort[INR/kWh] * BAU[kW] * step_hours[h] * relay.
        Fairness cost = fairness[INR/min²] * max(rolling_minutes - tier_median, 0)
        * step_minutes[min] * relay. Both conversions are named weights leaves;
        they must match the physical STEP, not be tuned as arbitrary multipliers.
        """
        state, eligible, bau, p_gross, q_base = self.context(obs, forecast, loads)
        n = len(forecast.index)
        index = forecast.index
        heat_alert = signals.heat_alert_mask()
        p_base = p_gross - signals.pv_fc_kw
        norm = correctly_rounded_hypot(p_base, q_base)
        pf = np.divide(
            p_base,
            norm,
            out=np.full(n, value(self.cfg, "dispatch.pf_default")),
            where=norm > 1e-8,
        )
        # The forecast quantile is a kVA magnitude. Export (negative net P, PV above BAU load) keeps its sign
        # in the planned kW through the signed power factor; the thermal limits keep the magnitude (#96).
        sign = np.where(pf < 0, -1.0, 1.0)
        pf = np.clip(np.abs(pf), 0.1, 1.0)
        planning_kva = forecast.at(self.use_quantile)
        base = planning_kva * pf * sign
        q = planning_kva * np.sqrt(1 - pf**2)
        # Endpoint loss: assume rated power, never add a control variable.
        for key, f in loads.items():
            if f.controllable and not obs.endpoint_online.get(key, True):
                column = key.split("/")[0]
                worst = np.full(n, f.p_max_kw)
                if f.load_class == "ev_charger":
                    worst *= presence_mask(f, index)
                actual_bau = aligned(self.loadset.p_kw[column], index)
                delta = np.maximum(0, worst - actual_bau)
                base += delta
                q += delta * np.tan(np.arccos(f.pf))
        prob = pulp.LpProblem("dt_guardian", pulp.LpMinimize)
        objective = []
        power = {}
        deficits = {}
        ac_flags = {}
        # Two-tier value of lost load (2026-10-22 team decision; docs/objective-weights.md). Essential energy
        # (T0 critical-bus demand the battery cannot serve in an outage) is priced at `unmet_essential`: the
        # only essential term is `critical_missing` below, inside the BESS block, so it is priced only when a
        # battery is attached. Every other shortfall is non-essential and priced at `unmet`: EV departure
        # energy (`ev_missing`) and pump run-hours (`pump_missing`).
        weights = {
            k: float(value(self.cfg, "dispatch.weights." + k))
            for k in [
                "energy",
                "discomfort",
                "degradation",
                "ageing",
                "slack",
                "unmet",
                "unmet_essential",
                "voltage_slack",
            ]
        }
        ac_ids = [key for key, f in eligible.items() if f.control is ControlLevel.OPT_IN]
        burdens = self.burden.totals(obs.t, ac_ids)
        median = self.burden.median(obs.t, ac_ids)
        for j, (key, f) in enumerate(eligible.items()):
            if f.load_class == "ev_charger":
                remain = state["ev"][key]["remaining_kwh"]
                present = presence_mask(f, index) & signals.supply_available
                power[key] = [
                    prob.add_variable(f"ev_{j}_{k}", 0, min(f.p_max_kw, remain / self.step_hours))
                    if present[k] and remain > 1e-8
                    else 0.0
                    for k in range(n)
                ]
                future_end = index[-1] + STEP
                outside = (
                    pd.date_range(future_end, f.deadline, freq=STEP, inclusive="left")
                    if f.deadline > future_end
                    else index[:0]
                )
                later_capacity = presence_mask(f, outside).sum() * f.p_max_kw * self.step_hours
                needed = max(0.0, remain - later_capacity)
                deficit = prob.add_variable(f"ev_missing_{j}", 0)
                prob += pulp.lpSum(power[key]) * self.step_hours + deficit >= needed
                capacity = state["ev"][key].get("capacity_remaining_kwh", remain)
                prob += pulp.lpSum(power[key]) * self.step_hours <= min(remain, capacity)
                deficits[key] = deficit
                objective.append(weights["unmet"] * deficit)
                prices = tod_price(index, self.cfg, category="ev").to_numpy()
                objective.extend(
                    weights["energy"] * self.step_hours * prices[k] * power[key][k] for k in range(n)
                )
            elif f.control is ControlLevel.DIRECT:
                allowed = (
                    np.array([f.window[0] <= t.time() < f.window[1] for t in index])
                    & signals.supply_available
                )
                flags = [
                    prob.add_variable(f"pump_{j}_{k}", cat="Binary") if allowed[k] else 0.0 for k in range(n)
                ]
                power[key] = [flag * f.p_max_kw for flag in flags]
                for day in index.normalize().unique():
                    positions = np.flatnonzero(index.normalize() == day)
                    used = state["pumps"][key]["run_minutes_today"] if day == obs.t.normalize() else 0.0
                    need = max(0.0, f.daily_run_h * 60 - used)
                    end = day + pd.Timedelta(hours=f.window[1].hour, minutes=f.window[1].minute)
                    later_minutes = max(0.0, float((end - (index[-1] + STEP)) / pd.Timedelta(minutes=1)))
                    required = max(0.0, need - later_minutes)
                    deficit = prob.add_variable(f"pump_missing_{j}_{day.day_of_year}", 0)
                    prob += pulp.lpSum(flags[k] for k in positions) * self.step_minutes + deficit >= required
                    prob += pulp.lpSum(flags[k] for k in positions) * self.step_minutes <= need
                    deficits[f"{key}/{day.date()}"] = deficit
                    objective.append(weights["unmet"] * deficit * f.p_max_kw / 60)
                objective.extend(
                    weights["energy"] * self.step_hours * signals.tod_price[k] * power[key][k]
                    for k in range(n)
                )
            else:
                # Vulnerable cooling is not a decision variable on heat-alert steps (#97): its flag is
                # fixed to 0 so the circuit runs BAU and cannot be curtailed by this plan.
                flags = [
                    prob.add_variable(f"ac_{j}_{k}", cat="Binary")
                    if bau[key][k] > 1e-8
                    and signals.supply_available[k]
                    and not (f.vulnerable and heat_alert is not None and heat_alert[k])
                    else 0.0
                    for k in range(n)
                ]
                ac_flags[key] = flags
                power[key] = [bau[key][k] * (1 - flags[k]) for k in range(n)]
                c = state["curtailment"][key]
                max_steps = int(f.max_curtail_continuous_min / self.step_minutes)
                prior = int(c["curtailed_continuous_min"] / self.step_minutes)
                for k in range(n):
                    past = max(0, min(prior, max_steps - k))
                    prob += pulp.lpSum(flags[max(0, k - max_steps) : k + 1]) + past <= max_steps
                for day in index.normalize().unique():
                    used = c["curtailed_min_today"] if day == obs.t.normalize() else 0.0
                    positions = np.flatnonzero(index.normalize() == day)
                    prob += (
                        pulp.lpSum(flags[k] for k in positions) * self.step_minutes
                        <= f.max_curtail_daily_min - used
                    )
                burden_penalty = max(0.0, burdens.get(key, [0.0, 0.0])[0] - median)
                objective.extend(
                    (
                        weights["discomfort"] * self.step_hours * bau[key][k]
                        + self.fairness_weight * burden_penalty * self.step_minutes
                    )
                    * flags[k]
                    for k in range(n)
                )
                objective.extend(
                    weights["energy"] * self.step_hours * signals.tod_price[k] * power[key][k]
                    for k in range(n)
                )
        charge, discharge = [0.0] * n, [0.0] * n
        bess = self.plant.bess
        if bess:
            reserve = reserve_soc(bess, forecast, signals, self.cfg)
            reserve_extra = heat_reserve_extra(self.cfg, signals)
            soft_floor = signals.reserve_floor_array()
            shortfall_pen = (
                float(signals.reserve_shortfall_penalty)
                if signals.reserve_shortfall_penalty is not None
                else 0.5 * weights["unmet_essential"]
            )
            soc = [prob.add_variable(f"soc_{k}", bess.soc_min, bess.soc_max) for k in range(n + 1)]
            prob += soc[0] == bess.soc
            critical = self.loadset.meta.loc[self.loadset.meta.critical_bus, "id"].tolist()
            demand = aligned(self.loadset.p_kw[critical].sum(axis=1), index)
            # Grid-available discharge limit of the active topology (must match Plant._discharge_cap):
            # critical_bus -> critical demand; lv_busbar -> net DT load, unless exports are allowed.
            busbar_no_export = bess.topology == BESS_LV_BUSBAR and not bess.allow_export
            big_m = bess.p_max_kw + float(np.abs(p_gross).max()) + float(np.abs(signals.pv_fc_kw).max()) + 1.0
            directions = []
            for k in range(n):
                charge[k] = prob.add_variable(
                    f"charge_{k}", 0, bess.p_max_kw if signals.supply_available[k] else 0
                )
                upper = bess.p_max_kw if bess.topology == BESS_LV_BUSBAR else min(bess.p_max_kw, demand[k])
                discharge[k] = prob.add_variable(f"discharge_{k}", 0, upper)
                direction = prob.add_variable(f"direction_{k}", cat="Binary")
                directions.append(direction)
                prob += charge[k] <= bess.p_max_kw * direction
                prob += discharge[k] <= bess.p_max_kw * (1 - direction)
                prob += (
                    soc[k + 1]
                    == soc[k]
                    + self.step_hours
                    * (bess.eta_charge * charge[k] - discharge[k] / bess.eta_discharge)
                    / bess.energy_kwh
                )
                if signals.supply_available[k]:
                    if soft_floor is not None:
                        target = float(
                            np.clip(
                                float(soft_floor[k]) + float(reserve_extra[k]), bess.soc_min, bess.soc_max
                            )
                        )
                        short = prob.add_variable(f"reserve_short_{k}", 0.0, bess.soc_max - bess.soc_min)
                        prob += soc[k + 1] + short >= target
                        objective.append(shortfall_pen * self.step_hours * bess.energy_kwh * short)
                    else:
                        # Heat-alert steps raise the reserve target; the extra never invents energy
                        # because it is capped by the current SoC, as the base reserve already is.
                        target = reserve + float(reserve_extra[k])
                        prob += soc[k + 1] >= min(target, bess.soc)
                else:
                    missing = prob.add_variable(f"critical_missing_{k}", 0)
                    prob += discharge[k] + missing == demand[k]
                    objective.append(weights["unmet_essential"] * self.step_hours * missing)
                objective.append(
                    self.step_hours
                    * (
                        weights["energy"] * signals.tod_price[k] * (charge[k] - discharge[k])
                        + weights["degradation"] * (charge[k] + discharge[k])
                    )
                )
        pnet, qnet, slack = [], [], []
        ageing_lines = self.ageing_lines(index, pf) if self.ageing_mode == "economic" else None
        # Feeder voltage proxy and reverse-flow soft constraints (see dtg.simulator.network).
        vmodel = VoltageModel.from_config(self.cfg)
        load_shares_df = self._feeder_shares.reindex(index).ffill().bfill().fillna(1.0 / len(FEEDERS))
        load_shares = load_shares_df[list(FEEDERS)].to_numpy()
        pv_share = feeder_pv_shares(self.cfg)
        pv_fc = np.asarray(signals.pv_fc_kw, dtype=float)
        feeder_keys = {f: [key for key, lf in eligible.items() if lf.feeder == f] for f in FEEDERS}
        tan_of = {key: float(np.tan(np.arccos(lf.pf))) for key, lf in eligible.items()}
        bess_share = (
            bess_feeder_shares(bess.topology, load_shares_df)[list(FEEDERS)].to_numpy()
            if bess
            else np.zeros((n, len(FEEDERS)))
        )
        reverse_cap = float(value(self.cfg, "dispatch.reverse_flow_k")) * float(self.params.rated_kva)
        reverse_slacks, voltage_slacks, feeder_exprs = {}, {}, {}
        for k in range(n):
            changes = [power[key][k] - bau[key][k] for key in eligible]
            p_expr = base[k] + pulp.lpSum(changes) + charge[k] - discharge[k]
            if bess and busbar_no_export and signals.supply_available[k]:
                # Discharge <= max(0, net DT load before the battery). directions[k] = 0 (discharge mode)
                # enforces the bound; directions[k] = 1 (charge mode) relaxes it, and discharge is 0 there.
                prob += discharge[k] <= base[k] + pulp.lpSum(changes) + big_m * directions[k]
            q_expr = q[k] + pulp.lpSum(
                (power[key][k] - bau[key][k]) * np.tan(np.arccos(f.pf)) for key, f in eligible.items()
            )
            if not signals.supply_available[k]:
                p_expr, q_expr = pulp.lpSum([]), pulp.lpSum([])
            pnet.append(p_expr)
            qnet.append(q_expr)
            slack.append(prob.add_variable(f"slack_{k}", 0))
            prob += p_expr <= cap[k] * pf[k] + slack[k]
            # Reverse flow is thermally limited too.
            prob += -p_expr <= cap[k] * pf[k] + slack[k]
            objective.append(weights["slack"] * slack[k])
            if signals.supply_available[k]:
                # Feeder flows: load changes per feeder, PV and battery shares, BAU split of the forecast.
                gross = base[k] + pv_fc[k]
                p_feeder, q_feeder = {}, {}
                for j, feeder in enumerate(FEEDERS):
                    keys = feeder_keys[feeder]
                    p_feeder[feeder] = (
                        load_shares[k, j] * gross
                        - pv_share[feeder] * pv_fc[k]
                        + pulp.lpSum(power[key][k] - bau[key][k] for key in keys)
                        + bess_share[k, j] * (charge[k] - discharge[k])
                    )
                    q_feeder[feeder] = load_shares[k, j] * q[k] + pulp.lpSum(
                        (power[key][k] - bau[key][k]) * tan_of[key] for key in keys
                    )
                feeder_exprs[k] = (p_feeder, q_feeder)
                reverse = prob.add_variable(f"reverse_flow_slack_{k}", 0)
                prob += -p_expr <= reverse_cap + reverse
                objective.append(weights["slack"] * reverse)
                reverse_slacks[k] = reverse
                for feeder in FEEDERS:
                    drop = vmodel.r_ohm[feeder] * p_feeder[feeder] + vmodel.x_ohm[feeder] * q_feeder[feeder]
                    high = prob.add_variable(f"voltage_high_slack_{k}_{feeder}", 0)
                    low = prob.add_variable(f"voltage_low_slack_{k}_{feeder}", 0)
                    prob += drop >= vmodel.kappa * (vmodel.source_pu - vmodel.v_max - high)
                    prob += drop <= vmodel.kappa * (vmodel.source_pu - vmodel.v_min + low)
                    objective.append(weights["voltage_slack"] * (high + low))
                    voltage_slacks[(k, feeder)] = (high, low)
            if ageing_lines is not None:
                cost = prob.add_variable(f"ageing_cost_{k}", 0)
                for slope, intercept in ageing_lines[k]:
                    prob += cost >= slope * p_expr + intercept
                objective.append(cost)
            else:
                for segment, (knot, slope) in enumerate(
                    zip(
                        value(self.cfg, "dispatch.ageing_knots"),
                        value(self.cfg, "dispatch.ageing_slopes"),
                        strict=True,
                    )
                ):
                    excess = prob.add_variable(f"ageing_{segment}_{k}", 0)
                    prob += excess >= p_expr - float(knot) * cap[k] * pf[k]
                    objective.append(weights["ageing"] * float(slope) * excess)
        prob += pulp.lpSum(objective)
        t_solve = time.perf_counter()
        stats = prob.solve(highs_solver(self.cfg))
        if stats.status != pulp.LpSolveStatus.Optimal:
            raise highs_failure(stats.status, time.perf_counter() - t_solve, self.cfg)

        def val(x):
            v = pulp.value(x)
            return 0.0 if v is None else float(v)

        profile = correctly_rounded_hypot([val(x) for x in pnet], [val(x) for x in qnet])
        missing = {key: val(v) for key, v in deficits.items() if val(v) > 1e-5}
        deficit = ("unmet requirements " + str(missing)) if missing else ""
        if any(val(v) > 1e-5 for v in slack[:4]):
            deficit += "; thermal slack in next hour"
        labels = self._planned_network(index, cap, profile, pnet, feeder_exprs, signals, val, vmodel)
        rf_breach = [val(reverse_slacks[k]) for k in range(min(4, n)) if k in reverse_slacks]
        volt_breach = [
            val(v)
            for k in range(min(4, n))
            for feeder in FEEDERS
            if (k, feeder) in voltage_slacks
            for v in voltage_slacks[(k, feeder)]
        ]
        self.network_flags = {
            "reverse_flow": any(x > 1e-5 for x in rf_breach),
            "voltage": any(x > 1e-5 for x in volt_breach),
            "reverse_flow_kw": max(rf_breach, default=0.0),
            "voltage_pu": max(volt_breach, default=0.0),
        }
        self.binding_by_t = dict(zip(index, labels, strict=True))
        plans = {t: [] for t in index}
        peak = int(np.argmax(forecast.p50))
        for key, f in eligible.items():
            physically_present = presence_mask(f, index) if f.load_class == "ev_charger" else None
            impact = (val(power[key][peak]) - bau[key][peak]) / f.pf
            for k, t in enumerate(index):
                if f.control is ControlLevel.OPT_IN:
                    if val(ac_flags[key][k]) < 0.5:
                        continue
                    kind, kw = ActionKind.CURTAIL, bau[key][k]
                    reason = "thermal headroom / ageing budget; full opt-in circuit"
                    met = None
                else:
                    if f.load_class == "ev_charger" and not physically_present[k]:
                        continue
                    kind, kw = ActionKind.SHIFT, val(power[key][k])
                    reason = "solar-window price / thermal headroom; scheduled setpoint"
                    met = not any(x.startswith(key) for x in missing)
                alert_step = bool(heat_alert[k]) if heat_alert is not None else False
                action = self.make_action(obs, key, kind, kw, impact, reason, met, heat_alert=alert_step)
                plans[t].append(replace(action, t=t))
        if bess:
            for k, t in enumerate(index):
                c, d = val(charge[k]), val(discharge[k])
                if max(c, d) > 1e-6 and signals.supply_available[k]:
                    kind = ActionKind.BESS_CHARGE if c > d else ActionKind.BESS_DISCHARGE
                    alert_step = bool(heat_alert[k]) if heat_alert is not None else False
                    a = self.make_action(
                        obs,
                        "BESS",
                        kind,
                        max(c, d),
                        c - d,
                        "outage reserve / peak shaving",
                        heat_alert=alert_step,
                    )
                    plans[t].append(replace(a, t=t))
        return plans, profile, deficit
