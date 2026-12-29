"""Dispatch data types, the invariant check and the controller contract.

Types are defined in #11. ``check_actions`` and ``WhyRecord.sentence`` are complete here. The
optimiser (#41) produces ``Plan`` objects, the why-record content is owned by #43, and escalation
codes and fallbacks by #44. Every controller (DT Guardian and the baselines in #54) implements
``Controller``.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Literal, Protocol

import numpy as np
import pandas as pd

from dtg.dispatch.assets import FlexLoad, Tier
from dtg.forecasting.base import QuantileForecast
from dtg.thermal.model import ThermalState


class ActionKind(Enum):
    SHIFT = "shift"
    CURTAIL = "curtail"
    RESTORE = "restore"
    BESS_CHARGE = "bess_charge"
    BESS_DISCHARGE = "bess_discharge"
    DR_REQUEST = "dr_request"  # behavioural request to a customer; not control


BESS_KINDS = frozenset({ActionKind.BESS_CHARGE, ActionKind.BESS_DISCHARGE})

EscalationCode = Literal[
    "INSUFFICIENT_FLEX",
    "OPTIMISER_FALLBACK",
    "COMMS_LOSS",
    "EMERGENCY_LIMITS",
    "REVERSE_FLOW",
    "VOLTAGE",
]
# ``optimal`` is reserved for a step that solved *and* passed post-solve thermal verification. The other
# labels keep ``solver_status_counts`` honest by naming the steps that never reached that check:
# ``thermal_unverified`` is a completed solve whose verification still failed after the tighten loop,
# ``cached`` is a reissued cached plan, and ``no_supply`` is a step with no supply at t0. Only
# ``fallback_greedy`` and ``hold_last`` are solver failures.
SolverStatus = Literal[
    "optimal",
    "rule_based",  # local policy, no solver or certificate
    "thermal_unverified",
    "cached",
    "no_supply",
    "fallback_greedy",
    "hold_last",
]


@dataclass(frozen=True)
class WhyRecord:
    """Explanation attached to every action (rendered as a why-card, #76)."""

    load_id: str
    tier: Tier
    reason: str  # short free text, for example "moved 21:15 to 13:00"
    kva_impact: float  # kVA change at the peak; negative means relief
    requirement: str | None  # for example "needs 8.4 kWh by 07:00"
    burden_min_today: float  # curtailment minutes so far today for this load
    tier_median_min: float  # median curtailment minutes today within the tier
    deadline_met: bool | None

    def sentence(self) -> str:
        """One human-readable line for logs and the operator screen."""
        parts = [self.load_id, f"T{int(self.tier)}", self.reason, f"{self.kva_impact:+.1f} kVA"]
        if self.requirement:
            parts.append(self.requirement)
        parts.append(
            f"burden {self.burden_min_today:.0f} min today vs tier median {self.tier_median_min:.0f} min"
        )
        if self.deadline_met is not None:
            parts.append("deadline met" if self.deadline_met else "deadline missed")
        return " · ".join(parts)


@dataclass(frozen=True)
class Action:
    """One dispatch decision at time ``t`` for load ``load_id`` (``kw`` is the power change)."""

    t: pd.Timestamp
    load_id: str
    kind: ActionKind
    kw: float
    why: WhyRecord


def check_actions(actions: Sequence[Action], loads: dict[str, FlexLoad]) -> None:
    """Raise ValueError if any action breaks a control or tier invariant.

    Rules: no action may target a T0 load (including DR_REQUEST); a non-DR action may not target
    a load that is not ``controllable``; an action must name a known load. BESS actions target the
    battery on the critical bus, not a ``FlexLoad``, so they skip the load lookup.
    """
    for action in actions:
        if action.kind in BESS_KINDS:
            continue
        load = loads.get(action.load_id)
        if load is None:
            raise ValueError(f"action {action.kind.value} targets unknown load {action.load_id!r}")
        if load.tier is Tier.T0:
            raise ValueError(f"{action.load_id}: T0 loads are never targeted by actions")
        if action.kind is not ActionKind.DR_REQUEST and not load.controllable:
            raise ValueError(
                f"{action.load_id}: {action.kind.value} needs a controllable load "
                f"(control={load.control.value}, consent={load.consent})"
            )


@dataclass(frozen=True)
class Escalation:
    """A condition the operator must see, for example reinforcement required."""

    t: pd.Timestamp
    code: EscalationCode
    message: str


@dataclass(frozen=True)
class Plan:
    """Output of one controller call: actions for the 24 h horizon plus any escalations.

    ``binding`` is the binding-constraint label of the planned step t0 (see ``dtg.simulator.network``), or
    None when no plan was solved for it; the runner then derives the label from realised values.
    """

    t0: pd.Timestamp
    actions: list[Action]
    escalations: list[Escalation]
    solver_status: SolverStatus
    solve_time_s: float
    binding: str | None = None


@dataclass(frozen=True, eq=False)
class Signals:
    """Per-step signals over the horizon. Arrays are aligned with the forecast index.

    ``heat_alert`` is the optional manual heat-alert signal (#97). ``None`` means no heat alert is
    configured, which is the default and leaves every controller on its non-alert path. When set, it
    is a boolean array of the same length as the other signals; True marks a step on an alert day.
    Use :meth:`heat_alert_mask` to read it: it normalises the array, checks the length and returns
    ``None`` when the alert is absent or covers no step of this horizon.
    """

    tod_price: np.ndarray  # INR/kWh
    supply_available: np.ndarray  # bool
    pv_fc_kw: np.ndarray  # kW
    heat_alert: np.ndarray | None = None  # bool; None = no heat alert configured
    reserve_soc_floor: np.ndarray | None = (
        None  # target soft SoC floor over horizon; None = legacy hard floor
    )
    reserve_shortfall_penalty: float | None = None  # INR/(kWh*h) penalty on soft reserve shortfall
    import_limit_kva: float | None = None  # fixed communicated allowance, None = unlimited

    def heat_alert_mask(self) -> np.ndarray | None:
        """Boolean per-step alert mask, or ``None`` when no step in the horizon is an alert."""
        if self.heat_alert is None:
            return None
        mask = np.asarray(self.heat_alert, dtype=bool)
        expected = np.asarray(self.supply_available).shape
        if mask.shape != expected:
            raise ValueError(f"heat_alert shape {mask.shape} does not match signals shape {expected}")
        return mask if mask.any() else None

    def reserve_floor_array(self) -> np.ndarray | None:
        """Per-step soft SoC floor over the horizon, or ``None`` for the legacy hard floor."""
        if self.reserve_soc_floor is None:
            return None
        arr = np.asarray(self.reserve_soc_floor, dtype=float)
        expected = np.asarray(self.supply_available).shape
        if arr.ndim == 0:
            return np.full(expected, float(arr), dtype=float)
        if arr.shape != expected:
            raise ValueError(f"reserve_soc_floor shape {arr.shape} does not match signals shape {expected}")
        return arr


@dataclass(frozen=True)
class Observation:
    """What the controller sees at the start of a step (local, no cloud dependency)."""

    t: pd.Timestamp
    dt_kva: float
    ambient_c: float
    thermal: ThermalState
    bess_soc: float | None
    endpoint_online: dict[str, bool]


class Controller(Protocol):
    """Contract shared by DT Guardian and every baseline controller.

    ``needs_headroom`` (default True) tells the runner whether to compute the thermal headroom
    for this controller. Controllers that never read ``headroom_kva`` set it to False so the runner
    can skip that computation. A controller that does not declare it is treated as needing headroom,
    so read it with ``getattr(controller, "needs_headroom", True)``.

    ``headroom_quantile`` (default 0.9, read with ``getattr``) is the forecast quantile the runner
    builds the thermal headroom from. DT Guardian sets it from its ``use_quantile`` option.

    ``applied_headroom_kva`` (optional, read with ``getattr``) is the effective thermal headroom the
    controller actually planned against, aligned with the controller's forecast horizon. DT Guardian
    sets it on every call; on heat-alert steps (#97) it is the configured factor times the thermal
    headroom. The runner uses it for the realised-excess check and records it beside the raw
    headroom. Baselines do not set it.
    """

    name: str
    needs_headroom: bool = True

    def plan(
        self,
        obs: Observation,
        forecast: QuantileForecast,
        headroom_kva: np.ndarray,
        loads: dict[str, FlexLoad],
        signals: Signals,
    ) -> Plan: ...
