"""Common pump admission and AC-side energy accounting for the offline service study."""

from collections.abc import Callable
from dataclasses import dataclass
from itertools import product
from math import hypot, isfinite

_EPS = 1e-9
Request = tuple[int, float, float]  # pump index, kW, kvar


def import_fits(p_kw: float, q_kvar: float, limit_kva: float) -> bool:
    """Check a forward import. Reverse flows have a separate thermal check."""
    return p_kw >= 0 and hypot(p_kw, q_kvar) <= limit_kva + _EPS


@dataclass(frozen=True)
class PumpBudget:
    """The communicated allowance and current thermal capacity, both in kVA."""

    limit_kva: float
    thermal_kva: float
    offline: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not (self.limit_kva >= 0 and self.thermal_kva >= 0):
            raise ValueError("limits must be non-negative kVA")

    def select(
        self,
        base_kw: float,
        base_kvar: float,
        requests: list[Request],
        battery_kw: Callable[[float], float] | None = None,
    ) -> tuple[set[int], bool]:
        """Select requested setpoints only. A battery preview must leave SoC unchanged."""
        if not isfinite(base_kw) or not isfinite(base_kvar):
            raise ValueError("invalid fixed power")
        if len(requests) > 4 or len({i for i, _, _ in requests}) != len(requests):
            raise ValueError("expected at most four unique pumps")
        for _, p, q in requests:
            if not (isfinite(p) and p > 0 and isfinite(q)):
                raise ValueError("invalid pump power")

        def fits(p: float, q: float) -> bool:
            if battery_kw is not None:
                p -= battery_kw(p)
            if p < 0:
                return hypot(p, q) <= self.thermal_kva + _EPS
            return import_fits(p, q, min(self.limit_kva, self.thermal_kva))

        fixed_infeasible = not fits(base_kw, base_kvar)
        # The empty subset was checked above. In descending lexicographic order, keeping
        # an earlier request takes precedence over admitting any later requests.
        for mask in product((True, False), repeat=len(requests)):
            if not any(mask):
                break
            p, q = base_kw, base_kvar
            for on, (_, dp, dq) in zip(mask, requests, strict=True):
                if on:
                    p += dp
                    q += dq
            if fits(p, q):
                return {r[0] for on, r in zip(mask, requests, strict=True) if on}, fixed_infeasible
        return set(), fixed_infeasible


def select_pumps(
    base_kw: float, base_kvar: float, requests: list[Request], limit_kva: float, thermal_kva: float
) -> tuple[set[int], bool]:
    """Return admitted indices and whether fixed load alone breaches either limit.

    Base kW is signed after PV. Requests are in priority order. Use positive infinity
    for an unlimited upstream allowance. The caller handles outages separately.
    """
    return PumpBudget(limit_kva, thermal_kva).select(base_kw, base_kvar, requests)


def energy_flows(
    pv_kw: float, load_kw: float, charge_kw: float = 0.0, discharge_kw: float = 0.0
) -> dict[str, float]:
    """Allocate realised AC power. Load excludes charging. Inputs are nonnegative.

    Credit discharge to load first (critical-bus discharge cannot export), then PV
    to remaining demand, then surplus PV to charging. Any remainder is exported.
    PV is already net of curtailment. Discharge is never credited as new generation.
    """
    if not all(isfinite(x) and x >= 0 for x in (pv_kw, load_kw, charge_kw, discharge_kw)):
        raise ValueError("expected finite, non-negative AC powers")
    if charge_kw and discharge_kw:
        raise ValueError("simultaneous charge and discharge")
    demand = max(0.0, load_kw - discharge_kw)
    direct = min(pv_kw, demand)
    pv_charge = min(pv_kw - direct, charge_kw)
    grid_charge = charge_kw - pv_charge
    pv_export = pv_kw - direct - pv_charge
    battery_export = max(0.0, discharge_kw - load_kw)
    imported = demand - direct + grid_charge
    exported = pv_export + battery_export
    residual = pv_kw + discharge_kw + imported - load_kw - charge_kw - exported
    if not isfinite(residual) or abs(residual) >= 1e-6:
        raise ValueError("AC power residual exceeds tolerance")
    return {
        "pv_kw": pv_kw,
        "direct_pv_kw": direct,
        "pv_charge_kw": pv_charge,
        "grid_charge_kw": grid_charge,
        "pv_export_kw": pv_export,
        "battery_export_kw": battery_export,
        "import_kw": imported,
        "export_kw": exported,
        "discharge_kw": discharge_kw,
    }
