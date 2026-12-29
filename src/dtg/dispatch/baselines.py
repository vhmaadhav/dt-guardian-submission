"""Baseline controllers for the scenario runner (#25 part A, #54; roster rotation for the P0 fairness study).

Every baseline implements the :class:`dtg.dispatch.types.Controller` contract. None of them uses the
DT Guardian optimiser, its forecast or its thermal headroom: they are comparators for the headline
table. The tier rules are the same as DT Guardian's:

- only loads that are ``controllable``, consenting and tier T2 or T3 are ever targeted
  (:func:`dtg.dispatch.assets.eligible_assets`); T0 and T1 loads, behavioural loads and
  non-consenting loads are never acted on;
- an action is issued per step (plant contract). A load with no action in a step runs BAU, so a load
  that must stay held down is re-issued every step;
- opt-in curtailment is checked against the plant counters (``max_curtail_*``) before it is issued.

The parameters live in ``config/assumptions.yaml`` under ``baselines``. Each baseline takes no
options beyond those, and rejects any it is given.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from dtg.config import value
from dtg.dispatch.assets import (
    BESS_CRITICAL_BUS,
    ControlLevel,
    FlexLoad,
    Tier,
    eligible_assets,
    presence_mask,
)
from dtg.dispatch.fairness import BurdenTracker
from dtg.dispatch.types import Action, ActionKind, Escalation, Observation, Plan, Signals, WhyRecord
from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP
from dtg.simulator.plant import EV_LOAD_CLASS
from dtg.simulator.renewable import renewable_window, tod_price

PUMP_LOAD_CLASS = "pump"
STEP_MIN = float(STEP / pd.Timedelta(minutes=1))
STEP_H = STEP_MIN / 60.0


class NoControl:
    """Never acts. Every load runs business-as-usual, so the run is the uncontrolled reference."""

    name = "no_control"
    needs_headroom = False

    def plan(
        self,
        obs: Observation,
        forecast: QuantileForecast,
        headroom_kva: np.ndarray,
        loads: dict[str, FlexLoad],
        signals: Signals,
    ) -> Plan:
        del forecast, headroom_kva, loads, signals
        return Plan(
            t0=pd.Timestamp(obs.t), actions=[], escalations=[], solver_status="optimal", solve_time_s=0.0
        )


def _empty(t: pd.Timestamp, escalations: list[Escalation] | None = None) -> Plan:
    return Plan(pd.Timestamp(t), [], list(escalations or []), "optimal", 0.0)


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def _cheapest_steps(
    load: FlexLoad, index: pd.DatetimeIndex, need_kwh: float, supply: np.ndarray, cheap: np.ndarray, price
) -> np.ndarray:
    """Steps at which an EV delivers ``need_kwh`` at full charger power, cheapest first.

    Eligible steps (``cheap``) are used first, ordered by EV price and then by time. Other present
    steps are used only when the eligible ones cannot meet the need before departure, earliest first.
    Steps with supply unavailable or without presence are never chosen.
    """
    present = np.asarray(presence_mask(load, index), dtype=bool) & supply
    order = sorted(np.flatnonzero(present), key=lambda k: (not cheap[k], float(price[k]), int(k)))
    chosen = np.zeros(len(index), dtype=bool)
    delivered = 0.0
    per_step = load.p_max_kw * STEP_H
    for k in order:
        if delivered >= need_kwh - 1e-9:
            break
        chosen[k] = True
        delivered += per_step
    return chosen


class _Baseline:
    """Shared constructor and bookkeeping for the rule-based baselines."""

    name = "baseline"
    needs_headroom = False
    uses_optimiser = False

    def __init__(self, cfg, plant, loadset, params, criterion, ambient_fc, **options):
        del criterion, ambient_fc
        if options:
            raise ValueError(f"{self.name} takes no params, got {sorted(options)}")
        self.cfg, self.plant, self.loadset = cfg, plant, loadset
        self.rated_kva = float(params.rated_kva)
        self.all_flex = {f.id: f for f in loadset.flex_loads}
        self.burden = BurdenTracker()

    def record(self, t, result) -> None:
        """Rolling seven-day burden of realised opt-in curtailment, as DT Guardian records it."""
        for key, reduction in result.realised_kw.items():
            f = self.all_flex.get(key)
            if f and f.control is ControlLevel.OPT_IN and reduction > 1e-8 and result.supply_available:
                self.burden.add(t, key, STEP_MIN, reduction * STEP_H)

    def _action(
        self,
        state: dict,
        t: pd.Timestamp,
        key: str,
        kind: ActionKind,
        kw: float,
        impact: float,
        reason: str,
        requirement: str | None = None,
        met: bool | None = None,
    ) -> Action:
        flex = self.all_flex[key]
        curtailed_today = {
            k: state["curtailment"].get(k, {}).get("curtailed_min_today", 0.0)
            for k, f in self.all_flex.items()
            if f.tier == flex.tier and f.control is ControlLevel.OPT_IN
        }
        median = float(np.median(list(curtailed_today.values()))) if curtailed_today else 0.0
        burden = state["curtailment"].get(key, {}).get("curtailed_min_today", 0.0)
        why = WhyRecord(key, flex.tier, reason, float(impact), requirement, burden, median, met)
        return Action(t, key, kind, max(0.0, float(kw)), why)

    def _bess_action(
        self, t: pd.Timestamp, kind: ActionKind, kw: float, impact: float, reason: str
    ) -> Action:
        bess_id = self.plant.bess.id
        why = WhyRecord(
            bess_id, Tier.T3, reason, float(impact), "critical-bus outage reserve", 0.0, 0.0, None
        )
        return Action(t, bess_id, kind, max(0.0, float(kw)), why)


class FixedThreshold(_Baseline):
    """Reactive comparator. Above a fixed measured limit: defer EVs, then curtail AC circuits.

    Uses the measured DT kVA only (no forecast, no thermal model). EVs are deferred most slack first,
    and only when the energy still fits in the later present steps. AC circuits are curtailed lowest
    rolling burden first, within the curtailment limits, until the estimate is under the limit.
    Without an action a load runs BAU.
    """

    name = "fixed_threshold"

    def __init__(self, cfg, plant, loadset, params, criterion, ambient_fc, **options):
        super().__init__(cfg, plant, loadset, params, criterion, ambient_fc, **options)
        self.limit_kva = float(value(cfg, "baselines.fixed_threshold.limit_pu")) * self.rated_kva

    def plan(self, obs, forecast, headroom_kva, loads, signals) -> Plan:
        del headroom_kva
        t = pd.Timestamp(obs.t)
        if not bool(signals.supply_available[0]) or obs.dt_kva <= self.limit_kva:
            return _empty(t)
        index = forecast.index
        supply = np.asarray(signals.supply_available, dtype=bool)
        state = self.plant.device_states(t)
        eligible = eligible_assets(loads, obs.endpoint_online)
        estimate = float(obs.dt_kva)
        actions: list[Action] = []

        evs = []
        for key, f in eligible.items():
            if f.load_class != EV_LOAD_CLASS:
                continue
            s = state["ev"][key]
            if not s["present"] or s["remaining_kwh"] <= 1e-8:
                continue
            slack_h = (f.deadline - t).total_seconds() / 3600.0 - s["remaining_kwh"] / f.p_max_kw
            evs.append((-slack_h, key))
        for _, key in sorted(evs):
            if estimate <= self.limit_kva:
                break
            f = eligible[key]
            s = state["ev"][key]
            now_kw = float(s["available_kw"])
            need = min(s["remaining_kwh"], s["capacity_remaining_kwh"])
            later_kwh = float((presence_mask(f, index[1:]) & supply[1:]).sum()) * STEP_H * f.p_max_kw
            if now_kw <= 0 or later_kwh < need - 1e-8:
                continue
            impact = -now_kw / f.pf
            estimate += impact
            actions.append(
                self._action(
                    state,
                    t,
                    key,
                    ActionKind.SHIFT,
                    0.0,
                    impact,
                    "above fixed limit; EV deferred, most slack to departure first",
                    f"needs {s['remaining_kwh']:.2f} kWh by {f.deadline:%H:%M}",
                    True,
                )
            )

        ac_ids = [key for key, f in eligible.items() if f.control is ControlLevel.OPT_IN]
        burden = self.burden.totals(t, ac_ids)
        for key in sorted(ac_ids, key=lambda k: (burden[k][0], k)):
            if estimate <= self.limit_kva:
                break
            f = eligible[key]
            c = state["curtailment"][key]
            kw = float(self.loadset.p_kw.loc[t, key])
            if kw <= 1e-8:
                continue
            if (
                c["curtailed_min_today"] + STEP_MIN > f.max_curtail_daily_min
                or c["curtailed_continuous_min"] + STEP_MIN > f.max_curtail_continuous_min
            ):
                continue
            impact = -kw / f.pf
            estimate += impact
            actions.append(
                self._action(
                    state,
                    t,
                    key,
                    ActionKind.CURTAIL,
                    kw,
                    impact,
                    "above fixed limit; opt-in circuit curtailed, lowest rolling burden first",
                )
            )

        escalations = []
        if estimate > self.limit_kva + 1e-9:
            escalations.append(
                Escalation(t, "INSUFFICIENT_FLEX", "fixed threshold not met with the eligible flexibility")
            )
        return Plan(t, actions, escalations, "optimal", 0.0)


class Rotation(_Baseline):
    """Roster comparator: how utilities shed load today. Opt-in AC circuits only.

    The opt-in AC circuits are split round-robin, in id order, into ``baselines.rotation.groups`` fixed
    groups (empty groups are dropped). The roster is fixed at construction: a circuit that is offline or
    not consenting keeps its place in its group and is simply skipped. Above ``baselines.rotation.limit_pu``
    the group whose turn it is is curtailed, then the roster moves to the next group.

    The stretch limit is ``events.roster_max_stretch_h`` (DERC 2016 Schedule-I item (ix): two hours in a
    stretch). A group that has been shed for that long is skipped until a step without shedding resets its
    counter. The plant's per-circuit limits still apply (``max_curtail_*``), so a circuit at its limit is
    skipped and a group with nothing left to shed hands the turn on. Burden, forecast and thermal headroom
    are not used.
    """

    name = "rotation"

    def __init__(self, cfg, plant, loadset, params, criterion, ambient_fc, **options):
        super().__init__(cfg, plant, loadset, params, criterion, ambient_fc, **options)
        self.limit_kva = float(value(cfg, "baselines.rotation.limit_pu")) * self.rated_kva
        self.max_stretch_min = float(value(cfg, "events.roster_max_stretch_h")) * 60.0
        n_groups = int(value(cfg, "baselines.rotation.groups"))
        if n_groups < 1:
            raise ValueError("baselines.rotation.groups must be at least 1")
        roster = sorted(
            key
            for key, f in eligible_assets(self.all_flex, {k: True for k in self.all_flex}).items()
            if f.control is ControlLevel.OPT_IN
        )
        self.groups = [roster[g::n_groups] for g in range(n_groups)]
        self.groups = [group for group in self.groups if group]
        self.pointer = 0
        self.stretch_min = [0.0] * len(self.groups)

    def _reset_stretch(self) -> None:
        self.stretch_min = [0.0] * len(self.groups)

    def plan(self, obs, forecast, headroom_kva, loads, signals) -> Plan:
        del headroom_kva, forecast
        t = pd.Timestamp(obs.t)
        if not self.groups or not bool(signals.supply_available[0]) or obs.dt_kva <= self.limit_kva:
            self._reset_stretch()
            return _empty(t)
        n = len(self.groups)
        # The turn moves on once the active group has used its full stretch.
        if self.stretch_min[self.pointer] >= self.max_stretch_min - 1e-9:
            self.pointer = (self.pointer + 1) % n
        state = self.plant.device_states(t)
        eligible = eligible_assets(loads, obs.endpoint_online)
        estimate = float(obs.dt_kva)
        actions: list[Action] = []
        shed = [False] * n
        for offset in range(n):
            g = (self.pointer + offset) % n
            if estimate <= self.limit_kva:
                break
            if self.stretch_min[g] >= self.max_stretch_min - 1e-9:
                continue
            for key in self.groups[g]:
                f = eligible.get(key)
                if f is None:
                    continue
                c = state["curtailment"][key]
                kw = float(self.loadset.p_kw.loc[t, key])
                if kw <= 1e-8:
                    continue
                if (
                    c["curtailed_min_today"] + STEP_MIN > f.max_curtail_daily_min
                    or c["curtailed_continuous_min"] + STEP_MIN > f.max_curtail_continuous_min
                ):
                    continue
                impact = -kw / f.pf
                estimate += impact
                shed[g] = True
                actions.append(
                    self._action(
                        state,
                        t,
                        key,
                        ActionKind.CURTAIL,
                        kw,
                        impact,
                        f"above limit; roster group {g + 1} of {n} has the turn (fixed rotation)",
                    )
                )
        # Stretch counters: a group shed this step accumulates; any other group resets.
        for g in range(n):
            self.stretch_min[g] = self.stretch_min[g] + STEP_MIN if shed[g] else 0.0
        # The turn passes to the next group when the active group could not be shed this step (its circuits
        # are at their plant limits, so its stretch has ended). Any shed step keeps the turn with that group.
        if not shed[self.pointer]:
            self.pointer = (self.pointer + 1) % n
        escalations = []
        if estimate > self.limit_kva + 1e-9:
            escalations.append(
                Escalation(
                    t, "INSUFFICIENT_FLEX", "roster rotation not met: opt-in AC at roster or plant limits"
                )
            )
        return Plan(t, actions, escalations, "optimal", 0.0)


class MaxMinFair(_Baseline):
    """Strict max-min fairness comparator (roadmap B4). Opt-in AC circuits only.

    Above ``baselines.rotation.limit_pu`` (same trigger as ``fixed_threshold`` and ``rotation``),
    curtails eligible opt-in AC circuits strictly in ascending order of their 7-day rolling curtailed
    minutes (tie-broken by curtailed kWh, then circuit ID) within the plant's daily and continuous
    curtailment caps. EVs, pumps, BESS, T0/T1 and non-consenting loads are untouched.
    """

    name = "max_min"

    def __init__(self, cfg, plant, loadset, params, criterion, ambient_fc, **options):
        super().__init__(cfg, plant, loadset, params, criterion, ambient_fc, **options)
        self.limit_kva = float(value(cfg, "baselines.rotation.limit_pu")) * self.rated_kva

    def plan(self, obs, forecast, headroom_kva, loads, signals) -> Plan:
        del headroom_kva, forecast
        t = pd.Timestamp(obs.t)
        if not bool(signals.supply_available[0]) or obs.dt_kva <= self.limit_kva:
            return _empty(t)
        state = self.plant.device_states(t)
        eligible = eligible_assets(loads, obs.endpoint_online)
        ac_ids = [key for key, f in eligible.items() if f.control is ControlLevel.OPT_IN]
        burden = self.burden.totals(t, ac_ids)
        estimate = float(obs.dt_kva)
        actions: list[Action] = []
        for key in sorted(ac_ids, key=lambda k: (burden[k][0], burden[k][1], k)):
            if estimate <= self.limit_kva:
                break
            f = eligible[key]
            c = state["curtailment"][key]
            kw = float(self.loadset.p_kw.loc[t, key])
            if kw <= 1e-8:
                continue
            if (
                c["curtailed_min_today"] + STEP_MIN > f.max_curtail_daily_min
                or c["curtailed_continuous_min"] + STEP_MIN > f.max_curtail_continuous_min
            ):
                continue
            impact = -kw / f.pf
            estimate += impact
            actions.append(
                self._action(
                    state,
                    t,
                    key,
                    ActionKind.CURTAIL,
                    kw,
                    impact,
                    "above fixed limit; opt-in circuit curtailed, strict max-min lowest 7-day burden first",
                )
            )
        escalations = []
        if estimate > self.limit_kva + 1e-9:
            escalations.append(
                Escalation(
                    t,
                    "INSUFFICIENT_FLEX",
                    "max-min fairness limit not met with eligible opt-in curtailment",
                )
            )
        return Plan(t, actions, escalations, "optimal", 0.0)


class TariffDR(_Baseline):
    """Open-loop tariff schedule. Feeds on prices and requirements only, never on DT loading.

    EVs charge at full power in the cheapest eligible steps before departure: solar-window steps
    (EV tariff) and grid off-peak steps are eligible. If those cannot meet the energy need, the
    remaining energy goes to the earliest other present steps, so the deadline is kept where feasible.
    Pumps run only inside ``baselines.tariff_dr.pump_window`` until their daily run-minutes are met.
    Every present EV and pump gets an action each step so BAU does not run through the schedule.
    """

    name = "tariff_dr"

    def __init__(self, cfg, plant, loadset, params, criterion, ambient_fc, **options):
        super().__init__(cfg, plant, loadset, params, criterion, ambient_fc, **options)
        start, end = str(value(cfg, "baselines.tariff_dr.pump_window")).split("-")
        self.pump_start, self.pump_end = _minutes(start), _minutes(end)

    def plan(self, obs, forecast, headroom_kva, loads, signals) -> Plan:
        del headroom_kva
        t = pd.Timestamp(obs.t)
        if not bool(signals.supply_available[0]):
            return _empty(t)
        index = forecast.index
        supply = np.asarray(signals.supply_available, dtype=bool)
        ev_price = tod_price(index, self.cfg, category="ev").to_numpy(dtype=float)
        grid_price = tod_price(index, self.cfg).to_numpy(dtype=float)
        solar = renewable_window(index, self.cfg).to_numpy(dtype=bool)
        offpeak = grid_price < float(value(self.cfg, "tariff.grid_base_inr_kwh")) - 1e-9
        cheap = solar | offpeak
        state = self.plant.device_states(t)
        eligible = eligible_assets(loads, obs.endpoint_online)
        actions: list[Action] = []
        for key in sorted(eligible):
            f = eligible[key]
            if f.load_class == EV_LOAD_CLASS:
                s = state["ev"][key]
                if not s["present"] or s["remaining_kwh"] <= 1e-8:
                    continue
                need = min(s["remaining_kwh"], s["capacity_remaining_kwh"])
                chosen = _cheapest_steps(f, index, need, supply, cheap, ev_price)
                feasible = float(chosen.sum()) * STEP_H * f.p_max_kw >= need - 1e-8
                charge = bool(chosen[0])
                kw = f.p_max_kw if charge else 0.0
                impact = (kw - float(s["available_kw"])) / f.pf
                reason = (
                    "tariff schedule: charging in a cheapest eligible step"
                    if charge
                    else "tariff schedule: held until a cheapest eligible step"
                )
                actions.append(
                    self._action(
                        state,
                        t,
                        key,
                        ActionKind.SHIFT,
                        kw,
                        impact,
                        reason,
                        f"needs {s['remaining_kwh']:.2f} kWh by {f.deadline:%H:%M}",
                        feasible,
                    )
                )
            elif f.load_class == PUMP_LOAD_CLASS and f.control is ControlLevel.DIRECT:
                s = state["pumps"][key]
                minutes = t.hour * 60 + t.minute
                remaining = max(0.0, f.daily_run_h * 60.0 - s["run_minutes_today"])
                physical_window = f.window is None or f.window[0] <= t.time() < f.window[1]
                run = physical_window and self.pump_start <= minutes < self.pump_end and remaining > 1e-8
                kw = f.p_max_kw if run else 0.0
                impact = (kw - float(self.loadset.p_kw.loc[t, key])) / f.pf
                reason = (
                    "pump in off-peak window until daily run-minutes met"
                    if run
                    else "pump held outside off-peak window or after run-minutes met"
                )
                actions.append(
                    self._action(
                        state,
                        t,
                        key,
                        ActionKind.SHIFT,
                        kw,
                        impact,
                        reason,
                        f"{f.daily_run_h:g} run-hours per day",
                    )
                )
        return Plan(t, actions, [], "optimal", 0.0)


class BatteryOnly(_Baseline):
    """Battery comparator. No load control.

    Above ``baselines.battery_only.peak_pu`` of the rating the battery discharges the excess, but never
    below ``reserve_soc``. Below ``recharge_below_pu`` it charges, in an off-peak or solar window, up to
    the peak limit. Outages are handled by the plant (the battery serves the critical bus).
    """

    name = "battery_only"

    def __init__(self, cfg, plant, loadset, params, criterion, ambient_fc, **options):
        super().__init__(cfg, plant, loadset, params, criterion, ambient_fc, **options)
        self.limit_kva = float(value(cfg, "baselines.battery_only.peak_pu")) * self.rated_kva
        self.recharge_kva = float(value(cfg, "baselines.battery_only.recharge_below_pu")) * self.rated_kva
        self.reserve_soc = float(value(cfg, "baselines.battery_only.reserve_soc"))
        # No load control: realised loads equal the uncontrolled loads, so the plant's discharge cap is exact.
        critical = loadset.meta.loc[loadset.meta.critical_bus, "id"].tolist()
        self.bau_gross_kw = loadset.p_kw.sum(axis=1)
        self.bau_critical_kw = loadset.p_kw[critical].sum(axis=1)

    def _discharge_cap_kw(self, t: pd.Timestamp, pv_kw: float) -> float:
        """The plant's grid-available discharge cap for the active topology (Plant._discharge_cap)."""
        bess = self.plant.bess
        if bess.topology == BESS_CRITICAL_BUS:
            return float(self.bau_critical_kw.loc[t])
        if bess.allow_export:
            return float("inf")
        return max(0.0, float(self.bau_gross_kw.loc[t]) - float(pv_kw))

    def plan(self, obs, forecast, headroom_kva, loads, signals) -> Plan:
        del headroom_kva, loads
        t = pd.Timestamp(obs.t)
        bess = self.plant.bess
        if bess is None or not bool(signals.supply_available[0]):
            return _empty(t)
        soc = float(obs.bess_soc) if obs.bess_soc is not None else float(bess.soc)
        actions: list[Action] = []
        if obs.dt_kva > self.limit_kva:
            excess = float(obs.dt_kva) - self.limit_kva
            above_reserve_kw = (
                max(0.0, soc - self.reserve_soc) * bess.energy_kwh * bess.eta_discharge / STEP_H
            )
            cap_kw = self._discharge_cap_kw(t, float(signals.pv_fc_kw[0]))
            kw = min(excess, bess.p_max_kw, above_reserve_kw, cap_kw)
            if kw > 1e-9:
                actions.append(
                    self._bess_action(
                        t,
                        ActionKind.BESS_DISCHARGE,
                        kw,
                        -kw,
                        "peak shaving: excess above limit, SoC kept above reserve",
                    )
                )
        elif obs.dt_kva < self.recharge_kva:
            if self._cheap_now(forecast.index):
                room_kw = max(0.0, self.limit_kva - float(obs.dt_kva))
                soc_room_kw = max(0.0, bess.soc_max - soc) * bess.energy_kwh / (bess.eta_charge * STEP_H)
                kw = min(bess.p_max_kw, room_kw, soc_room_kw)
                if kw > 1e-9:
                    actions.append(
                        self._bess_action(
                            t,
                            ActionKind.BESS_CHARGE,
                            kw,
                            kw,
                            "recharge in off-peak or solar window, up to the peak limit",
                        )
                    )
        return Plan(t, actions, [], "optimal", 0.0)

    def _cheap_now(self, index: pd.DatetimeIndex) -> bool:
        """Whether the first step of ``index`` is in a solar window or a grid off-peak band."""
        first = index[:1]
        grid_price = float(tod_price(first, self.cfg).iloc[0])
        offpeak = grid_price < float(value(self.cfg, "tariff.grid_base_inr_kwh")) - 1e-9
        solar = bool(renewable_window(first, self.cfg).iloc[0])
        return offpeak or solar
