"""Scenario-based two-stage stochastic MPC competitor (#120).

Same plant, thermal model, objective weights, planning cache and fail-safe chain as DT Guardian
(:mod:`dtg.dispatch.optimizer`). Only the optimisation changes: the uncaptured net load is replaced by S
scenario trajectories drawn from the forecaster's quantile function, and the MILP minimises the
scenario-averaged cost subject to thermal, ageing, reverse-flow, voltage, SoC, curtailment and requirement
constraints instantiated for every scenario over the full 96-step horizon.

Non-anticipativity (two stages, with a compute budget):

* First stage (here-and-now): the first ``dispatch.replan_every_steps`` steps are one copy of each decision
  shared by every scenario, because they are executed before the next observation.
* Recourse: steps before ``recourse_steps`` have one copy of each decision per scenario, so the plan may
  react to the realised scenario.
* Open-loop tail: steps from ``recourse_steps`` on share one copy across scenarios. This is a conservative
  approximation that keeps the MILP tractable; the thermal, ageing and voltage constraints still hold for
  every scenario there.

Shared-variable categories are the control decisions (opt-in AC flags, pump flags, EV power, battery
charge, discharge and direction). Slacks, deficits, the SoC chain and the critical-load shortfall are always
per scenario, because they are outcomes of a scenario.

Scenario generation is comonotone: one uniform level ``u`` per scenario is mapped through every step's
quantile function, so a scenario is a whole-horizon high or low draw. See docs/controllers/stochastic-mpc.md.
"""

from __future__ import annotations

import time
from dataclasses import replace

import numpy as np
import pandas as pd
import pulp

from dtg.config import value
from dtg.dispatch.assets import BESS_LV_BUSBAR, ControlLevel, presence_mask
from dtg.dispatch.battery import heat_reserve_extra, reserve_soc
from dtg.dispatch.optimizer import DTGuardian, aligned, highs_failure, highs_solver
from dtg.dispatch.types import ActionKind
from dtg.schema import STEP
from dtg.simulator.loads import correctly_rounded_hypot
from dtg.simulator.network import (
    FEEDERS,
    VoltageModel,
    bess_feeder_shares,
    feeder_pv_shares,
    load_feeder_shares,
)
from dtg.simulator.renewable import tod_price

OWN_OPTIONS = frozenset({"scenarios", "recourse_steps", "scenario_levels"})
DTG_OPTIONS = frozenset({"use_quantile", "ageing_mode", "fairness_weight"})
SHARED_CATEGORIES = frozenset({"ac", "pump", "ev", "charge", "discharge", "direction"})
LEVEL_MODES = ("stratified", "median")


def scenario_kva(quantiles: dict[float, np.ndarray], levels) -> np.ndarray:
    """Scenario kVA, shape ``(S, n)``, from the quantile function at each scenario's level.

    The quantile function is piecewise linear through the forecast's levels (P10, P50, P90 for every
    shipped forecaster) and extends linearly beyond the outermost levels. Values are clipped at zero kVA.
    At a level equal to a forecast knot the result is that quantile exactly.
    """
    grid = np.asarray(sorted(quantiles), dtype=float)
    if len(grid) < 2:
        raise ValueError("a scenario quantile function needs at least two levels")
    values = np.column_stack([np.asarray(quantiles[q], dtype=float) for q in sorted(quantiles)])
    u = np.asarray(levels, dtype=float)
    j = np.clip(np.searchsorted(grid, u, side="right") - 1, 0, len(grid) - 2)
    lo, hi = values[:, j], values[:, j + 1]
    slope = (hi - lo) / (grid[j + 1] - grid[j])
    return np.maximum(0.0, (lo + slope * (u - grid[j])).T)


