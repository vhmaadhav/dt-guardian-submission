"""Simulated plant: device state and how each dispatch action changes it (#25, part A).

This docstring is the contract every controller relies on. Change it together with the code.

SYNTHETIC. The plant applies actions to the synthetic loads from :mod:`dtg.simulator.loads`. It has
no physical model of the devices beyond the rules below.

Midday presence option
    Extra FlexLoad.presence_windows permit SHIFT charging during midday dwell.
    BAU still charges only after the original evening arrival; one energy requirement
    is shared by both windows and the next-morning departure. Delivery is capped
    at the session battery capacity; excess requested energy remains unmet.

Time model
    One call to :meth:`Plant.step` per index step ``t``, in increasing order. The index is any ordered
    subset of the 15-minute grid. A jump larger than one step (a gap between design days, for example)
    is a break: the continuous-curtailment counter restarts, as after a non-curtailed step. A plan is
    passed whole; only actions with ``action.t == t`` are applied in that call, the others are
    ignored. An action is a per-step decision: it changes that load in step ``t`` only. A load with no
    action in step ``t`` (or with RESTORE) runs business-as-usual (BAU) in step ``t``. A controller
    that wants a load held down for several steps issues an action for each step.

Load classes (``load_id`` of an action)
    EV sessions are targeted by session id ``<vehicle>/<arrival date>`` (the FlexLoad id). The
    vehicle column id (``EV-01``) is not accepted as an action target. Pumps and opt-in AC circuits
    use their LoadSet column id.

    DIRECT loads (EV sessions, pumps). SHIFT is a setpoint.
        - SHIFT kw: consume ``min(kw, available)`` this step. ``kw`` must be >= 0.
        - CURTAIL kw: consume ``max(0, BAU - kw)`` this step, clipped to ``[0, available]``.
          BAU is the BAU demand of that step (below).
        - RESTORE: consume BAU.
        - available: for an EV session, 0 when the session is not present or its energy is delivered,
          otherwise ``min(charger kW, remaining kWh / step hours)``. For a pump, its rated kW. Pump
          daily run-hours are not a hard stop: pumps may over-run, and the plant only tracks minutes.
        - EV BAU: full charger power while present with energy remaining. Charging ends when the
          need is met or the session departs. Pump BAU: the LoadSet series (run windows).

    OPT_IN circuits (household AC cooling). CURTAIL kw reduces BAU.
        - CURTAIL kw: consume ``BAU - min(kw, BAU)``. Curtailed energy is lost comfort, not deferred.
        - SHIFT is not defined for OPT_IN circuits and raises ValueError.
        - RESTORE: consume BAU.

    BEHAVIOURAL and non-consenting loads have no physical control. DR_REQUEST is accepted for any
    non-T0 load and is logged only.

Validation (ValueError, never applied silently)
    - Unknown load ids, T0 loads (including DR_REQUEST), and non-controllable loads for SHIFT,
      CURTAIL or RESTORE.
    - ``kw`` < 0 for any action.
    - More than one physical action (SHIFT, CURTAIL, RESTORE) on one load in one step. DR_REQUEST may
      accompany a physical action.
    - More than one BESS action in one step, a BESS action without a battery, or a BESS action whose
      ``load_id`` is not the battery id.

Reactive power
    Controlled loads: ``q = p * tan(acos(pf))`` with their LoadSet power factor. Uncontrolled loads
    keep their LoadSet ``q``.

Battery (BESS). ``kw`` is a power setpoint, >= 0. ``dt = step hours``, ``E = energy_kwh``.
    - Grid available, BESS_CHARGE: ``P = min(kw, p_max, (soc_max - soc) * E / (eta_c * dt))``.
      Stored energy is ``P * dt * eta_c``, so ``soc += P * dt * eta_c / E``.
    - Grid available, BESS_DISCHARGE: ``P = min(kw, p_max, (soc - soc_min) * E * eta_d / dt, cap)``.
      Removed energy is ``P * dt / eta_d``, so ``soc -= P * dt / (eta_d * E)``. ``cap`` depends on
      ``Bess.topology``:
        - ``critical_bus`` (default): ``cap`` = critical demand this step. The battery serves the critical
          bus only and never exports.
        - ``lv_busbar``: ``cap`` = ``max(0, gross load - pv_kw)`` this step, where gross load is the sum of
          every load's consumption after control (before the battery) and ``pv_kw`` is the PV output passed
          to :meth:`Plant.step`. The battery can therefore offset any DT load but never takes net DT import
          below zero. With ``allow_export`` true the cap is removed (``p_max`` only): the battery may export.
      The optimiser and the battery baseline use this same cap for the active topology.
    - Outage (both topologies): no charging. The battery islands the critical bus and discharges
      automatically to serve critical demand:
      ``P = min(critical demand, p_max, (soc - soc_min) * E * eta_d / dt)``. No BESS action is needed.
    - ``bess_p_kw`` is positive for discharge and negative for charge (schema convention).
    - DT import (``dt_p_kw``) is ``sum(p_kw) - bess_p_kw``.

DR_REQUEST
    Logged only, with no physical effect in v1. A later issue may model response probability.

Outage (``supply_available`` False)
    - Every main-network load consumes 0. Its BAU demand goes to ``unserved_kw``. EV sessions and pumps
      keep their remaining requirement, because energy is not delivered during the step.
    - Physical actions (SHIFT, CURTAIL, RESTORE) are void for the step and listed in ``notes``.
      Curtailment counters treat the step as not curtailed. A BESS charge action is void.
    - Critical-bus loads (LoadSet ``critical_bus`` True) are served from the battery as above.
      Their demand not served is ``critical_unserved_kw``. Their ``p_kw`` and ``unserved_kw`` are split
      pro rata to BAU. If there is no battery, all critical demand is unserved.
    - This is a first model. The network module (#49) will refine it.

Tracked state (:meth:`Plant.device_states`)
    - EV session: ``energy_delivered_kwh`` (sum of consumption times ``dt``), presence
      (``arrival <= t < departure``), remaining energy.
    - Pump: ``run_minutes_today``. A step adds ``dt_min * consumption / rated kW``. The counter resets
      at local midnight.
    - Opt-in circuit: ``curtailed_min_today`` (steps with any curtailment, times ``dt_min``, reset at local
      midnight), ``curtailed_continuous_min`` (reset by any step without curtailment), and
      ``curtailed_kwh`` (run total, not reset).
    - Battery: ``soc``.

Output decisions
    - ``curtailed_kw`` is the sum of reductions versus BAU caused by CURTAIL actions when supply is
      available. Zero in an outage.
    - ``shifted_kw`` is the sum of ``|consumption - BAU|`` over SHIFT actions, using the realised
      (clipped) setpoint. Zero in an outage.
    - The plant does not enforce curtailment or run-hour limits (``FlexLoad.max_curtail_*``). The
      planner and ``check_actions`` must enforce them. The counters above make that check possible.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from dtg.config import value
from dtg.dispatch.assets import BESS_CRITICAL_BUS, Bess, ControlLevel, FlexLoad, Tier
from dtg.dispatch.types import BESS_KINDS, Action, ActionKind
from dtg.schema import STEP, TZ
from dtg.simulator.import_limit import PumpBudget
from dtg.simulator.loads import LoadSet

EV_LOAD_CLASS = "ev_charger"
BESS_ID = "BESS"
_EPS = 1e-12


def _as_local(moment: Any) -> pd.Timestamp:
    ts = pd.Timestamp(moment)
    if ts.tzinfo is None:
        raise ValueError(f"timestamp {moment} is naive; expected tz {TZ}")
    return ts.tz_convert(TZ)


def bess_from_config(cfg: dict[str, Any]) -> Bess | None:
    """Return the battery described by the ``bess`` section, or None when ``bess.energy_kwh`` is 0."""
    energy = float(value(cfg, "bess.energy_kwh"))
    if energy <= 0:
        return None
    return Bess(
        id=BESS_ID,
        energy_kwh=energy,
        p_max_kw=float(value(cfg, "bess.p_max_kw")),
        soc_min=float(value(cfg, "bess.soc_min")),
        soc_max=float(value(cfg, "bess.soc_max")),
        eta_charge=float(value(cfg, "bess.eta_charge")),
        eta_discharge=float(value(cfg, "bess.eta_discharge")),
        soc=float(value(cfg, "bess.soc_init")),
        topology=str(value(cfg, "bess.topology")),
        allow_export=bool(value(cfg, "bess.allow_export")),
    )


@dataclass(frozen=True)
class StepResult:
    """What happened in one step. Series are indexed by the LoadSet column ids (``Plant.ids``)."""

    t: pd.Timestamp
    supply_available: bool
    bau_kw: pd.Series  # BAU demand per load this step (EV: what full-power charging would draw)
    p_kw: pd.Series  # consumption per load this step (served energy)
    q_kvar: pd.Series
    unserved_kw: pd.Series  # BAU demand not served (outage only; zero when supply is available)
    bess_p_kw: float  # + discharge, - charge
    dt_p_kw: float  # import from the 11 kV side = sum(p_kw) - bess_p_kw
    dt_q_kvar: float
    critical_served_kw: float
    critical_unserved_kw: float
    curtailed_kw: float
    shifted_kw: float
    realised_kw: dict[str, float]  # action load id -> realised change (see module docstring)
    dr_requests: tuple[str, ...]
    notes: tuple[str, ...]
    state: dict[str, Any]
    pump_rejected_kw: dict[str, float] = field(default_factory=dict)
    fixed_infeasible: bool = False


@dataclass
class _Session:
    id: str
    vehicle: str
    arrival: pd.Timestamp
    departure: pd.Timestamp
    need_kwh: float
    charger_kw: float
    delivered_kwh: float = 0.0
    presence_windows: tuple = ()
    capacity_kwh: float | None = None

    @property
    def remaining_kwh(self) -> float:
        return max(0.0, self.need_kwh - self.delivered_kwh)

    def present(self, moment: pd.Timestamp) -> bool:
        return self.arrival <= moment < self.departure or any(
            a <= moment < b for a, b in self.presence_windows
        )


@dataclass
class _Direct:
    p_max_kw: float
    daily_run_h: float | None
    run_minutes_today: float = 0.0


@dataclass
class _Curtailment:
    max_continuous_min: float | None
    max_daily_min: float | None
    curtailed_min_today: float = 0.0
    curtailed_continuous_min: float = 0.0
    curtailed_kwh: float = 0.0


class Plant:
    """Stateful plant over one LoadSet. Call :meth:`step` once per 15-minute step, in order.

    ``bess`` is copied, so the caller's object is not changed. ``step`` must match the LoadSet grid.
    """

    def __init__(self, loadset: LoadSet, bess: Bess | None = None, step: pd.Timedelta = STEP) -> None:
        index = loadset.p_kw.index
        if not isinstance(index, pd.DatetimeIndex) or index.tz is None:
            raise ValueError(f"LoadSet index must be a tz-aware DatetimeIndex in {TZ}")
        if len(index) == 0:
            raise ValueError("LoadSet index is empty")
        index = index.tz_convert(TZ)
        if not index.is_monotonic_increasing or index.has_duplicates:
            raise ValueError("LoadSet index must be sorted and unique")
        if ((index - index.normalize()) % step != pd.Timedelta(0)).any():
            raise ValueError(f"LoadSet index must lie on the {step} grid")
        if list(loadset.p_kw.columns) != list(loadset.q_kvar.columns):
            raise ValueError("LoadSet p_kw and q_kvar columns differ")
        if bess is not None and bess.energy_kwh <= 0:
            raise ValueError("pass bess=None for no battery (energy_kwh must be positive)")

        self.grid_step = step
        self.step_h = float(step / pd.Timedelta(hours=1))
        self.step_min = float(step / pd.Timedelta(minutes=1))
        self._index = index
        self.ids: list[str] = [str(c) for c in loadset.p_kw.columns]
        self._col = {cid: j for j, cid in enumerate(self.ids)}
        self._P = loadset.p_kw.to_numpy(dtype=float)
        self._Q = loadset.q_kvar.to_numpy(dtype=float)
        meta = loadset.meta.set_index("id").reindex(self.ids)
        self._tier = {cid: str(meta.loc[cid, "tier"]) for cid in self.ids}
        self._pf = {cid: float(meta.loc[cid, "pf"]) for cid in self.ids}
        self._critical_ids = [cid for cid in self.ids if bool(meta.loc[cid, "critical_bus"])]

        self._tan = {cid: math.tan(math.acos(self._pf[cid])) for cid in self.ids}
        self._flex: dict[str, FlexLoad] = {f.id: f for f in loadset.flex_loads}
        self._sessions: dict[str, _Session] = {}
        self._vehicles: dict[str, list[str]] = {}
        self._direct: dict[str, _Direct] = {}
        self._curtail: dict[str, _Curtailment] = {}
        for flex in loadset.flex_loads:
            if flex.load_class == EV_LOAD_CLASS:
                if flex.earliest is None or flex.deadline is None or flex.energy_need_kwh is None:
                    raise ValueError(f"{flex.id}: EV session needs earliest, deadline and energy_need_kwh")
                vehicle = flex.id.split("/")[0]
                if vehicle not in self._col:
                    raise ValueError(f"{flex.id}: no LoadSet column for vehicle {vehicle!r}")
                self._sessions[flex.id] = _Session(
                    id=flex.id,
                    vehicle=vehicle,
                    arrival=_as_local(flex.earliest),
                    departure=_as_local(flex.deadline),
                    need_kwh=float(flex.energy_need_kwh),
                    charger_kw=float(flex.p_max_kw),
                    presence_windows=flex.presence_windows,
                    capacity_kwh=flex.energy_capacity_kwh,
                )
                self._vehicles.setdefault(vehicle, []).append(flex.id)
            elif flex.id not in self._col:
                raise ValueError(f"{flex.id}: flex load has no LoadSet column")
            elif flex.control is ControlLevel.DIRECT:
                self._direct[flex.id] = _Direct(p_max_kw=float(flex.p_max_kw), daily_run_h=flex.daily_run_h)
            elif flex.control is ControlLevel.OPT_IN:
                self._curtail[flex.id] = _Curtailment(
                    max_continuous_min=flex.max_curtail_continuous_min,
                    max_daily_min=flex.max_curtail_daily_min,
                )

        controlled = set(self._vehicles) | set(self._direct) | set(self._curtail)
        for cid in self._critical_ids:
            if cid in controlled:
                raise ValueError(f"{cid}: critical-bus loads must be uncontrolled")
        self._uncontrolled_ids = [
            cid for cid in self.ids if cid not in controlled and cid not in self._critical_ids
        ]

        self.bess: Bess | None = replace(bess) if bess is not None else None
        self._last: pd.Timestamp | None = None
        self._day: date | None = None  # local day of the last step; daily counters reset when it changes

    # ------------------------------------------------------------------ public API

    def step(
        self,
        t: Any,
        actions: Sequence[Action],
        supply_available: bool,
        pv_kw: float = 0.0,
        *,
        pump_budget: PumpBudget | None = None,
    ) -> StepResult:
        """Advance the plant one step at ``t`` with the actions for ``t`` and return the result.

        Actions whose ``t`` differs from this step are ignored. ``pv_kw`` is the PV output this step; it
        bounds ``lv_busbar`` battery discharge (net DT import). An optional pump budget
        screens online pump setpoints (including BAU) after other loads are known.
        Offline pumps follow their BAU schedule and count towards fixed demand.
        """
        ts, pos = self._locate(t)
        if self._last is not None and ts != self._last + self.grid_step:
            for circuit in self._curtail.values():
                circuit.curtailed_continuous_min = 0.0
        self._roll_day(ts)
        grid = bool(supply_available)
        physical, bess_actions, dr_ids = self._validate([a for a in actions if a.t == ts])

        m = len(self.ids)
        bau = np.zeros(m)
        p = np.zeros(m)
        q = np.zeros(m)
        unserved = np.zeros(m)
        realised: dict[str, float] = {}
        notes: list[str] = []
        curtailed = 0.0
        shifted = 0.0
        P = self._P[pos]
        Q = self._Q[pos]

        # EV sessions (DIRECT)
        for sid, sess in self._sessions.items():
            j = self._col[sess.vehicle]
            avail = self._ev_available(sess, ts)
            bau_avail = avail if sess.arrival <= ts < sess.departure else 0.0
            bau[j] += bau_avail
            act = physical.get(sid)
            if not grid:
                unserved[j] += bau_avail
                if act is not None:
                    notes.append(f"{sid}: {act.kind.value} void (supply unavailable)")
                    realised[sid] = 0.0
                continue
            cons = bau_avail
            if act is not None:
                if act.kind is ActionKind.SHIFT:
                    cons = min(act.kw, avail)
                    if act.kw > avail + _EPS:
                        notes.append(f"{sid}: setpoint {act.kw:.3f} kW clipped to {avail:.3f} kW")
                    shifted += abs(cons - bau_avail)
                    realised[sid] = cons
                elif act.kind is ActionKind.CURTAIL:
                    cons = max(0.0, bau_avail - act.kw)
                    curtailed += bau_avail - cons
                    realised[sid] = bau_avail - cons
                else:  # RESTORE
                    realised[sid] = 0.0
                if not sess.present(ts):
                    notes.append(f"{sid}: not present at {ts:%H:%M}; action has no energy effect")
            p[j] += cons
            q[j] += cons * self._tan[sess.vehicle]
            sess.delivered_kwh += cons * self.step_h

        rejected: dict[str, float] = {}
        fixed_infeasible = False
        requests = []
        # Pumps and other DIRECT loads (setpoint)
        for did, direct in self._direct.items():
            j = self._col[did]
            bau[j] = P[j]
            act = physical.get(did)
            if not grid:
                unserved[j] += P[j]
                if act is not None:
                    notes.append(f"{did}: {act.kind.value} void (supply unavailable)")
                    realised[did] = 0.0
                continue
            eligible = pump_budget is not None and self._flex[did].load_class == "pump"
            if eligible and did in pump_budget.offline:
                if act is not None:
                    notes.append(f"{did}: {act.kind.value} void (endpoint offline)")
                    realised[did] = 0.0
                    physical.pop(did)
                    act = None
                eligible = False
            cons = P[j]
            if act is not None:
                if act.kind is ActionKind.SHIFT:
                    cons = min(act.kw, direct.p_max_kw)
                    if act.kw > direct.p_max_kw + _EPS:
                        notes.append(f"{did}: setpoint {act.kw:.3f} kW clipped to {direct.p_max_kw:.3f} kW")
                elif act.kind is ActionKind.CURTAIL:
                    cons = max(0.0, P[j] - act.kw)
            if eligible and self._flex[did].controllable and cons > 0:
                requests.append((j, float(cons), float(cons * self._tan[did])))
            else:
                p[j] = cons
                q[j] = cons * self._tan[did]

        # Opt-in AC circuits (CURTAIL only)
        for cid, circuit in self._curtail.items():
            j = self._col[cid]
            bau[j] = P[j]
            act = physical.get(cid)
            reduction = 0.0
            if not grid:
                unserved[j] += P[j]
                if act is not None:
                    notes.append(f"{cid}: {act.kind.value} void (supply unavailable)")
                    realised[cid] = 0.0
                cons = 0.0
            else:
                cons = P[j]
                if act is not None and act.kind is ActionKind.CURTAIL:
                    reduction = min(act.kw, P[j])
                    cons = P[j] - reduction
                    realised[cid] = reduction
                    if act.kw > P[j] + _EPS:
                        notes.append(f"{cid}: curtailment {act.kw:.3f} kW clipped to BAU {P[j]:.3f} kW")
                elif act is not None:  # RESTORE
                    realised[cid] = 0.0
                curtailed += reduction
            p[j] = cons
            q[j] = cons * self._tan[cid]
            if grid and reduction > _EPS:
                circuit.curtailed_min_today += self.step_min
                circuit.curtailed_continuous_min += self.step_min
                circuit.curtailed_kwh += reduction * self.step_h
            else:
                circuit.curtailed_continuous_min = 0.0

        # Uncontrolled main-network loads (no control; DR_REQUEST has no physical effect)
        for cid in self._uncontrolled_ids:
            j = self._col[cid]
            bau[j] = P[j]
            if grid:
                p[j] = P[j]
                q[j] = Q[j]
            else:
                unserved[j] += P[j]

        # Critical bus and battery
        crit_cols = [self._col[cid] for cid in self._critical_ids]
        crit_demand = float(P[crit_cols].sum()) if crit_cols else 0.0
        for j in crit_cols:
            bau[j] = P[j]
        bess_p = 0.0
        if grid:
            for j in crit_cols:
                p[j] = P[j]
                q[j] = Q[j]
            critical_served = crit_demand
            if pump_budget is not None:
                # At this point the arrays contain every fixed load, including offline pumps.
                # A busbar discharge cap depends on the subset, so preview it without mutating SoC.
                def battery_kw(net_kw: float) -> float:
                    cap = self._discharge_cap(crit_demand, net_kw + pv_kw, pv_kw)
                    return self._grid_bess_power(bess_actions[0], cap)

                requests.sort(key=lambda r: self.ids[r[0]])
                admitted, fixed_infeasible = pump_budget.select(
                    float(p.sum()) - pv_kw, float(q.sum()), requests, battery_kw if bess_actions else None
                )
                for j, kw, kvar in requests:
                    if j in admitted:
                        p[j], q[j] = kw, kvar
                    else:
                        rejected[self.ids[j]] = kw

            # Account for actual setpoints only. A rejected SHIFT may still differ from BAU.
            for did, direct in self._direct.items():
                j = self._col[did]
                direct.run_minutes_today += self.step_min * p[j] / direct.p_max_kw
                act = physical.get(did)
                if act is None:
                    continue
                if act.kind is ActionKind.SHIFT:
                    shifted += abs(p[j] - P[j])
                    realised[did] = float(p[j])
                elif act.kind is ActionKind.CURTAIL:
                    curtailed += P[j] - p[j]
                    realised[did] = float(P[j] - p[j])
                else:
                    realised[did] = 0.0
            if self.bess is not None and bess_actions:
                cap = self._discharge_cap(crit_demand, float(p.sum()), pv_kw)
                bess_p = self._grid_bess_action(bess_actions[0], cap, realised, notes)
        else:
            critical_served = self._outage_discharge(crit_demand)
            ratio = critical_served / crit_demand if crit_demand > _EPS else 0.0
            for j in crit_cols:
                p[j] = P[j] * ratio
                q[j] = Q[j] * ratio
                unserved[j] += P[j] * (1.0 - ratio)
            if self.bess is not None:
                self._discharge(critical_served)
                bess_p = critical_served
                for act in bess_actions:
                    if act.kind is ActionKind.BESS_CHARGE:
                        notes.append("BESS charge void (supply unavailable)")
                        realised[self.bess.id] = 0.0
                    else:
                        realised[self.bess.id] = critical_served
        critical_unserved = crit_demand - critical_served

        # DR requests are logged, with no physical effect
        for cid in dr_ids:
            notes.append(f"{cid}: DR_REQUEST logged (no physical effect in v1)")

        self._last = ts
        state = self.device_states(ts)
        return StepResult(
            t=ts,
            supply_available=grid,
            bau_kw=pd.Series(bau, index=self.ids, name="bau_kw"),
            p_kw=pd.Series(p, index=self.ids, name="p_kw"),
            q_kvar=pd.Series(q, index=self.ids, name="q_kvar"),
            unserved_kw=pd.Series(unserved, index=self.ids, name="unserved_kw"),
            bess_p_kw=float(bess_p),
            dt_p_kw=float(p.sum() - bess_p),
            dt_q_kvar=float(q.sum()),
            critical_served_kw=float(critical_served),
            critical_unserved_kw=float(critical_unserved),
            curtailed_kw=float(curtailed),
            shifted_kw=float(shifted),
            realised_kw=realised,
            dr_requests=tuple(dr_ids),
            notes=tuple(notes),
            state=state,
            pump_rejected_kw=rejected,
            fixed_infeasible=fixed_infeasible,
        )

    def device_states(self, t: Any | None = None) -> dict[str, Any]:
        """Return the tracked state, with presence and availability evaluated at ``t``.

        ``t`` defaults to the next step (the first index step before any call to :meth:`step`).
        Counters belonging to a different local day than ``t`` are reported as zero.
        """
        ts = self._next_time() if t is None else _as_local(t)
        same_day = self._day == ts.date()
        ev = {
            sid: {
                "vehicle_id": s.vehicle,
                "present": s.present(ts),
                "arrival": s.arrival,
                "presence_windows": s.presence_windows,
                "departure": s.departure,
                "energy_need_kwh": s.need_kwh,
                "energy_delivered_kwh": s.delivered_kwh,
                "remaining_kwh": s.remaining_kwh,
                "capacity_remaining_kwh": max(0.0, s.capacity_kwh - s.delivered_kwh)
                if s.capacity_kwh is not None
                else s.remaining_kwh,
                "charger_kw": s.charger_kw,
                "available_kw": self._ev_available(s, ts),
            }
            for sid, s in self._sessions.items()
        }
        pumps = {
            did: {
                "p_max_kw": d.p_max_kw,
                "daily_run_h": d.daily_run_h,
                "run_minutes_today": d.run_minutes_today if same_day else 0.0,
            }
            for did, d in self._direct.items()
        }
        curtailment = {
            cid: {
                "max_curtail_continuous_min": c.max_continuous_min,
                "max_curtail_daily_min": c.max_daily_min,
                "curtailed_min_today": c.curtailed_min_today if same_day else 0.0,
                "curtailed_continuous_min": c.curtailed_continuous_min,
                "curtailed_kwh": c.curtailed_kwh,
            }
            for cid, c in self._curtail.items()
        }
        bess = None
        if self.bess is not None:
            bess = {
                "id": self.bess.id,
                "soc": self.bess.soc,
                "energy_kwh": self.bess.energy_kwh,
                "p_max_kw": self.bess.p_max_kw,
                "soc_min": self.bess.soc_min,
                "soc_max": self.bess.soc_max,
            }
        return {"t": ts, "ev": ev, "pumps": pumps, "curtailment": curtailment, "bess": bess}

    # ------------------------------------------------------------------ internals

    def _locate(self, t: Any) -> tuple[pd.Timestamp, int]:
        ts = _as_local(t)
        pos = int(self._index.get_indexer([ts])[0])
        if pos < 0:
            raise ValueError(f"{ts} is not a step of the LoadSet index")
        if self._last is not None and ts <= self._last:
            raise ValueError(f"steps must be in increasing order: last step {self._last}, got {ts}")
        return ts, pos

    def _next_time(self) -> pd.Timestamp:
        if self._last is None:
            return self._index[0]
        return self._last + self.grid_step

    def _roll_day(self, ts: pd.Timestamp) -> None:
        day = ts.date()
        if self._day == day:
            return
        for direct in self._direct.values():
            direct.run_minutes_today = 0.0
        for circuit in self._curtail.values():
            circuit.curtailed_min_today = 0.0
        self._day = day

    def _ev_available(self, sess: _Session, moment: pd.Timestamp) -> float:
        if not sess.present(moment):
            return 0.0
        remaining = sess.remaining_kwh
        if sess.capacity_kwh is not None:
            remaining = min(remaining, max(0.0, sess.capacity_kwh - sess.delivered_kwh))
        if remaining <= _EPS:
            return 0.0
        return min(sess.charger_kw, remaining / self.step_h)

    def _validate(self, acts: list[Action]) -> tuple[dict[str, Action], list[Action], list[str]]:
        physical: dict[str, Action] = {}
        bess_actions: list[Action] = []
        dr_ids: list[str] = []
        for act in acts:
            if not act.kw >= 0:
                raise ValueError(f"{act.load_id}: kw must be >= 0, got {act.kw}")
            if act.kind in BESS_KINDS:
                if self.bess is None:
                    raise ValueError("BESS action given but the plant has no battery")
                if act.load_id != self.bess.id:
                    raise ValueError(f"BESS actions target {self.bess.id!r}, got {act.load_id!r}")
                bess_actions.append(act)
                continue
            if act.load_id in self._sessions:
                column = self._sessions[act.load_id].vehicle
            elif act.load_id in self._col:
                column = act.load_id
            else:
                raise ValueError(f"action {act.kind.value} targets unknown load {act.load_id!r}")
            if self._tier[column] == Tier.T0.name:
                raise ValueError(f"{act.load_id}: T0 loads are never targeted by actions")
            if act.kind is ActionKind.DR_REQUEST:
                dr_ids.append(act.load_id)
                continue
            if act.load_id not in self._sessions and act.load_id in self._vehicles:
                raise ValueError(
                    f"{act.load_id}: name the EV session id (one of {self._vehicles[act.load_id]})"
                )
            flex = self._flex.get(act.load_id)
            if flex is None or not flex.controllable:
                raise ValueError(f"{act.load_id}: {act.kind.value} needs a controllable load")
            if act.kind is ActionKind.SHIFT and flex.control is ControlLevel.OPT_IN:
                raise ValueError(f"{act.load_id}: SHIFT is a setpoint for DIRECT loads; use CURTAIL")
            if act.load_id in physical:
                raise ValueError(f"{act.load_id}: more than one physical action in one step")
            physical[act.load_id] = act
        if len(bess_actions) > 1:
            raise ValueError("more than one BESS action in one step")
        return physical, bess_actions, dr_ids

    def _deliverable_kw(self) -> float:
        """Largest power the battery can deliver to the critical bus this step (energy and p_max)."""
        assert self.bess is not None
        energy = (self.bess.soc - self.bess.soc_min) * self.bess.energy_kwh * self.bess.eta_discharge
        return min(self.bess.p_max_kw, max(0.0, energy / self.step_h))

    def _outage_discharge(self, critical_demand: float) -> float:
        if self.bess is None or critical_demand <= _EPS:
            return 0.0
        return min(critical_demand, self._deliverable_kw())

    def _discharge(self, power_kw: float) -> None:
        """Remove the battery energy for ``power_kw`` delivered over one step."""
        assert self.bess is not None
        bess = self.bess
        if power_kw <= 0:
            return
        bess.soc -= power_kw * self.step_h / (bess.eta_discharge * bess.energy_kwh)
        bess.soc = min(max(bess.soc, bess.soc_min), bess.soc_max)

    def _discharge_cap(self, critical_demand: float, gross_kw: float, pv_kw: float) -> float:
        """Largest discharge (kW) the active topology allows this step with grid available."""
        assert self.bess is not None
        if self.bess.topology == BESS_CRITICAL_BUS:
            return critical_demand
        if self.bess.allow_export:
            return math.inf
        return max(0.0, gross_kw - pv_kw)

    def _grid_bess_power(self, act: Action, discharge_cap_kw: float) -> float:
        """Signed AC power for a grid action, without changing stored energy."""
        assert self.bess is not None
        bess = self.bess
        if act.kind is ActionKind.BESS_CHARGE:
            limit = (bess.soc_max - bess.soc) * bess.energy_kwh / (bess.eta_charge * self.step_h)
            return -min(act.kw, bess.p_max_kw, max(0.0, limit))
        return min(act.kw, self._deliverable_kw(), discharge_cap_kw)

    def _grid_bess_action(
        self, act: Action, discharge_cap_kw: float, realised: dict[str, float], notes: list[str]
    ) -> float:
        """Apply one BESS action with supply available. Returns the signed power (+ discharge)."""
        assert self.bess is not None
        bess = self.bess
        signed = self._grid_bess_power(act, discharge_cap_kw)
        power = abs(signed)
        if act.kw > power + _EPS:
            kind = "charge" if act.kind is ActionKind.BESS_CHARGE else "discharge"
            notes.append(f"{bess.id}: {kind} {act.kw:.3f} kW clipped to {power:.3f} kW")
        if act.kind is ActionKind.BESS_CHARGE:
            bess.soc += power * self.step_h * bess.eta_charge / bess.energy_kwh
            bess.soc = min(max(bess.soc, bess.soc_min), bess.soc_max)
        else:
            self._discharge(power)
        realised[bess.id] = signed
        return signed
