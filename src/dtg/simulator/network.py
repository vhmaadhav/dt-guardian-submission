"""LV network proxy: feeder voltage drop, reverse flow, normalised constraint slacks and binding label (#96).

SIMPLIFIED. This is not a power-flow solution. OpenDSS (#47) will replace it. Each LV feeder is one
lumped impedance from the DT busbar to a load centre, with a voltage drop

    dV_pu = (R P + X Q) / V^2,   V = 433 V line-to-line, P and Q total three-phase kW and kvar,

positive P is import. The voltage at the feeder is ``source_pu - dV_pu``, so export (P < 0) raises it.
The transformer's own impedance and the busbar voltage regulation are not modelled. Feeder impedances
and lengths are calibration variables (``network.voltage`` in ``config/assumptions.yaml``).

Feeder allocation (per step, in kW and kvar):

* load: each load belongs to the feeder in its ``loads_meta`` row (F1, F2 or F3);
* PV: split by ``pv.feeder_split_f1_pct`` and ``pv.feeder_split_f3_pct`` (F2 gets the rest, zero by config);
* battery: a critical-bus battery discharges into the critical-bus feed (F3); an LV-busbar battery is
  shared by feeders in proportion to their BAU gross load at that step.

Binding constraint. Each constraint has a normalised slack: the fraction of its allowed margin still unused,
``(limit - value) / (limit - reference)``. Zero is at the limit, negative is a violation, and the reference is
the nominal value (1.0 pu for voltage) or zero. A step is labelled with the constraint of smallest slack when
that slack is below ``dispatch.binding_tolerance``; otherwise ``none``. The constraints are:

* ``thermal``: planned or realised kVA against the thermal limit (headroom for DT Guardian; steady-state
  kVA at the normal hot-spot and top-oil limits and the current limit for other controllers);
* ``ageing``: kVA at which the steady-state hot spot reaches the ageing reference (98 C non-upgraded paper);
* ``reverse_flow``: net export against ``dispatch.reverse_flow_k`` times the rating (kW);
* ``voltage_high`` and ``voltage_low``: the worst feeder voltage proxy against the limits.
"""

from __future__ import annotations

import functools
import math
from dataclasses import dataclass
from typing import Any

import pandas as pd

from dtg.config import value
from dtg.dispatch.assets import BESS_CRITICAL_BUS
from dtg.thermal.model import (
    AGEING_REFERENCE_HOT_SPOT_C,
    UPGRADED_PAPER_REFERENCE_C,
    ThermalParams,
    steady_state,
)

FEEDERS = ("F1", "F2", "F3")
CONSTRAINTS = ("thermal", "ageing", "reverse_flow", "voltage_high", "voltage_low")
BINDING_LABELS = (*CONSTRAINTS, "none")
EPS = 1e-9
_BISECT_ITERATIONS = 50


@dataclass(frozen=True)
class VoltageModel:
    """Per-feeder impedance and limits, from ``network.voltage``."""

    r_ohm: dict[str, float]
    x_ohm: dict[str, float]
    v_ll: float
    source_pu: float
    v_max: float
    v_min: float

    @classmethod
    def from_config(cls, cfg: dict[str, Any]) -> VoltageModel:
        per_km_r = float(value(cfg, "network.voltage.r_ohm_per_km"))
        per_km_x = float(value(cfg, "network.voltage.x_ohm_per_km"))
        lengths = {f: float(value(cfg, f"network.voltage.feeder_length_km_{f.lower()}")) for f in FEEDERS}
        return cls(
            r_ohm={f: per_km_r * lengths[f] for f in FEEDERS},
            x_ohm={f: per_km_x * lengths[f] for f in FEEDERS},
            v_ll=float(value(cfg, "network.voltage.v_nominal_ll_v")),
            source_pu=float(value(cfg, "network.voltage.source_pu")),
            v_max=float(value(cfg, "network.voltage.v_max_pu")),
            v_min=float(value(cfg, "network.voltage.v_min_pu")),
        )

    @property
    def kappa(self) -> float:
        """V^2 / 1000: converts ohm times kW plus ohm times kvar into a per-unit voltage drop times kappa."""
        return self.v_ll**2 / 1000.0

    def drop_pu(self, feeder: str, p_kw: float, q_kvar: float) -> float:
        """Voltage drop in pu on ``feeder`` for total three-phase P and Q (positive is import)."""
        return (self.r_ohm[feeder] * p_kw + self.x_ohm[feeder] * q_kvar) / self.kappa

    def voltage_pu(self, feeder: str, p_kw: float, q_kvar: float) -> float:
        """Feeder voltage proxy in pu. Export raises it, import lowers it."""
        return self.source_pu - self.drop_pu(feeder, p_kw, q_kvar)


def feeder_pv_shares(cfg: dict[str, Any]) -> dict[str, float]:
    """Fraction of PV output per feeder, from ``pv.feeder_split_f1_pct`` and ``pv.feeder_split_f3_pct``."""
    f1 = float(value(cfg, "pv.feeder_split_f1_pct")) / 100.0
    f3 = float(value(cfg, "pv.feeder_split_f3_pct")) / 100.0
    f2 = 1.0 - f1 - f3
    if min(f1, f2, f3) < -EPS:
        raise ValueError("pv feeder split must be non-negative and not exceed 100 %")
    return {"F1": f1, "F2": max(f2, 0.0), "F3": f3}