def scenario_levels(n: int, seed: int, t, mode: str) -> np.ndarray:
    """One quantile level in (0, 1) per scenario.

    ``stratified`` draws one uniform per equal-probability stratum (a seeded Latin-hypercube draw) keyed by
    the seed and the planning epoch, so the same seed and the same plan time give the same scenarios.
    ``median`` gives every scenario the P50 level (used for the S=1 equivalence check).
    """
    if mode == "median":
        return np.full(n, 0.5)
    rng = np.random.default_rng([int(seed), int(pd.Timestamp(t).value // 10**9)])
    return (rng.permutation(n) + rng.uniform(size=n)) / n


class StochasticMPC(DTGuardian):
    """DT Guardian's controller contract with a scenario-based two-stage MILP in ``solve``."""

    name = "stochastic_mpc"

    def __init__(self, cfg, plant, loadset, params, criterion, ambient_fc, **options):
        unknown = set(options) - OWN_OPTIONS - DTG_OPTIONS
        if unknown:
            raise ValueError(f"stochastic_mpc: unknown options {sorted(unknown)}")
        own = {key: options.pop(key) for key in list(options) if key in OWN_OPTIONS}
        super().__init__(cfg, plant, loadset, params, criterion, ambient_fc, **options)
        self.scenarios = int(own.get("scenarios", value(cfg, "dispatch.stochastic.scenarios")))
        self.recourse_steps = int(own.get("recourse_steps", value(cfg, "dispatch.stochastic.recourse_steps")))
        self.level_mode = str(own.get("scenario_levels", "stratified"))
        if self.scenarios < 1:
            raise ValueError("stochastic_mpc: scenarios must be at least 1")
        if self.recourse_steps < 1:
            raise ValueError("stochastic_mpc: recourse_steps must be at least 1")
        if self.level_mode not in LEVEL_MODES:
            raise ValueError(f"stochastic_mpc: scenario_levels must be one of {LEVEL_MODES}")
        self.scenario_levels_used = None
        self.last_objective = None
        self.last_build = {}
        self.last_problem = None

    def solve(self, obs, forecast, cap, loads, signals):
        """Two-stage scenario MILP. Returns ``(plans, profile, deficit)`` as :meth:`DTGuardian.solve` does.

        ``profile`` is the elementwise maximum over scenarios of the planned kVA. Thermal verification in
        :meth:`DTGuardian.plan` runs on that envelope, which is conservative because the thermal response is
        monotone in loading. Actions are read from the median scenario for recourse steps (the first stage is
        identical in every scenario).
        """
        state, eligible, bau, p_gross, q_base = self.context(obs, forecast, loads)
        index = forecast.index
        n = len(index)
        S = self.scenarios
        heat_alert = signals.heat_alert_mask()
        p_base = p_gross - signals.pv_fc_kw
        norm = correctly_rounded_hypot(p_base, q_base)
        pf = np.divide(
            p_base,
            norm,
            out=np.full(n, value(self.cfg, "dispatch.pf_default")),
            where=norm > 1e-8,
        )
        sign = np.where(pf < 0, -1.0, 1.0)
        pf = np.clip(np.abs(pf), 0.1, 1.0)
        levels = scenario_levels(S, value(self.cfg, "dispatch.solver_seed"), obs.t, self.level_mode)
        self.scenario_levels_used = levels
        kva = scenario_kva(forecast.quantiles, levels)
        sqrt_term = np.sqrt(1 - pf**2)
        base = [kva[s] * pf * sign for s in range(S)]
        q = [kva[s] * sqrt_term for s in range(S)]
        # Endpoint loss: assume rated power in every scenario, never add a control variable.
        for key, f in loads.items():
            if f.controllable and not obs.endpoint_online.get(key, True):
                column = key.split("/")[0]
                worst = np.full(n, f.p_max_kw)
                if f.load_class == "ev_charger":
                    worst *= presence_mask(f, index)
                actual_bau = aligned(self.loadset.p_kw[column], index)
                delta = np.maximum(0, worst - actual_bau)
                for s in range(S):
                    base[s] = base[s] + delta
                    q[s] = q[s] + delta * np.tan(np.arccos(f.pf))

        n1 = max(1, int(value(self.cfg, "dispatch.replan_every_steps")))
        horizon_r = self.recourse_steps

        def shared(k):
            return k < n1 or k >= horizon_r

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
        w = 1.0 / S  # expected cost: equal scenario probabilities

        prob = pulp.LpProblem("stochastic_mpc", pulp.LpMinimize)
        cache: dict = {}

        def var(category, ident, k, s, name, low=0, high=None, binary=False):
            """One decision variable: shared for first-stage/tail steps, per scenario otherwise."""
            if category in SHARED_CATEGORIES and shared(k):
                ck = (category, ident, k)
                suffix = ""
            else:
                ck = (category, ident, k, s)
                suffix = f"_s{s}"
            if ck not in cache:
                cache[ck] = prob.add_variable(
                    f"{name}{suffix}", low, high, cat="Binary" if binary else "Continuous"
                )
            return cache[ck]

        def once(steps, s):
            """Constraints that only involve shared decisions are added in scenario 0 only."""
            return s == 0 or not all(shared(k) for k in steps)

        handles = []
        bess = self.plant.bess
        vmodel = VoltageModel.from_config(self.cfg)
        load_shares = load_feeder_shares(self.loadset, index)[list(FEEDERS)].to_numpy()
        pv_share = feeder_pv_shares(self.cfg)
        pv_fc = np.asarray(signals.pv_fc_kw, dtype=float)
        feeder_keys = {fd: [key for key, lf in eligible.items() if lf.feeder == fd] for fd in FEEDERS}
        tan_of = {key: float(np.tan(np.arccos(lf.pf))) for key, lf in eligible.items()}
        bess_share = (
            bess_feeder_shares(bess.topology, load_feeder_shares(self.loadset, index))[
                list(FEEDERS)
            ].to_numpy()
            if bess
            else np.zeros((n, len(FEEDERS)))
        )
        reverse_cap = float(value(self.cfg, "dispatch.reverse_flow_k")) * float(self.params.rated_kva)
        ageing_lines = self.ageing_lines(index, pf) if self.ageing_mode == "economic" else None
        objective: list = []

        for s in range(S):
            h = {"power": {}, "flags": {}, "deficits": {}, "pnet": [], "qnet": [], "slack": []}
            h["feeder_exprs"] = {}
            h["reverse"], h["voltage"] = {}, {}
            h["charge"], h["discharge"] = [0.0] * n, [0.0] * n
            handles.append(h)
            base_s, q_s = base[s], q[s]
            # Phase 1: asset decisions and their per-asset constraints (same order as DTGuardian).
            for j, (key, f) in enumerate(eligible.items()):
                if f.load_class == "ev_charger":
                    remain = state["ev"][key]["remaining_kwh"]
                    present = presence_mask(f, index) & signals.supply_available
                    power = []
                    for k in range(n):
                        if present[k] and remain > 1e-8:
                            power.append(
                                var(
                                    "ev",
                                    key,
                                    k,
                                    s,
                                    f"ev_{j}_{k}",
                                    0,
                                    min(f.p_max_kw, remain / self.step_hours),
                                )
                            )
                        else:
                            power.append(0.0)
                    h["power"][key] = power
                    future_end = index[-1] + STEP
                    outside = (
                        pd.date_range(future_end, f.deadline, freq=STEP, inclusive="left")
                        if f.deadline > future_end
                        else index[:0]
                    )
                    later_capacity = presence_mask(f, outside).sum() * f.p_max_kw * self.step_hours
                    needed = max(0.0, remain - later_capacity)
                    deficit = prob.add_variable(f"ev_missing_{j}_s{s}", 0)
                    prob += pulp.lpSum(power) * self.step_hours + deficit >= needed
                    capacity = state["ev"][key].get("capacity_remaining_kwh", remain)
                    prob += pulp.lpSum(power) * self.step_hours <= min(remain, capacity)
                    h["deficits"][key] = deficit
                    objective.append(w * weights["unmet"] * deficit)
                    prices = tod_price(index, self.cfg, category="ev").to_numpy()
                    objective.extend(
                        w * weights["energy"] * self.step_hours * prices[k] * power[k] for k in range(n)
                    )
                elif f.control is ControlLevel.DIRECT:
                    allowed = (
                        np.array([f.window[0] <= t.time() < f.window[1] for t in index])
                        & signals.supply_available
                    )
                    flags = [
                        var(
                            "pump",
                            key,
                            k,
                            s,
                            f"pump_{j}_{k}",
                            0,
                            1,
                            True,
                        )
                        if allowed[k]
                        else 0.0
                        for k in range(n)
                    ]
                    power = [flag * f.p_max_kw for flag in flags]
                    h["power"][key] = power
                    for day in index.normalize().unique():
                        positions = np.flatnonzero(index.normalize() == day)
                        used = state["pumps"][key]["run_minutes_today"] if day == obs.t.normalize() else 0.0
                        need = max(0.0, f.daily_run_h * 60 - used)
                        end = day + pd.Timedelta(hours=f.window[1].hour, minutes=f.window[1].minute)
                        later_minutes = max(0.0, float((end - (index[-1] + STEP)) / pd.Timedelta(minutes=1)))
                        required = max(0.0, need - later_minutes)
                        deficit = prob.add_variable(f"pump_missing_{j}_{day.day_of_year}_s{s}", 0)
                        prob += (
                            pulp.lpSum(flags[k] for k in positions) * self.step_minutes + deficit >= required
                        )
                        prob += pulp.lpSum(flags[k] for k in positions) * self.step_minutes <= need
                        h["deficits"][f"{key}/{day.date()}"] = deficit
                        objective.append(w * weights["unmet"] * deficit * f.p_max_kw / 60)
                    objective.extend(
                        w * weights["energy"] * self.step_hours * signals.tod_price[k] * power[k]
                        for k in range(n)
                    )
                else:
                    # Vulnerable cooling is fixed to BAU on heat-alert steps (#97), as in DTGuardian.
                    flags = []
                    for k in range(n):
                        live = (
                            bau[key][k] > 1e-8
                            and signals.supply_available[k]
                            and not (f.vulnerable and heat_alert is not None and heat_alert[k])
                        )
                        if live:
                            flags.append(
                                var(
                                    "ac",
                                    key,
                                    k,
                                    s,
                                    f"ac_{j}_{k}",
                                    0,
                                    1,
                                    True,
                                )
                            )
                        else:
                            flags.append(0.0)
                    h["flags"][key] = flags
                    power = [bau[key][k] * (1 - flags[k]) for k in range(n)]
                    h["power"][key] = power
                    c = state["curtailment"][key]
                    max_steps = int(f.max_curtail_continuous_min / self.step_minutes)
                    prior = int(c["curtailed_continuous_min"] / self.step_minutes)
                    for k in range(n):
                        past = max(0, min(prior, max_steps - k))
                        window = range(max(0, k - max_steps), k + 1)
                        if once(window, s):
                            prob += pulp.lpSum(flags[m] for m in window) + past <= max_steps
                    for day in index.normalize().unique():
                        used = c["curtailed_min_today"] if day == obs.t.normalize() else 0.0
                        positions = np.flatnonzero(index.normalize() == day)
                        if once(positions, s):
                            prob += (
                                pulp.lpSum(flags[k] for k in positions) * self.step_minutes
                                <= f.max_curtail_daily_min - used
                            )
                    burden_penalty = max(0.0, burdens.get(key, [0.0, 0.0])[0] - median)
                    objective.extend(
                        w
                        * (
                            weights["discomfort"] * self.step_hours * bau[key][k]
                            + self.fairness_weight * burden_penalty * self.step_minutes
                        )
                        * flags[k]
                        for k in range(n)
                    )
                    objective.extend(
                        w * weights["energy"] * self.step_hours * signals.tod_price[k] * power[k]
                        for k in range(n)
                    )

            # Phase 2: battery (decisions shared where scheduled; SoC chain per scenario).
            directions = []
            big_m = 0.0
            busbar_no_export = False
            if bess:
                reserve = reserve_soc(bess, forecast, signals, self.cfg)
                reserve_extra = heat_reserve_extra(self.cfg, signals)
                soc = [prob.add_variable(f"soc_{k}_s{s}", bess.soc_min, bess.soc_max) for k in range(n + 1)]
                prob += soc[0] == bess.soc
                critical = self.loadset.meta.loc[self.loadset.meta.critical_bus, "id"].tolist()
                demand = aligned(self.loadset.p_kw[critical].sum(axis=1), index)
                busbar_no_export = bess.topology == BESS_LV_BUSBAR and not bess.allow_export
                big_m = (
                    bess.p_max_kw + float(np.abs(p_gross).max()) + float(np.abs(signals.pv_fc_kw).max()) + 1.0
                )
                for k in range(n):
                    upper = (
                        bess.p_max_kw if bess.topology == BESS_LV_BUSBAR else min(bess.p_max_kw, demand[k])
                    )
                    charge_k = var(
                        "charge",
                        "bess",
                        k,
                        s,
                        f"charge_{k}",
                        0,
                        bess.p_max_kw if signals.supply_available[k] else 0,
                    )
                    discharge_k = var(
                        "discharge",
                        "bess",
                        k,
                        s,
                        f"discharge_{k}",
                        0,
                        upper,
                    )
                    direction = var(
                        "direction",
                        "bess",
                        k,
                        s,
                        f"direction_{k}",
                        0,
                        1,
                        True,
                    )
                    directions.append(direction)
                    h["charge"][k], h["discharge"][k] = charge_k, discharge_k
                    if once((k,), s):
                        prob += charge_k <= bess.p_max_kw * direction
                        prob += discharge_k <= bess.p_max_kw * (1 - direction)
                    prob += (
                        soc[k + 1]
                        == soc[k]
                        + self.step_hours
                        * (bess.eta_charge * charge_k - discharge_k / bess.eta_discharge)
                        / bess.energy_kwh
                    )
                    if signals.supply_available[k]:
                        target = reserve + float(reserve_extra[k])
                        prob += soc[k + 1] >= min(target, bess.soc)
                    else:
                        missing = prob.add_variable(f"critical_missing_{k}_s{s}", 0)
                        prob += discharge_k + missing == demand[k]
                        objective.append(w * weights["unmet_essential"] * self.step_hours * missing)
                    objective.append(
                        w
                        * self.step_hours
                        * (
                            weights["energy"] * signals.tod_price[k] * (charge_k - discharge_k)
                            + weights["degradation"] * (charge_k + discharge_k)
                        )
                    )

            # Phase 3: per-step network, thermal-proxy and ageing constraints for this scenario.
            for k in range(n):
                charge_k = h["charge"][k]
                discharge_k = h["discharge"][k]
                changes = [h["power"][key][k] - bau[key][k] for key in eligible]
                p_expr = base_s[k] + pulp.lpSum(changes) + charge_k - discharge_k
                if bess and busbar_no_export and signals.supply_available[k]:
                    prob += discharge_k <= base_s[k] + pulp.lpSum(changes) + big_m * directions[k]
                q_expr = q_s[k] + pulp.lpSum(
                    (h["power"][key][k] - bau[key][k]) * np.tan(np.arccos(f.pf))
                    for key, f in eligible.items()
                )
                if not signals.supply_available[k]:
                    p_expr, q_expr = pulp.lpSum([]), pulp.lpSum([])
                h["pnet"].append(p_expr)
                h["qnet"].append(q_expr)
                slack = prob.add_variable(f"slack_{k}_s{s}", 0)
                h["slack"].append(slack)
                prob += p_expr <= cap[k] * pf[k] + slack
                prob += -p_expr <= cap[k] * pf[k] + slack
                objective.append(w * weights["slack"] * slack)
                if signals.supply_available[k]:
                    gross = base_s[k] + pv_fc[k]
                    p_feeder, q_feeder = {}, {}
                    for jf, feeder in enumerate(FEEDERS):
                        keys = feeder_keys[feeder]
                        p_feeder[feeder] = (
                            load_shares[k, jf] * gross
                            - pv_share[feeder] * pv_fc[k]
                            + pulp.lpSum(h["power"][key][k] - bau[key][k] for key in keys)
                            + bess_share[k, jf] * (charge_k - discharge_k)
                        )
                        q_feeder[feeder] = load_shares[k, jf] * q_s[k] + pulp.lpSum(
                            (h["power"][key][k] - bau[key][k]) * tan_of[key] for key in keys
                        )
                    h["feeder_exprs"][k] = (p_feeder, q_feeder)
                    reverse = prob.add_variable(f"reverse_flow_slack_{k}_s{s}", 0)
                    prob += -p_expr <= reverse_cap + reverse
                    objective.append(w * weights["slack"] * reverse)
                    h["reverse"][k] = reverse
                    for feeder in FEEDERS:
                        drop = (
                            vmodel.r_ohm[feeder] * p_feeder[feeder] + vmodel.x_ohm[feeder] * q_feeder[feeder]
                        )
                        high = prob.add_variable(f"voltage_high_slack_{k}_{feeder}_s{s}", 0)
                        low = prob.add_variable(f"voltage_low_slack_{k}_{feeder}_s{s}", 0)
                        prob += drop >= vmodel.kappa * (vmodel.source_pu - vmodel.v_max - high)
                        prob += drop <= vmodel.kappa * (vmodel.source_pu - vmodel.v_min + low)
                        objective.append(w * weights["voltage_slack"] * (high + low))
                        h["voltage"][(k, feeder)] = (high, low)
                if ageing_lines is not None:
                    cost = prob.add_variable(f"ageing_cost_{k}_s{s}", 0)
                    for slope, intercept in ageing_lines[k]:
                        prob += cost >= slope * p_expr + intercept
                    objective.append(w * cost)
                else:
                    for segment, (knot, slope) in enumerate(
                        zip(
                            value(self.cfg, "dispatch.ageing_knots"),
                            value(self.cfg, "dispatch.ageing_slopes"),
                            strict=True,
                        )
                    ):
                        excess = prob.add_variable(f"ageing_{segment}_{k}_s{s}", 0)
                        prob += excess >= p_expr - float(knot) * cap[k] * pf[k]
                        objective.append(w * weights["ageing"] * float(slope) * excess)

        prob += pulp.lpSum(objective)
        self.last_problem = prob
        self.last_build = {
            "scenarios": S,
            "first_stage_steps": n1,
            "recourse_steps": horizon_r,
            "variables": len(prob.variables()),
            "binaries": sum(1 for v in prob.variables() if v.cat in (pulp.LpBinary, pulp.LpInteger)),
            "constraints": prob.numConstraints(),
        }
        t_solve = time.perf_counter()
        stats = prob.solve(highs_solver(self.cfg))
        if stats.status != pulp.LpSolveStatus.Optimal:
            raise highs_failure(stats.status, time.perf_counter() - t_solve, self.cfg)
        self.last_objective = float(pulp.value(prob.objective))

        def val(x):
            v = pulp.value(x)
            return 0.0 if v is None else float(v)

        profiles, missing, slack_breach = [], {}, False
        for h in handles:
            profiles.append(correctly_rounded_hypot([val(x) for x in h["pnet"]], [val(x) for x in h["qnet"]]))
            for key, v in h["deficits"].items():
                missing[key] = max(missing.get(key, 0.0), val(v))
            slack_breach = slack_breach or any(val(v) > 1e-5 for v in h["slack"][:4])
        missing = {key: v for key, v in missing.items() if v > 1e-5}
        profile = np.max(np.vstack(profiles), axis=0)
        deficit = ("unmet requirements " + str(missing)) if missing else ""
        if slack_breach:
            deficit += "; thermal slack in next hour"
        m = int(np.argmin(np.abs(levels - 0.5)))
        mh = handles[m]
        labels = self._planned_network(
            index, cap, profiles[m], mh["pnet"], mh["feeder_exprs"], signals, val, vmodel
        )
        rf_breach = [val(h["reverse"][k]) for h in handles for k in range(min(4, n)) if k in h["reverse"]]
        volt_breach = [
            val(v)
            for h in handles
            for k in range(min(4, n))
            for feeder in FEEDERS
            if (k, feeder) in h["voltage"]
            for v in h["voltage"][(k, feeder)]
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
            impact = (val(mh["power"][key][peak]) - bau[key][peak]) / f.pf
            for k, t in enumerate(index):
                if f.control is ControlLevel.OPT_IN:
                    if val(mh["flags"][key][k]) < 0.5:
                        continue
                    kind, kw = ActionKind.CURTAIL, bau[key][k]
                    reason = "thermal headroom / ageing budget; full opt-in circuit"
                    met = None
                else:
                    if f.load_class == "ev_charger" and not physically_present[k]:
                        continue
                    kind, kw = ActionKind.SHIFT, val(mh["power"][key][k])
                    reason = "solar-window price / thermal headroom; scheduled setpoint"
                    met = not any(x.startswith(key) for x in missing)
                alert_step = bool(heat_alert[k]) if heat_alert is not None else False
                action = self.make_action(obs, key, kind, kw, impact, reason, met, heat_alert=alert_step)
                plans[t].append(replace(action, t=t))
        if bess:
            for k, t in enumerate(index):
                c, d = val(mh["charge"][k]), val(mh["discharge"][k])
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
