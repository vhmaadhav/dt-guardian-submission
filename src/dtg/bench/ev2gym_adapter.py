"""DT-Guardian-style rolling-horizon MILP policy for EV2Gym (task #116).

The policy is called inside an EV2Gym episode as ``action = policy.get_action(env)``, the same contract
as EV2Gym's own baselines. Each call reads EV2Gym's state, solves a MILP over the next ``horizon_steps``
steps with PuLP and HiGHS, and returns the first-step charger actions. It is re-solved at every step
(receding horizon), so it reacts to the arrivals, departures and forecast errors that EV2Gym produces.

Conventions are taken from EV2Gym 2.0.0 so the comparison runs on EV2Gym's own physics:

* Charger action ``a`` in [-1, 1] gives charger-side power ``a * max_charge_current * V * sqrt(ph) / 1000``
  kW,
  with ``ph = min(charger phases, EV phases)``, capped by the EV's ``max_ac_charge_power`` (``EV.step``).
* Battery-side energy per step is ``eta_c * P_ch * dt`` (charging) and ``eta_d * P_dis * dt`` (discharging).
  The transformer sees the same battery-side kW (``EV_Charger.step`` sums ``actual_energy * 60 / timescale``).
* Profit is ``sum(E_ch * charge_price + E_dis * discharge_price)`` with EV2Gym's prices (charge price is
  negative). The policy minimises the cost ``-profit`` plus penalties.
* A departing EV is still charged in its departure step (``step <= time_of_departure``).
* Transformer load = metered load and PV for the current step, plus EV2Gym's own forecasts
  (``inflexible_load_forecast``, ``pv_generation_forecast``) for later steps. The limit comes from
  ``Transformer.get_power_limits``, which shows demand-response events only ``notification_of_event_minutes``
  ahead. Overload above the limit (and reverse flow below minus the limit) is a penalised slack, because
  EV2Gym
  records overload rather than curtailing it.

Known gaps against EV2Gym's physics (listed in docs/benchmarks/ev2gym.md): the CC-CV taper
(``transition_soc < 1``) is approximated by a linear bound on the charge rate above the transition SoC (see
``_solve``); and the policy sees only EVs that are connected now, as EV2Gym's online baselines do.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pulp
import yaml

# Relative paths in the shipped EV2Gym configs (e.g. './ev2gym/data/...') are resolved against this directory.
_RELATIVE_KEYS = ("ev_specs_file",)
_NETWORK_KEYS = ("bus_info_file", "branch_info_file")


@dataclass(frozen=True)
class MilpWeights:
    """Penalties in EUR. Ordering only: thermal overload >> unmet energy >> price.

    DT Guardian's dispatcher prices thermal slack far above unserved energy (config/assumptions.yaml,
    ``dispatch.weights.slack`` vs ``unmet``). The same ordering is used here, at 100x instead of about 285x,
    and these values are design choices, not calibrated and not the INR values.
    """

    unmet_eur_per_kwh: float = 5.0  # per kWh short of a departing EV's desired energy
    overload_eur_per_kwh: float = 500.0  # per kWh of transformer excess (kW times step hours)
    fairness_eur: float = 0.0  # weight on the largest relative shortfall across EVs (0 = off)
    throughput_eur_per_kwh: float = 0.0  # battery throughput cost (0 = off, as in EV2Gym's profit)


@dataclass(frozen=True)
class MilpPolicyConfig:
    horizon_steps: int = 96  # 24 h at 15 min, the DT Guardian dispatch horizon
    solver_timeout_s: float = 20.0
    solver_seed: int = 20261207  # dispatch.solver_seed in config/assumptions.yaml
    weights: MilpWeights = field(default_factory=MilpWeights)


def _efficiency(value: Any) -> float:
    """EV2Gym stores efficiencies as a fraction, or as a dict of percentages keyed by current."""
    if isinstance(value, dict):
        return max(float(v) for v in value.values()) / 100.0
    return float(value)


class EV2GymMilpPolicy:
    """Receding-horizon MILP dispatcher, callable as ``policy.get_action(env)``."""

    name = "dt_guardian_milp"
    algo_name = "DT Guardian MILP (rolling, PuLP/HiGHS)"

    def __init__(self, cfg: MilpPolicyConfig | None = None):
        self.cfg = cfg or MilpPolicyConfig()
        self.diagnostics: dict[str, float] = {
            "solves": 0,
            "fallbacks": 0,
            "solve_s_total": 0.0,
            "solve_s_max": 0.0,
            "planned_overload_kwh": 0.0,
        }

    def get_action(self, env) -> np.ndarray:
        t = int(env.current_step)
        action = np.zeros(int(env.number_of_ports))
        horizon = min(self.cfg.horizon_steps, int(env.simulation_length) - t)
        ports = []
        port_index = 0
        for cs in env.charging_stations:
            for port in range(cs.n_ports):
                ev = cs.evs_connected[port]
                if ev is not None and horizon > 0 and ev.time_of_departure >= t:
                    ports.append((port_index, cs, ev))
                port_index += 1
        if not ports:
            return action

        started = time.perf_counter()
        actions = self._solve(env, t, horizon, ports)
        elapsed = time.perf_counter() - started
        self.diagnostics["solves"] += 1
        self.diagnostics["solve_s_total"] += elapsed
        self.diagnostics["solve_s_max"] = max(self.diagnostics["solve_s_max"], elapsed)

        if actions is None:
            # No optimum: charge each EV that is short of its target, as fast as possible.
            self.diagnostics["fallbacks"] += 1
            for idx, _cs, ev in ports:
                action[idx] = 1.0 if ev.current_capacity < ev.desired_capacity - 1e-6 else 0.0
            return action
        for idx, value in actions.items():
            action[idx] = value
        return action

    def _solve(self, env, t: int, horizon: int, ports) -> dict[int, float] | None:
        cfg, w = self.cfg, self.cfg.weights
        dt = float(env.timescale) / 60.0
        v2g = bool(env.config.get("v2g_enabled", True))
        prob = pulp.LpProblem("ev2gym_milp", pulp.LpMinimize)
        objective: list = []
        shortfalls: list = []
        ports_meta: dict[int, dict[str, Any]] = {}
        by_transformer: dict[int, list[int]] = {}

        for idx, cs, ev in ports:
            depart_steps = int(ev.time_of_departure) - t + 1  # steps the EV is present, counted from now
            k_count = min(horizon, depart_steps)
            ph = min(int(cs.phases), int(ev.ev_phases))
            kw_ch = float(cs.max_charge_current) * float(cs.voltage) * math.sqrt(ph) / 1000.0
            kw_dis = (
                abs(float(cs.max_discharge_current)) * float(cs.voltage) * math.sqrt(ph) / 1000.0
                if v2g
                else 0.0
            )
            p_ch_cap = max(0.0, min(float(ev.max_ac_charge_power), kw_ch))
            p_dis_cap = max(0.0, min(abs(float(ev.max_discharge_power)), kw_dis))
            eta_c, eta_d = _efficiency(ev.charge_efficiency), _efficiency(ev.discharge_efficiency)
            cap_now = float(ev.current_capacity)
            desired = float(ev.desired_capacity)
            battery = float(ev.battery_capacity)
            floor = min(float(ev.min_battery_capacity), cap_now)

            pch: list[Any] = []
            pdis: list[Any] = []
            for k in range(k_count):
                pch.append(prob.add_variable(f"pch_{idx}_{k}", 0, p_ch_cap))
                if p_dis_cap > 0:
                    dis_var = prob.add_variable(f"pdis_{idx}_{k}", 0, p_dis_cap)
                    mode = prob.add_variable(f"z_{idx}_{k}", cat="Binary")  # 1 = charge, 0 = discharge
                    prob += pch[k] <= p_ch_cap * mode
                    prob += dis_var <= p_dis_cap * (1 - mode)
                    pdis.append(dis_var)
                else:
                    pdis.append(0.0)

            soc: list[Any] = []
            prev: Any = cap_now
            transition = float(ev.transition_soc)
            for k in range(k_count):
                if transition < 1.0:
                    # CC-CV taper: EV2Gym lowers the charge rate linearly to zero at 100 % SoC above
                    # the transition SoC. One linear bound on the pre-step SoC; full power below it.
                    prob += (1.0 - transition) * pch[k] <= p_ch_cap * (battery - prev) / battery
                s = prob.add_variable(f"soc_{idx}_{k + 1}", floor, battery)
                prob += s == prev + dt * (eta_c * pch[k] - eta_d * pdis[k])
                soc.append(s)
                prev = s

            # Departure target inside the horizon, or what the stay after it can still deliver at full power.
            # Steps after the horizon that still fall inside the episode (EV2Gym stops at simulation_length;
            # charging after that is not in the episode and must not be counted).
            in_episode_stay = min(depart_steps, int(env.simulation_length) - t)
            later_kwh = eta_c * p_ch_cap * dt * max(0, in_episode_stay - horizon)
            shortfall = prob.add_variable(f"short_{idx}", 0)
            prob += shortfall >= desired - soc[-1] - later_kwh
            objective.append(w.unmet_eur_per_kwh * shortfall)
            shortfalls.append((shortfall, max(desired, 1.0)))

            # Economics exactly as EV2Gym profit: battery-side energy times the charge or discharge price.
            for k in range(k_count):
                cost_ch = -float(env.charge_prices[cs.id, t + k])  # EUR/kWh, positive
                rev_dis = float(env.discharge_prices[cs.id, t + k])  # EUR/kWh, positive
                objective.append(dt * (cost_ch * eta_c * pch[k] - rev_dis * eta_d * pdis[k]))
                if w.throughput_eur_per_kwh:
                    objective.append(w.throughput_eur_per_kwh * dt * (eta_c * pch[k] + pdis[k]))

            ports_meta[idx] = {
                "kw_ch": kw_ch,
                "kw_dis": kw_dis,
                "pch": pch,
                "pdis": pdis,
                "net": [(eta_c, eta_d, k) for k in range(k_count)],
            }
            by_transformer.setdefault(int(cs.connected_transformer), []).append(idx)

        overload_vars: list = []
        for tr_index, keys in by_transformer.items():
            tr = env.transformers[tr_index]
            limit = np.asarray(tr.get_power_limits(step=t, horizon=horizon), dtype=float)
            base = np.zeros(horizon)
            base[0] = float(tr.inflexible_load[t]) + float(tr.solar_power[t])  # metered, current step
            for k in range(1, horizon):  # EV2Gym's own forecasts for later steps
                base[k] = float(tr.inflexible_load_forecast[t + k]) + float(tr.pv_generation_forecast[t + k])
            for k in range(horizon):
                flows = []
                for idx in keys:
                    meta = ports_meta[idx]
                    if k < len(meta["pch"]):
                        eta_c, eta_d, _ = meta["net"][k]
                        flows.append(eta_c * meta["pch"][k] - eta_d * meta["pdis"][k])
                if not flows:
                    continue
                flow = pulp.lpSum(flows)
                over = prob.add_variable(f"over_{tr_index}_{k}", 0)
                rev = prob.add_variable(f"rev_{tr_index}_{k}", 0)
                prob += base[k] + flow <= limit[k] + over
                prob += -(base[k] + flow) <= limit[k] + rev
                overload_vars.extend([over, rev])
        if overload_vars:
            objective.append(w.overload_eur_per_kwh * dt * pulp.lpSum(overload_vars))

        if w.fairness_eur and shortfalls:
            worst = prob.add_variable("worst_relative_shortfall", 0)
            for shortfall, scale in shortfalls:
                prob += worst >= shortfall / scale
            objective.append(w.fairness_eur * worst)

        prob += pulp.lpSum(objective)
        stats = prob.solve(
            pulp.HiGHS(
                msg=False,
                threads=1,
                timeLimit=cfg.solver_timeout_s,
                random_seed=cfg.solver_seed,
            )
        )
        if stats.status != pulp.LpSolveStatus.Optimal:
            return None
        self.last_objective = float(pulp.value(prob.objective))

        planned_over = sum(float(pulp.value(v) or 0.0) for v in overload_vars)
        self.diagnostics["planned_overload_kwh"] += planned_over * dt

        result: dict[int, float] = {}
        for idx, meta in ports_meta.items():
            p_ch0 = float(pulp.value(meta["pch"][0]) or 0.0)
            p_dis0 = (
                float(pulp.value(meta["pdis"][0]) or 0.0) if not isinstance(meta["pdis"][0], float) else 0.0
            )
            if p_ch0 > 1e-6 and meta["kw_ch"] > 0:
                result[idx] = min(1.0, p_ch0 / meta["kw_ch"])
            elif p_dis0 > 1e-6 and meta["kw_dis"] > 0:
                result[idx] = max(-1.0, -p_dis0 / meta["kw_dis"])
            else:
                result[idx] = 0.0
        return result


def resolve_config(
    template: str | Path, out_path: str | Path, overrides: dict[str, Any] | None = None
) -> Path:
    """Write a copy of an EV2Gym YAML with relative package paths made absolute and ``overrides`` applied.

    EV2Gym resolves ``./ev2gym/...`` against the current directory, so a config is only portable once its
    data paths are absolute. ``overrides`` replaces top-level keys (for example
    ``number_of_charging_stations``).
    """
    import ev2gym  # lazy: the policy itself does not need the simulator

    package_parent = Path(ev2gym.__file__).resolve().parent.parent
    cfg = yaml.safe_load(Path(template).read_text())
    for key in _RELATIVE_KEYS:
        if isinstance(cfg.get(key), str) and cfg[key].startswith("./"):
            cfg[key] = str(package_parent / cfg[key][2:])
    network = cfg.get("network_info") or {}
    for key in _NETWORK_KEYS:
        if isinstance(network.get(key), str) and network[key].startswith("./"):
            network[key] = str(package_parent / network[key][2:])
    for key, value in (overrides or {}).items():
        if isinstance(value, dict) and isinstance(cfg.get(key), dict):
            cfg[key].update(value)  # nested override, e.g. {"transformer": {"max_power": 30}}
        else:
            cfg[key] = value
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(yaml.safe_dump(cfg, sort_keys=False))
    return out


def make_env(config_path: str | Path, seed: int, **kwargs: Any):
    """Build and reset an EV2Gym environment with an explicit seed (the only reproducible path, see docs)."""
    import warnings

    from ev2gym.models.ev2gym_env import EV2Gym

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        env = EV2Gym(config_file=str(config_path), seed=seed, save_replay=False, save_plots=False, **kwargs)
        env.reset(seed=seed)
    return env


class HighsOfflineOracle:
    """Clairvoyant reference: a perfect-information MILP re-solved at every step from the realised state.

    At step ``t`` it solves over steps ``t .. T-1`` (``T`` = end of episode) with full foresight: the
    charge state of EVs connected now (``current_capacity``), every future arrival and departure in
    ``env.EVs_profiles``, the true transformer load and PV, the true demand-response limits, and prices.
    It applies the first step and re-solves at the next step, so it corrects for EV2Gym's own dynamics
    (minimum charge current, CC-CV taper, current-dependent efficiency), which an open-loop plan cannot.
    Same objective and penalties as :class:`EV2GymMilpPolicy`. It is a HiGHS stand-in for EV2Gym's Gurobi
    oracle, not a copy of it (``ev2gym.baselines.mpc.V2GProfitMax``). One port per station, as in EV2Gym's
    MPC baselines.

    Caveat: the objective includes penalties on EVs that are not yet connected. Realised profit (EV2Gym's
    metric) does not include penalties, so the oracle can spend money on future EVs that realised profit
    does not reward. Compare against the rolling policy on the same metrics and report both.
    """

    name = "offline_optimal_highs"
    algo_name = "Optimal (clairvoyant re-solve, HiGHS re-implementation)"

    def __init__(self, cfg: MilpPolicyConfig | None = None):
        self.cfg = cfg or MilpPolicyConfig()
        self.solves = 0
        self.fallbacks = 0
        self.solve_s = 0.0
        self.status: str | None = None
        self.model_objective: float | None = None  # objective of the most recent solve
        self.first_objective: float | None = None  # objective at the first solve (step 0 when run from reset)

    def get_action(self, env) -> np.ndarray:
        t = int(env.current_step)
        n = int(env.simulation_length)
        action = np.zeros(int(env.number_of_ports))
        if any(cs.n_ports != 1 for cs in env.charging_stations):
            raise ValueError("HighsOfflineOracle assumes one port per charging station")
        if t >= n:
            return action
        started = time.perf_counter()
        result = self._solve(env, t, n)
        self.solve_s += time.perf_counter() - started
        self.solves += 1
        if result is None:
            # No optimum: charge each connected EV that is short of its target, at full rate.
            self.fallbacks += 1
            for cs in env.charging_stations:
                ev = cs.evs_connected[0]
                if ev is not None and ev.current_capacity < ev.desired_capacity - 1e-6:
                    action[cs.id] = 1.0
            return action
        for station, value in result.items():
            action[station] = value
        return action

    @staticmethod
    def _connected_key(ev) -> tuple[int, int]:
        return int(ev.location), int(ev.time_of_arrival)

    def _solve(self, env, t: int, n: int) -> dict[int, float] | None:
        cfg, w = self.cfg, self.cfg.weights
        dt = float(env.timescale) / 60.0
        v2g = bool(env.config.get("v2g_enabled", True))
        connected = {}
        for cs in env.charging_stations:
            ev = cs.evs_connected[0]
            if ev is not None:
                connected[self._connected_key(ev)] = ev

        prob = pulp.LpProblem("ev2gym_clairvoyant", pulp.LpMinimize)
        objective: list = []
        overload_flows: dict[int, dict[int, list]] = {}
        pieces: list[dict[str, Any]] = []

        for j, ev in enumerate(env.EVs_profiles):
            cs = env.charging_stations[int(ev.location)]
            arrive = int(ev.time_of_arrival)
            depart = min(int(ev.time_of_departure), n - 1)
            key = self._connected_key(ev)
            if key in connected:
                live = connected[key]
                start = t
                prev: Any = float(live.current_capacity)
                battery = float(live.battery_capacity)
                eta_c, eta_d = _efficiency(live.charge_efficiency), _efficiency(live.discharge_efficiency)
                transition = float(live.transition_soc)
                floor = min(float(live.min_battery_capacity), float(live.current_capacity))
                desired = float(live.desired_capacity)
                max_ac = float(live.max_ac_charge_power)
                max_dis = abs(float(live.max_discharge_power))
                ph = min(int(cs.phases), int(live.ev_phases))
            else:
                if arrive < t + 1 or arrive > depart:
                    continue  # already gone, never connected (dropped by EV2Gym), or outside the episode
                start = arrive
                prev = float(ev.battery_capacity_at_arrival)
                battery = float(ev.battery_capacity)
                eta_c, eta_d = _efficiency(ev.charge_efficiency), _efficiency(ev.discharge_efficiency)
                transition = float(ev.transition_soc)
                floor = min(float(ev.min_battery_capacity), float(ev.battery_capacity_at_arrival))
                desired = float(ev.desired_capacity)
                max_ac = float(ev.max_ac_charge_power)
                max_dis = abs(float(ev.max_discharge_power))
                ph = min(int(cs.phases), int(ev.ev_phases))
            if depart < start:
                continue
            kw_ch = float(cs.max_charge_current) * float(cs.voltage) * math.sqrt(ph) / 1000.0
            kw_dis = 0.0
            if v2g:
                kw_dis = abs(float(cs.max_discharge_current)) * float(cs.voltage) * math.sqrt(ph) / 1000.0
            p_ch_cap = max(0.0, min(max_ac, kw_ch))
            p_dis_cap = max(0.0, min(max_dis, kw_dis))
            pch: dict[int, Any] = {}
            pdis: dict[int, Any] = {}
            for s in range(start, depart + 1):
                pch[s] = prob.add_variable(f"pch_{j}_{s}", 0, p_ch_cap)
                if p_dis_cap > 0:
                    pdis[s] = prob.add_variable(f"pdis_{j}_{s}", 0, p_dis_cap)
                    mode = prob.add_variable(f"z_{j}_{s}", cat="Binary")
                    prob += pch[s] <= p_ch_cap * mode
                    prob += pdis[s] <= p_dis_cap * (1 - mode)
                else:
                    pdis[s] = 0.0
                if transition < 1.0:
                    prob += (1.0 - transition) * pch[s] <= p_ch_cap * (battery - prev) / battery
                nxt = prob.add_variable(f"soc_{j}_{s}", floor, battery)
                prob += nxt == prev + dt * (eta_c * pch[s] - eta_d * pdis[s])
                prev = nxt
                cost_ch = -float(env.charge_prices[cs.id, s])
                rev_dis = float(env.discharge_prices[cs.id, s])
                objective.append(dt * (cost_ch * eta_c * pch[s] - rev_dis * eta_d * pdis[s]))
                overload_flows.setdefault(s, {}).setdefault(int(cs.connected_transformer), []).append(
                    (eta_c, pch[s], eta_d, pdis[s])
                )
            shortfall = prob.add_variable(f"short_{j}", 0)
            prob += shortfall >= desired - prev
            objective.append(w.unmet_eur_per_kwh * shortfall)
            pieces.append(
                {
                    "station": cs.id,
                    "start": start,
                    "kw_ch": kw_ch,
                    "kw_dis": kw_dis,
                    "pch": pch,
                    "pdis": pdis,
                    "connected": key in connected,
                }
            )

        overload_vars: list = []
        for tr_index, tr in enumerate(env.transformers):
            pmax = float(np.max(tr.max_power))
            events = getattr(tr, "dr_events", []) or []
            for s in range(t, n):
                limit = pmax
                for ev_dr in events:
                    if int(ev_dr["event_start_step"]) <= s <= int(ev_dr["event_end_step"]):
                        limit = pmax - pmax * float(ev_dr["capacity_percentage"]) / 100.0
                base = float(tr.inflexible_load[s]) + float(tr.solar_power[s])
                terms = overload_flows.get(s, {}).get(tr_index, [])
                flow = pulp.lpSum(ec * pc - ed * pd for ec, pc, ed, pd in terms) if terms else 0.0
                over = prob.add_variable(f"over_{tr_index}_{s}", 0)
                rev = prob.add_variable(f"rev_{tr_index}_{s}", 0)
                prob += base + flow <= limit + over
                prob += -(base + flow) <= limit + rev
                overload_vars.extend([over, rev])
        if overload_vars:
            objective.append(w.overload_eur_per_kwh * dt * pulp.lpSum(overload_vars))
        if not objective:
            return {}
        prob += pulp.lpSum(objective)

        stats = prob.solve(
            pulp.HiGHS(
                msg=False,
                threads=1,
                timeLimit=max(cfg.solver_timeout_s, 120.0),
                random_seed=cfg.solver_seed,
            )
        )
        self.status = str(stats.status.name)
        if stats.status != pulp.LpSolveStatus.Optimal:
            return None
        self.model_objective = float(pulp.value(prob.objective))
        if self.first_objective is None:
            self.first_objective = self.model_objective

        result: dict[int, float] = {}
        for piece in pieces:
            if not piece["connected"] or piece["start"] != t:
                continue
            p_ch = float(pulp.value(piece["pch"][t]) or 0.0)
            p_dis = (
                float(pulp.value(piece["pdis"][t]) or 0.0) if not isinstance(piece["pdis"][t], float) else 0.0
            )
            if p_ch > 1e-6 and piece["kw_ch"] > 0:
                result[piece["station"]] = min(1.0, p_ch / piece["kw_ch"])
            elif p_dis > 1e-6 and piece["kw_dis"] > 0:
                result[piece["station"]] = max(-1.0, -p_dis / piece["kw_dis"])
            else:
                result[piece["station"]] = 0.0
        return result
