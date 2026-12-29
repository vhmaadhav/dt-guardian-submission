"""Independent physical and permission checks for completed in-memory simulations.

The reference inputs are the resolved configuration, exogenous series, asset register
and fault windows. Neither the mutable plant state nor the runner's summaries enter
the replay. A coherent trace can still contain a genuine overload or unmet demand.
"""

import math
from collections import defaultdict

import numpy as np

from dtg.config import value
from dtg.dispatch.assets import ControlLevel, Tier
from dtg.dispatch.types import BESS_KINDS, ActionKind
from dtg.schema import STEP
from dtg.simulator.run import ScenarioRun
from dtg.thermal.model import ThermalParams

_HOURS = STEP.total_seconds() / 3600
_TOL = 1e-8


def _number(data, field, t):
    raw = data.get(field)
    if not isinstance(raw, (float, int, np.number)) or not math.isfinite(raw):
        raise ValueError(f"{t}: missing or nonfinite {field} ({raw!r})")
    return float(raw)


def _check(data, field, expected, t):
    actual = _number(data, field, t)
    if not math.isfinite(expected) or not math.isclose(actual, expected, rel_tol=1e-9, abs_tol=_TOL):
        raise ValueError(f"{t}: {field} was {actual}, expected {expected}")


def _commands(run):
    """Cross-check labels against real asset permissions and the raw link-loss windows."""
    by_step = defaultdict(dict)
    meta = run.loads.meta.set_index("id").to_dict("index")
    for event in run.events:
        if event.type != "ACTION":
            continue
        t, a = event.t, event.payload
        key = a.get("load_id")
        kind = ActionKind(a.get("kind"))
        if t not in run.index or key in by_step[t]:
            raise ValueError(f"{t}: duplicate or out-of-trace ACTION for {key}")
        if _number(a, "kw", t) < 0:
            raise ValueError(f"{t}: negative command for {key}")
        realised = _number(a, "realised_kw", t)
        if kind in BESS_KINDS:
            if key != "BESS" or value(run.cfg, "bess.energy_kwh") <= 0:
                raise ValueError(f"{t}: invalid battery target {key}")
        else:
            asset = meta.get(str(key).split("/")[0])
            flex = run.flex.get(key)
            if asset is None:
                raise ValueError(f"{t}: unknown asset {key}")
            for tier in (asset["tier"], flex.tier.name if flex else None, a.get("tier")):
                if tier in (Tier.T0.name, Tier.T1.name):
                    raise ValueError(f"{t}: protected {tier} target {key}")
            if flex is None or a.get("tier") != flex.tier.name or asset["tier"] != flex.tier.name:
                raise ValueError(f"{t}: invalid asset or tier for {key}")
            if kind == ActionKind.DR_REQUEST:
                _check(a, "realised_kw", 0.0, t)
                continue
            if not flex.consent or not asset["consent"]:
                raise ValueError(f"{t}: missing consent for {key}")
            if flex.control == ControlLevel.BEHAVIOURAL or asset["control"] != flex.control.value:
                raise ValueError(f"{t}: unauthorized control of {key}")
            if kind == ActionKind.SHIFT and flex.control != ControlLevel.DIRECT:
                raise ValueError(f"{t}: setpoint on non-direct load {key}")
            if realised < -_TOL or realised > a["kw"] + _TOL:
                raise ValueError(f"{t}: invalid realised_kw for {key}")
        if any(
            start <= t < end and scope == f"endpoint:{key}" for start, end, scope in run.schedule.comms_loss
        ):
            raise ValueError(f"{t}: offline endpoint {key}")
        by_step[t][key] = a
    return by_step


def _consumption(command, default_kw, available_kw, t):
    """A SHIFT records delivered power, a CURTAIL records only the reduction."""
    if command is None:
        return default_kw
    if command["kind"] == ActionKind.SHIFT.value:
        actual = realised = min(command["kw"], available_kw)
    elif command["kind"] == ActionKind.CURTAIL.value:
        realised = min(command["kw"], default_kw)
        actual = default_kw - realised
    else:  # RESTORE
        actual, realised = default_kw, 0.0
    _check(command, "realised_kw", realised, f"{t} {command['load_id']}")
    return actual


