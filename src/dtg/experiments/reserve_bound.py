"""Physical lower bound on essential energy not served (EENS) for one battery."""

from math import isfinite

import numpy as np
from numpy.typing import ArrayLike

from dtg.dispatch.assets import Bess
from dtg.schema import STEP

STEP_H = STEP.total_seconds() / 3600


def minimum_eens_kwh(critical_kw: ArrayLike, supply_available: ArrayLike, bess: Bess | None) -> float:
    """Return the minimum outage shortfall for consecutive 15-minute observations.

    Inputs are parallel one-dimensional arrays of total critical demand (kW) and
    grid availability (boolean or 0/1). Pass the battery at the start of the
    first step. The calculation leaves the battery and both arrays unchanged.

    Both simulator topologies automatically serve the critical bus in an outage,
    with no islanded charging or other generation. Measure stored energy in kWh
    deliverable at the bus above minimum SoC. At a grid step, charging at maximum
    power up to the capacity limit gives the largest possible next energy. At an
    outage step the mandatory delivery is min(energy, demand, inverter limit).
    Both that delivery and the remaining energy are nondecreasing in starting
    energy. By induction, maximum grid charging and no grid discharge maximize
    delivery at every outage step, even with short gaps or partial outages.

    This is exact when grid charging is unconstrained apart from the battery.
    Additional thermal, network or dispatch constraints can only raise the bound.
    """
    demand = np.asarray(critical_kw)
    grid = np.asarray(supply_available)
    if demand.ndim != 1 or grid.shape != demand.shape:
        raise ValueError("critical_kw and supply_available must be equal-length 1D arrays")
    if demand.dtype.kind not in "iuf" or not np.isfinite(demand).all() or (demand < 0).any():
        raise ValueError("critical_kw must contain finite nonnegative numbers")
    if grid.dtype.kind not in "biuf" or not ((grid == 0) | (grid == 1)).all():
        raise ValueError("supply_available must contain booleans or 0/1")

    if bess is None:
        return float(demand[grid == 0].sum(dtype=float) * STEP_H)
    if not isfinite(bess.energy_kwh) or bess.energy_kwh <= 0:
        raise ValueError("energy_kwh must be finite and positive")
    if not isfinite(bess.p_max_kw) or bess.p_max_kw <= 0:
        raise ValueError("p_max_kw must be finite and positive")
    if not 0 <= bess.soc_min < bess.soc_max <= 1 or not bess.soc_min <= bess.soc <= bess.soc_max:
        raise ValueError("initial SoC must be within valid battery limits")
    if not (0 < bess.eta_charge <= 1 and 0 < bess.eta_discharge <= 1):
        raise ValueError("battery efficiencies must be in (0, 1]")

    deliverable_kwh = bess.energy_kwh * bess.eta_discharge
    capacity = (bess.soc_max - bess.soc_min) * deliverable_kwh
    energy = (bess.soc - bess.soc_min) * deliverable_kwh
    step_limit = bess.p_max_kw * STEP_H
    recharge = step_limit * bess.eta_charge * bess.eta_discharge
    missing = 0.0
    for kw, available in zip(demand, grid, strict=True):
        if available:
            energy = min(capacity, energy + recharge)
        else:
            need = float(kw) * STEP_H
            served = min(need, step_limit, energy)
            energy -= served
            missing += need - served
    return float(missing)
