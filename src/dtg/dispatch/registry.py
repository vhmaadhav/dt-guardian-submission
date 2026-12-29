"""Named controllers for the scenario runner (#54, #55).

A scenario selects a controller with ``controller: {name, params}``. A registry entry is a named
variant: ``oracle`` is DT Guardian with the oracle forecaster, and the two ablations are DT Guardian
with one option changed. Scenario ``params`` override the entry defaults.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from dtg.dispatch.baselines import BatteryOnly, FixedThreshold, MaxMinFair, NoControl, Rotation, TariffDR
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.reserve import ReserveFlex, ReserveOnly
from dtg.dispatch.stochastic import StochasticMPC


@dataclass(frozen=True)
class ControllerEntry:
    name: str
    factory: type
    params: dict[str, Any] = field(default_factory=dict)
    forecaster: str | None = None  # forced forecaster; None leaves the scenario's choice
    summary: str = ""


_ENTRIES = (
    ControllerEntry("reserve_only", ReserveOnly, summary="charge on grid, reserve for interruptions"),
    ControllerEntry(
        "reserve_flex", ReserveFlex, summary="local thermal and deadline scheduling with reserve"
    ),
    ControllerEntry("no_control", NoControl, summary="never acts; uncontrolled reference"),
    ControllerEntry("dt_guardian", DTGuardian, summary="DT Guardian with the scenario forecaster"),
    ControllerEntry(
        "fixed_threshold",
        FixedThreshold,
        summary="reactive: EV deferral then AC curtailment above a measured limit",
    ),
    ControllerEntry("tariff_dr", TariffDR, summary="open-loop tariff schedule for EVs and pumps"),
    ControllerEntry(
        "rotation",
        Rotation,
        summary="roster comparator: opt-in AC shed in a fixed round-robin, two-hour stretch (DERC)",
    ),
    ControllerEntry(
        "max_min",
        MaxMinFair,
        summary="fairness comparator: opt-in AC shed strictly lowest 7-day rolling burden first (B4)",
    ),
    ControllerEntry("battery_only", BatteryOnly, summary="battery peak shaving only, no load control"),
    ControllerEntry(
        "oracle",
        DTGuardian,
        forecaster="oracle",
        summary="DT Guardian with the oracle forecaster (upper bound)",
    ),
    ControllerEntry(
        "dtg_no_uncertainty",
        DTGuardian,
        params={"use_quantile": 0.5},
        summary="ablation: DT Guardian plans on the p50 forecast instead of p90",
    ),
    ControllerEntry(
        "dtg_no_fairness",
        DTGuardian,
        params={"fairness_weight": 0},
        summary="ablation: DT Guardian without the fairness term",
    ),
    ControllerEntry(
        "stochastic_mpc",
        StochasticMPC,
        summary="scenario-based two-stage stochastic MPC competitor (#120; S scenarios from the quantiles)",
    ),
)
REGISTRY: dict[str, ControllerEntry] = {entry.name: entry for entry in _ENTRIES}


def resolve_controller(name: str) -> ControllerEntry:
    """Return the registry entry for ``name``; unknown names raise ValueError."""
    try:
        return REGISTRY[name]
    except KeyError:
        raise ValueError(f"unknown controller {name!r}; known: {sorted(REGISTRY)}") from None


def build_controller(
    name: str,
    options: dict[str, Any] | None,
    *,
    cfg: dict[str, Any],
    plant: Any,
    loadset: Any,
    thermal: Any,
    criterion: Any,
    ambient_fc: Any,
):
    """Construct the controller ``name``. ``options`` override the entry defaults."""
    entry = resolve_controller(name)
    merged = {**entry.params, **(options or {})}
    if entry.factory is NoControl:
        if merged:
            raise ValueError(f"no_control takes no params, got {sorted(merged)}")
        return NoControl()
    return entry.factory(cfg, plant, loadset, thermal, criterion, ambient_fc, **merged)


# These policies consume tank telemetry, not the generic EV/household controller API.
# The service runner resolves them independently so old ScenarioRun inputs stay valid.
WATER_POLICIES = {
    "A": "Existing split pump timetable",
    "B": "09:00-22:00 resumable timer",
    "C": "Local tank threshold",
    "D": "Measured spare capacity",
    "E": "Deadline scheduling with day-lag demand and solar",
    "E_model": "Deadline scheduling with neighbourhood load forecast and day-lag solar",
}