def _ev_delivery(run, actions, supply):
    """Replay each session's observed slots, even when its departure falls outside the trace."""
    p, q = np.zeros((2, run.n_steps))
    # Also visit explicit commands outside the arrival interval. Only a SHIFT
    # in a declared extra dwell window can deliver energy at those times.
    commanded = defaultdict(set)
    for t, commands in actions.items():
        for key in commands:
            if key != "BESS" and run.flex[key].load_class == "ev_charger":
                commanded[key].add(run.index.get_loc(t))
    for ev in run.flex.values():
        if ev.load_class != "ev_charger":
            continue
        need = _number(vars(ev), "energy_need_kwh", ev.id)
        rate = _number(vars(ev), "p_max_kw", ev.id)
        if need < 0 or rate <= 0:
            raise ValueError(f"{ev.id}: invalid EV energy or charger rating")
        if ev.energy_capacity_kwh is not None:
            need = min(need, _number(vars(ev), "energy_capacity_kwh", ev.id))
        first = run.index.searchsorted(ev.earliest)
        last = run.index.searchsorted(ev.deadline)
        tan_phi = math.tan(math.acos(ev.pf))
        # Missing timestamps contribute no energy. The same budget spans all
        # observed windows, including the overnight interval after a midday shift.
        for i in sorted(commanded[ev.id].union(range(first, last))):
            t = run.index[i]
            standard = first <= i < last
            present = standard or any(start <= t < end for start, end in ev.presence_windows)
            available = min(rate, max(0.0, need) / _HOURS) if supply[i] and present else 0.0
            default = available if standard else 0.0
            actual = _consumption(actions.get(t, {}).get(ev.id), default, available, t)
            need -= actual * _HOURS
            p[i] += actual
            q[i] += actual * tan_phi
    return p, q


def _thermal(run, kva, initial_kva):
    """Evaluate the closed form of each constant-input Euler response at every substep."""
    p = ThermalParams.from_config(run.cfg)
    taus = np.array([p.k11 * p.tau_o_min, p.k22 * p.tau_w_min, p.tau_o_min / p.k22])
    minutes = 60 * _HOURS
    count = math.ceil(minutes / min(1.0, 0.5 * min(taus)) - 1e-9)
    # x(j) = target + (x(0) - target) * (1 - dt/tau)**j for all three states.
    decay = (1 - minutes / (count * taus)) ** np.arange(1, count + 1)[:, None]

    def target(load, ambient):
        k = load / p.rated_kva
        losses = (1 + p.r_loss_ratio * k**2) / (1 + p.r_loss_ratio)
        oil = ambient + p.delta_theta_or_k * losses**p.x_oil_exp
        gradient = p.delta_theta_hr_k * k**p.y_winding_exp
        return np.array([oil, p.k21 * gradient, (p.k21 - 1) * gradient])

    life = 0.0
    for i, (t, row) in enumerate(zip(run.index, run.rows, strict=True)):
        ambient = float(run.ambient.iloc[i])
        if i == 0 or t - run.index[i - 1] != STEP:
            state = target(initial_kva[i], ambient)
        goal = target(kva[i], ambient)
        trajectory = goal + (state - goal) * decay
        state = trajectory[-1]
        hot = trajectory[:, 0] + trajectory[:, 1] - trajectory[:, 2]
        if p.paper == "upgraded":
            ageing = np.exp(15000 / 383 - 15000 / (hot + 273))
        else:
            ageing = np.exp2((hot - 98) / 6)
        life += float(ageing.mean()) * _HOURS
        _check(row, "dt_kva_pu", kva[i] / p.rated_kva, t)
        _check(row, "top_oil_c", state[0], t)
        _check(row, "hot_spot_c", hot[-1], t)
        _check(row, "rel_ageing", ageing[-1], t)
        _check(row, "loss_of_life_h", life, t)


def _battery(run, actions, supply, demand, net_kw):
    """Account in stored kWh, starting with configured energy rather than the first logged SoC."""
    cfg = run.cfg
    names = ("energy_kwh", "soc_init", "soc_min", "soc_max", "eta_charge", "eta_discharge", "p_max_kw")
    spec = {name: value(cfg, f"bess.{name}") for name in names}
    capacity, initial, low, high, charge, discharge, limit = (_number(spec, name, "bess") for name in names)
    if capacity < 0 or not (0 <= low <= initial <= high <= 1) or low == high:
        raise ValueError("invalid battery capacity or SoC limits")
    if not (0 < charge <= 1 and 0 < discharge <= 1 and (limit > 0 or capacity == limit == 0)):
        raise ValueError("invalid battery efficiency or power limit")
    stored = capacity * initial
    for i, (t, row) in enumerate(zip(run.index, run.rows, strict=True)):
        command = actions.get(t, {}).get("BESS")
        available = max(0.0, stored - capacity * low) * discharge / _HOURS
        room = max(0.0, capacity * high - stored) / (charge * _HOURS)
        power = 0.0
        if not supply[i]:
            power = min(demand[i], limit, available)
        elif command:
            if command["kind"] == ActionKind.BESS_CHARGE.value:
                power = -min(command["kw"], limit, room)
            else:
                power = min(command["kw"], limit, available)
                if value(cfg, "bess.topology") == "critical_bus":
                    power = min(power, demand[i])
                elif not value(cfg, "bess.allow_export"):
                    power = min(power, max(0.0, net_kw[i]))
        if command:
            _check(command, "realised_kw", power, t)
        _check(row, "bess_p_kw", power, t)
        stored -= _HOURS * (power / discharge if power > 0 else power * charge)
        if capacity:
            _check(row, "bess_soc", stored / capacity, t)
        elif row.get("bess_soc") is not None:
            raise ValueError(f"{t}: unexpected bess_soc without battery")
        # Checking each shortfall against exogenous demand protects every EENS sum or subwindow.
        served = demand[i] if supply[i] else power
        _check(row, "critical_served_kw", served, t)
        _check(row, "critical_unserved_kw", demand[i] - served, t)


