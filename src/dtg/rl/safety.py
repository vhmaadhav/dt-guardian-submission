"""Deterministic safety projection: an aggregate RL action becomes plant actions that honour every invariant.

Action vector (``Box(-1, 1, shape=(4,))``, names in :data:`ACTION_NAMES`):

0. ``ev_charge``: fraction ``(a + 1) / 2`` of the available charger power for each eligible EV session that is
   present with energy still needed. Issued as a SHIFT setpoint (``kw = fraction x available_kw``).
1. ``pump_on``: fraction of rated power for each eligible pump. Issued as a SHIFT setpoint, and always issued
   for every eligible pump (a pump with no action runs its BAU schedule). Clipped to the allowed window, the
   remaining daily run-minutes and the supply.
2. ``ac_curtail``: fraction of each eligible opt-in circuit's business-as-usual demand to curtail (CURTAIL).
   Withheld when the continuous or daily curtailment limit would be exceeded.
3. ``bess``: ``a < 0`` charges at ``-a x p_max``; ``a > 0`` discharges at ``a x p_max``.

The projection never issues an action on a T0 or T1 load, a behavioural load, or a load without consent
(:func:`dtg.dispatch.assets.eligible_assets`), so :func:`dtg.dispatch.types.check_actions` always passes. It
never issues a physical action in an outage (the plant voids them), and it clips every power to what the plant
would accept: charger availability, window, run-minute and curtailment budgets, battery power, energy and the
topology's discharge cap. The plant still validates everything, so any clipping it does is reported in
``notes`` and counted by the environment.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from dtg.dispatch.assets import BESS_CRITICAL_BUS, ControlLevel, FlexLoad, Tier, eligible_assets
from dtg.dispatch.types import Action, ActionKind, WhyRecord, check_actions
from dtg.schema import STEP
from dtg.simulator.loads import LoadSet
from dtg.simulator.plant import Plant

ACTION_NAMES = ("ev_charge", "pump_on", "ac_curtail", "bess")
ACTION_DIM = len(ACTION_NAMES)
_EPS = 1e-9
_STEP_MIN = float(STEP / pd.Timedelta(minutes=1))
_STEP_H = float(STEP / pd.Timedelta(hours=1))


@dataclass(frozen=True)
class Projection:
    """Outcome of one projection: the plant actions and what was requested, applied and clipped (kW)."""

    actions: list[Action]
    requested_kw: dict[str, float]
    applied_kw: dict[str, float]
    out_of_range: int  # action components outside [-1, 1] before clipping
    voided: bool  # True during an outage: no physical action is issued

    @property
    def clipped_kw(self) -> dict[str, float]:
        return {name: max(0.0, self.requested_kw[name] - self.applied_kw[name]) for name in ACTION_NAMES}


def _in_window(moment: pd.Timestamp, window) -> bool:
    if window is None:
        return True
    start, end = window
    now = moment.time()
    if start <= end:
        return start <= now < end
    return now >= start or now < end  # window wraps past midnight


def project(
    action,
    *,
    t,
    supply: bool,
    pv_kw: float,
    loads: LoadSet,
    plant: Plant,
    flex: dict[str, FlexLoad],
    endpoint_online: dict[str, bool],
) -> Projection:
    """Map an aggregate action at step ``t`` to legal plant actions (rules: the module docstring)."""
    t = pd.Timestamp(t)
    raw = np.asarray(action, dtype=float).reshape(-1)
    if raw.shape != (ACTION_DIM,):
        raise ValueError(f"action must have {ACTION_DIM} components, got shape {raw.shape}")
    finite = np.nan_to_num(raw, nan=0.0)
    out_of_range = int(np.count_nonzero(np.abs(finite) > 1.0))
    a = np.clip(finite, -1.0, 1.0)
    frac = (a[:3] + 1.0) / 2.0
    requested = dict.fromkeys(ACTION_NAMES, 0.0)
    applied = dict.fromkeys(ACTION_NAMES, 0.0)
    if not supply:
        # Outage: physical actions are void and the battery islands the critical bus on its own.
        return Projection(
            [], {k: 0.0 for k in requested}, {k: 0.0 for k in applied}, out_of_range, voided=True
        )

    states = plant.device_states(t)
    eligible = eligible_assets(flex, endpoint_online)
    p_now = loads.p_kw.loc[t]
    actions: list[Action] = []
    ev_cols = {sid.split("/")[0] for sid in states["ev"]}
    pump_ids = set(states["pumps"])
    circuit_ids = set(states["curtailment"])
    circuit_median = _circuit_median(states, eligible)
    gross = 0.0  # expected consumption after projected actions, the basis of the lv_busbar discharge cap

    # EV sessions (DIRECT). Not eligible: BAU, which the plant runs for present sessions.
    for sid, s in states["ev"].items():
        f = flex[sid]
        if sid in eligible and s["present"] and s["remaining_kwh"] > _EPS:
            kw = frac[0] * float(s["available_kw"])
            requested["ev_charge"] += kw
            applied["ev_charge"] += kw
            gross += kw
            requirement = f"needs {s['remaining_kwh']:.2f} kWh by {f.deadline:%H:%M}"
            actions.append(
                _action(
                    t,
                    sid,
                    ActionKind.SHIFT,
                    kw,
                    f,
                    "RL policy: EV charging fraction of available power",
                    (kw - float(s["available_kw"])) / f.pf,
                    requirement,
                    0.0,
                    0.0,
                )
            )
        else:
            gross += float(s["available_kw"]) if s["arrival"] <= t < s["departure"] else 0.0

    # Pumps (DIRECT). Always issued for an eligible pump, so the pump is held in the policy's state.
    for did in sorted(pump_ids):
        f = flex[did]
        bau_kw = float(p_now[did])
        if did not in eligible:
            gross += bau_kw
            continue
        ps = states["pumps"][did]
        requested["pump_on"] += frac[1] * f.p_max_kw
        allowed = _in_window(t, f.window)
        if f.daily_run_h is None:
            run_fraction = 1.0
        else:
            left_min = max(0.0, f.daily_run_h * 60.0 - ps["run_minutes_today"])
            run_fraction = min(1.0, left_min / _STEP_MIN)
        kw = min(frac[1] * f.p_max_kw, f.p_max_kw * run_fraction) if (supply and allowed) else 0.0
        applied["pump_on"] += kw
        gross += kw
        actions.append(
            _action(
                t,
                did,
                ActionKind.SHIFT,
                kw,
                f,
                "RL policy: pump on fraction within window and run-minutes",
                (kw - bau_kw) / f.pf,
                f"{f.daily_run_h:g} run-hours per day" if f.daily_run_h is not None else None,
                0.0,
                0.0,
            )
        )

    # Opt-in AC circuits (CURTAIL). Limits are checked against the plant counters, as the MILP does.
    for cid in sorted(circuit_ids):
        f = flex[cid]
        bau_kw = float(p_now[cid])
        if cid not in eligible:
            gross += bau_kw
            continue
        c = states["curtailment"][cid]
        req = frac[2] * bau_kw
        requested["ac_curtail"] += req
        within_budget = (
            c["curtailed_continuous_min"] + _STEP_MIN <= c["max_curtail_continuous_min"] + _EPS
            and c["curtailed_min_today"] + _STEP_MIN <= c["max_curtail_daily_min"] + _EPS
        )
        kw = req if (supply and within_budget and req > _EPS) else 0.0
        applied["ac_curtail"] += kw
        gross += bau_kw - kw
        if kw > _EPS:
            burden = float(c["curtailed_min_today"])
            actions.append(
                _action(
                    t,
                    cid,
                    ActionKind.CURTAIL,
                    kw,
                    f,
                    "RL policy: AC curtail fraction within continuous and daily limits",
                    -kw / f.pf,
                    None,
                    burden,
                    circuit_median,
                )
            )

    # Uncontrolled loads (critical bus, lighting, households, shops): plant BAU.
    for col in loads.p_kw.columns:
        if col not in ev_cols and col not in pump_ids and col not in circuit_ids:
            gross += float(p_now[col])

    # Battery. The discharge limit is the plant's (critical demand, or net busbar load with no export).
    bess = plant.bess
    if bess is not None and abs(a[3]) > _EPS:
        energy = bess.energy_kwh
        if a[3] > 0:
            req = a[3] * bess.p_max_kw
            energy_kw = max(0.0, bess.soc - bess.soc_min) * energy * bess.eta_discharge / _STEP_H
            if bess.topology == BESS_CRITICAL_BUS:
                cap = float(sum(p_now[cid] for cid in _critical_ids(loads)))
            elif bess.allow_export:
                cap = float("inf")
            else:
                cap = max(0.0, gross - pv_kw)
            kw = min(req, bess.p_max_kw, energy_kw, cap)
            requested["bess"] += req
            applied["bess"] += kw
            kind = ActionKind.BESS_DISCHARGE
        else:
            req = -a[3] * bess.p_max_kw
            room_kw = max(0.0, bess.soc_max - bess.soc) * energy / (bess.eta_charge * _STEP_H)
            kw = min(req, bess.p_max_kw, room_kw)
            requested["bess"] += req
            applied["bess"] += kw
            kind = ActionKind.BESS_CHARGE
        if kw > _EPS:
            actions.append(
                Action(
                    t,
                    bess.id,
                    kind,
                    float(kw),
                    WhyRecord(
                        bess.id,
                        Tier.T3,
                        "RL policy: battery power within SoC, power and topology limits",
                        float(-kw if kind is ActionKind.BESS_DISCHARGE else kw),
                        "critical-bus outage reserve",
                        0.0,
                        0.0,
                        None,
                    ),
                )
            )

    check_actions(actions, flex)
    requested = {k: float(v) for k, v in requested.items()}
    applied = {k: float(v) for k, v in applied.items()}
    return Projection(actions, requested, applied, out_of_range, voided=False)


def _critical_ids(loads: LoadSet) -> list[str]:
    meta = loads.meta
    return meta.loc[meta.critical_bus.astype(bool), "id"].tolist()


def _circuit_median(states: dict, eligible: dict[str, FlexLoad]) -> float:
    minutes = [
        float(states["curtailment"][cid]["curtailed_min_today"])
        for cid, f in eligible.items()
        if f.control is ControlLevel.OPT_IN and cid in states["curtailment"]
    ]
    return float(np.median(minutes)) if minutes else 0.0


def _action(
    t: pd.Timestamp,
    load_id: str,
    kind: ActionKind,
    kw: float,
    flex: FlexLoad,
    reason: str,
    impact: float,
    requirement: str | None,
    burden: float,
    median: float,
) -> Action:
    why = WhyRecord(
        load_id, flex.tier, reason, float(impact), requirement, float(burden), float(median), None
    )
    return Action(t, load_id, kind, max(0.0, float(kw)), why)