def load_feeder_shares(loads, index: pd.DatetimeIndex) -> pd.DataFrame:
    """BAU gross load share per feeder on ``index`` (rows sum to 1). Gaps use the nearest known share."""
    feeder_of = loads.meta.set_index("id")["feeder"]
    by_feeder = loads.p_kw.T.groupby(feeder_of.reindex(loads.p_kw.columns).to_numpy()).sum().T
    by_feeder = by_feeder.reindex(columns=list(FEEDERS), fill_value=0.0)
    total = by_feeder.sum(axis=1)
    shares = by_feeder.div(total.where(total > EPS), axis=0)
    shares.loc[total <= EPS] = 1.0 / len(FEEDERS)
    return shares.reindex(index).ffill().bfill().fillna(1.0 / len(FEEDERS))


def bess_feeder_shares(topology: str, load_shares: pd.DataFrame) -> pd.DataFrame:
    """Battery share per feeder: all on F3 for a critical-bus battery, load shares for an LV-busbar one."""
    if topology == BESS_CRITICAL_BUS:
        out = pd.DataFrame(0.0, index=load_shares.index, columns=list(FEEDERS))
        out["F3"] = 1.0
        return out
    return load_shares.copy()


def feeder_flows(
    p_kw: pd.Series,
    q_kvar: pd.Series,
    feeder_of: pd.Series,
    pv_kw: float,
    pv_share: dict[str, float],
    bess_kw: float,
    bess_share: pd.Series | dict[str, float],
) -> dict[str, tuple[float, float]]:
    """Realised (P, Q) per feeder in kW and kvar. ``p_kw`` is load consumption, ``bess_kw`` is + discharge.

    The feeder P values sum to ``sum(p_kw) - bess_kw - pv_kw``, the net DT import the runner records.
    """
    load_p = p_kw.groupby(feeder_of.reindex(p_kw.index).to_numpy()).sum()
    load_q = q_kvar.groupby(feeder_of.reindex(q_kvar.index).to_numpy()).sum()
    flows = {}
    for f in FEEDERS:
        p = float(load_p.get(f, 0.0)) - pv_kw * pv_share.get(f, 0.0) - bess_kw * float(bess_share[f])
        q = float(load_q.get(f, 0.0))
        flows[f] = (p, q)
    return flows


@functools.lru_cache(maxsize=65536)
def kva_at_hot_spot(limit_c: float, ambient_c: float, params: ThermalParams) -> float:
    """Steady-state apparent power (kVA) at which the hot spot reaches ``limit_c`` (bisection on kVA)."""
    return _kva_where(lambda kva: steady_state(kva, ambient_c, params).hot_spot_c, limit_c, params)


@functools.lru_cache(maxsize=65536)
def kva_at_top_oil(limit_c: float, ambient_c: float, params: ThermalParams) -> float:
    """Steady-state apparent power (kVA) at which the top oil reaches ``limit_c``."""
    return _kva_where(lambda kva: steady_state(kva, ambient_c, params).top_oil_c, limit_c, params)


def _kva_where(temperature, limit_c: float, params: ThermalParams) -> float:
    hi = 3.0 * params.rated_kva
    if temperature(0.0) >= limit_c:
        return 0.0
    if temperature(hi) < limit_c:
        return hi
    lo = 0.0
    for _ in range(_BISECT_ITERATIONS):
        mid = 0.5 * (lo + hi)
        if temperature(mid) < limit_c:
            lo = mid
        else:
            hi = mid
    return lo


def ageing_reference_c(params: ThermalParams) -> float:
    """Hot spot at which relative ageing is 1.0 for the asset's paper type."""
    return AGEING_REFERENCE_HOT_SPOT_C if params.paper == "non_upgraded" else UPGRADED_PAPER_REFERENCE_C


def normalised_slacks(
    *,
    kva: float,
    p_kw: float,
    thermal_kva: float,
    ageing_kva: float,
    v_high: float,
    v_low: float,
    rated_kva: float,
    reverse_flow_k: float,
    model: VoltageModel,
) -> dict[str, float]:
    """Normalised slack per constraint (fraction of its margin still unused). NaN inputs are skipped."""
    out: dict[str, float] = {}
    if math.isfinite(thermal_kva):
        out["thermal"] = (thermal_kva - kva) / max(thermal_kva, EPS)
    if math.isfinite(ageing_kva):
        out["ageing"] = (ageing_kva - kva) / max(ageing_kva, EPS)
    cap = reverse_flow_k * rated_kva
    reverse = max(0.0, -p_kw)
    out["reverse_flow"] = (cap - reverse) / max(cap, EPS)
    if math.isfinite(v_high):
        out["voltage_high"] = (model.v_max - v_high) / (model.v_max - model.source_pu)
    if math.isfinite(v_low):
        out["voltage_low"] = (v_low - model.v_min) / (model.source_pu - model.v_min)
    return out


def binding_label(slacks: dict[str, float], tolerance: float) -> str:
    """The constraint of smallest normalised slack if it is below ``tolerance``, otherwise ``none``."""
    if not slacks:
        return "none"
    name, slack = min(slacks.items(), key=lambda item: item[1])
    return name if slack < tolerance else "none"