def audit_trace(run: ScenarioRun) -> None:
    """Raise ValueError on a corrupt trace. The complete ScenarioRun retains the original inputs."""
    if not run.rows or len(run.rows) != len(run.index) or len(run.rows) != run.n_steps:
        raise ValueError("incomplete trace length")
    loads = run.loads
    if not all(s.index.equals(run.index) for s in (loads.p_kw, loads.q_kvar, run.ambient, run.pv)):
        raise ValueError("trace and source timestamps differ")
    actions = _commands(run)
    supply = np.ones(run.n_steps, dtype=bool)
    for start, end in run.schedule.outages:
        supply[(run.index >= start) & (run.index < end)] = False
    critical = loads.meta.loc[loads.meta.critical_bus, "id"]
    demand = loads.p_kw[critical].to_numpy().sum(axis=1)
    if not np.isfinite(demand).all() or (demand < 0).any():
        raise ValueError("invalid critical demand")

    # Replace the original EV schedules with the independent per-session replay.
    pv = run.pv.to_numpy()
    bau_p = loads.p_kw.to_numpy().sum(axis=1) - pv
    bau_q = loads.q_kvar.to_numpy().sum(axis=1)
    bau = np.hypot(bau_p, bau_q)
    net_p = loads.p_kw.drop(columns=run.ev_ids).to_numpy().sum(axis=1) - pv
    net_q = loads.q_kvar.drop(columns=run.ev_ids).to_numpy().sum(axis=1)
    ev_p, ev_q = _ev_delivery(run, actions, supply)
    for i, (t, row) in enumerate(zip(run.index, run.rows, strict=True)):
        if row.get("supply_available") is not bool(supply[i]):
            raise ValueError(f"{t}: supply_available disagrees with outage windows")
        # Headroom is absent on rule-only runs, feeder voltage is undefined in
        # an outage, and the OpenDSS columns are optional on every step.
        for field in (
            "ambient_fc_c",
            "fc_p10_kva",
            "fc_p50_kva",
            "fc_p90_kva",
            "tod_price_inr_kwh",
            "curtailed_kw",
            "shifted_kw",
            "unserved_kw",
            "flex_kw",
            "reverse_flow_kw",
        ):
            _number(row, field, t)
        if run.needs_headroom:
            _number(row, "headroom_kva", t)
            _number(row, "headroom_kva_applied", t)
        if supply[i]:
            _number(row, "v_proxy_min_pu", t)
            _number(row, "v_proxy_max_pu", t)
        _check(row, "ambient_c", run.ambient.iloc[i], t)
        _check(row, "pv_kw", pv[i] if supply[i] else 0.0, t)
        _check(row, "bau_kva", bau[i], t)
        _check(row, "bau_p_kw", bau_p[i], t)
        _check(row, "ev_kw", ev_p[i], t)
        if not supply[i]:
            for key, command in actions.get(t, {}).items():
                if key != "BESS":
                    _check(command, "realised_kw", 0.0, t)
            net_p[i] = net_q[i] = 0.0
            continue
        net_p[i] += ev_p[i]
        net_q[i] += ev_q[i]
        for key, command in actions.get(t, {}).items():
            if key == "BESS" or run.flex[key].load_class == "ev_charger":
                continue
            default = loads.p_kw.at[t, key]
            delta = _consumption(command, default, run.flex[key].p_max_kw, t) - default
            net_p[i] += delta
            net_q[i] += delta * math.tan(math.acos(run.flex[key].pf))

    _battery(run, actions, supply, demand, net_p)
    for i, (t, row) in enumerate(zip(run.index, run.rows, strict=True)):
        if supply[i]:
            net_p[i] -= row["bess_p_kw"]
        _check(row, "dt_p_kw", net_p[i], t)
        _check(row, "dt_q_kvar", net_q[i], t)
        _check(row, "dt_kva", math.hypot(net_p[i], net_q[i]), t)
    _thermal(run, np.hypot(net_p, net_q), np.where(supply, bau, 0.0))
