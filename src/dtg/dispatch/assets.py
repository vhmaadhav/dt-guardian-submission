"""Flexible-load and battery asset model: tiers, control levels and per-load constraints.

Defined in #40 (asset/flex-load model and constraints). The dispatcher (#41), fairness module
(#42) and fail-safe logic (#44) only read these objects. ``FlexLoad`` and ``Bess`` validate
themselves on construction; no behaviour here is stubbed.
"""

from dataclasses import dataclass
from datetime import time
from enum import Enum, IntEnum
from typing import Literal

import pandas as pd

FEEDERS = ("F1", "F2", "F3")
PHASES = ("A", "B", "C", "ABC")


class Tier(IntEnum):
    """Load priority tier. Tiers apply to loads and services, not people. Lower is more protected."""

    T0 = 0  # critical service; never curtailed by DT Guardian
    T1 = 1  # livelihood; emergency curtailment only
    T2 = 2  # comfort; opt-in circuits, limited curtailment
    T3 = 3  # time-flexible; shifted freely within departure/run-hour constraints


class ControlLevel(Enum):
    """How DT Guardian can act on a load."""

    DIRECT = "direct"  # commands the device or its controller (EVSE, pumps, community loads)
    OPT_IN = "opt_in"  # circuit-level control, only with a smart relay and customer opt-in
    BEHAVIOURAL = "behavioural"  # requests and alerts only; never counted as control


@dataclass(frozen=True)
class FlexLoad:
    """One controllable (or request-only) load. Optional fields apply only to some load classes."""

    id: str
    load_class: str
    feeder: Literal["F1", "F2", "F3"]
    phase: Literal["A", "B", "C", "ABC"]
    tier: Tier
    control: ControlLevel
    consent: bool
    p_max_kw: float
    pf: float
    energy_need_kwh: float | None = None  # EV departure energy
    earliest: pd.Timestamp | None = None
    deadline: pd.Timestamp | None = None
    daily_run_h: float | None = None  # pump run-hours per day
    window: tuple[time, time] | None = None  # allowed operating window, local time
    energy_capacity_kwh: float | None = None
    presence_windows: tuple[tuple[pd.Timestamp, pd.Timestamp], ...] = ()
    # Optional extra presence; BAU still starts at earliest (overnight arrival).
    max_curtail_continuous_min: float | None = None
    max_curtail_daily_min: float | None = None
    # True for a cooling circuit serving a vulnerable household (#97). During heat-alert steps these
    # circuits are not decision variables (see docs/heat-resilience.md); outside alerts the flag has
    # no effect. Additive with a safe default: existing loads are not vulnerable.
    vulnerable: bool = False

    def __post_init__(self) -> None:
        if self.feeder not in FEEDERS:
            raise ValueError(f"{self.id}: feeder must be one of {FEEDERS}, got {self.feeder!r}")
        if self.phase not in PHASES:
            raise ValueError(f"{self.id}: phase must be one of {PHASES}, got {self.phase!r}")
        if not 0 < self.pf <= 1:
            raise ValueError(f"{self.id}: pf must be in (0, 1], got {self.pf}")
        if self.energy_capacity_kwh is not None and self.energy_capacity_kwh <= 0:
            raise ValueError("EV battery capacity must be positive")
        if self.p_max_kw <= 0:
            raise ValueError(f"{self.id}: p_max_kw must be positive, got {self.p_max_kw}")
        if self.earliest is not None and self.deadline is not None and self.deadline <= self.earliest:
            raise ValueError(f"{self.id}: deadline {self.deadline} is not after earliest {self.earliest}")

    @property
    def controllable(self) -> bool:
        """True when DT Guardian may issue control (not just a request) to this load."""
        return self.control is not ControlLevel.BEHAVIOURAL and self.consent


BESS_CRITICAL_BUS = "critical_bus"
BESS_LV_BUSBAR = "lv_busbar"
BESS_TOPOLOGIES = (BESS_CRITICAL_BUS, BESS_LV_BUSBAR)


@dataclass
class Bess:
    """Battery. ``soc`` is the only mutable field (0-1 of ``energy_kwh``).

    ``topology`` sets what the battery can offset with grid available (see :mod:`dtg.simulator.plant`):
    ``critical_bus`` (critical demand only) or ``lv_busbar`` (any DT load; no export unless
    ``allow_export``). During an outage both topologies serve the critical bus only.
    """

    id: str
    energy_kwh: float
    p_max_kw: float
    soc_min: float
    soc_max: float
    eta_charge: float
    eta_discharge: float
    soc: float
    topology: str = BESS_CRITICAL_BUS
    allow_export: bool = False

    def __post_init__(self) -> None:
        if not 0 <= self.soc_min < self.soc_max <= 1:
            raise ValueError(f"{self.id}: need 0 <= soc_min < soc_max <= 1")
        if not self.soc_min <= self.soc <= self.soc_max:
            raise ValueError(f"{self.id}: soc {self.soc} outside [{self.soc_min}, {self.soc_max}]")
        if not (0 < self.eta_charge <= 1 and 0 < self.eta_discharge <= 1):
            raise ValueError(f"{self.id}: efficiencies must be in (0, 1]")
        if self.topology not in BESS_TOPOLOGIES:
            raise ValueError(f"{self.id}: topology must be one of {BESS_TOPOLOGIES}, got {self.topology!r}")


def presence_mask(load: FlexLoad, index):
    """EV physical presence including optional midday windows, never beyond departure."""
    import numpy as np

    present = np.asarray((index >= load.earliest) & (index < load.deadline))
    for start, end in load.presence_windows:
        present |= np.asarray((index >= start) & (index < end))
    return present & (index < load.deadline)


def eligible_assets(loads, endpoint_online):
    """Only consenting, online T2/T3 endpoints can become decision variables."""
    return {
        key: load
        for key, load in loads.items()
        if load.controllable and load.tier >= Tier.T2 and endpoint_online.get(key, True)
    }
