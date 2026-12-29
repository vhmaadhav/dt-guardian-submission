"""Per-step RL cost, using the MILP objective's weights, ageing function and fairness burden.

The reward is ``-(sum of cost terms)`` in INR-equivalent units, with every weight read from
``config/assumptions.yaml`` (``dispatch.weights.*`` and ``dispatch.ageing.*``). Nothing is re-tuned for RL.
Each term is the realised counterpart of the MILP term of the same role (``info["reward_terms"]`` keys):

* ``energy_inr``: energy x h x (EV tariff x EV kW + grid ToD price x other import). MILP: ``energy``.
* ``discomfort_inr``: discomfort x h x curtailed kW (opt-in AC circuits). MILP: ``discomfort``.
* ``fairness_inr``: fairness x max(7-day burden - tier median, 0) x step minutes, per circuit curtailed in the
  step. MILP: ``fairness``.
* ``ageing_inr``: economic ageing cost of the realised kVA at the actual ambient (life cost per hour x h x
  relative ageing at steady state). MILP: economic ageing mode.
* ``degradation_inr``: degradation x h x battery throughput kW (charge plus discharge). MILP: ``degradation``.
* ``unserved_essential_inr``: unmet_essential x h x critical-bus demand not served in an outage.
  MILP: ``unmet_essential`` (kWh), separately from non-essential EV/pump shortfalls.
* ``ev_shortfall_inr``: unmet x energy still needed at a controllable session's departure. MILP: ``unmet``
  (EV kWh).
* ``pump_shortfall_inr``: unmet x undelivered pump energy when its daily service window closes.
  MILP: ``unmet`` (missing run-minutes converted to kWh).
* ``thermal_slack_inr``: slack x max(realised kVA - headroom now, 0). MILP: ``slack`` (kW-step).
* ``thermal_limit_excess_inr``: slack x degC above the normal hot-spot and top-oil limits. The MILP has
  no such term (its thermal limits are hard constraints checked after the solve).

Not in v1: voltage slack. The runner logs an LV feeder voltage proxy (``v_proxy_max_pu``,
``v_proxy_min_pu``) but no network solve feeds the reward; the term is added once the network constraints
are priced (#48). The ageing mode must be ``economic`` (the default); the hinge mode
needs the dispatcher's planning headroom and is refused here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from dtg.config import value
from dtg.dispatch.assets import FlexLoad
from dtg.dispatch.fairness import BurdenTracker
from dtg.dispatch.optimizer import economic_step_cost_inr
from dtg.simulator.plant import StepResult
from dtg.simulator.renewable import tod_price
from dtg.thermal.model import ThermalCriterion, ThermalParams

TERM_NAMES = (
    "energy_inr",
    "discomfort_inr",
    "fairness_inr",
    "ageing_inr",
    "degradation_inr",
    "unserved_essential_inr",
    "ev_shortfall_inr",
    "pump_shortfall_inr",
    "thermal_slack_inr",
    "thermal_limit_excess_inr",
)


@dataclass(frozen=True)
class RewardWeights:
    """Weights read from the assumptions register. Frozen so one run cannot change them mid-episode."""

    step_hours: float
    step_minutes: float
    energy: float
    discomfort: float
    fairness: float
    degradation: float
    slack: float
    unmet: float
    unmet_essential: float

    @classmethod
    def from_config(cls, cfg: dict) -> RewardWeights:
        mode = str(value(cfg, "dispatch.ageing.mode"))
        if mode != "economic":
            raise ValueError(f"the RL reward needs dispatch.ageing.mode 'economic', got {mode!r}")
        weights = {k: float(value(cfg, f"dispatch.weights.{k}")) for k in cls.__dataclass_fields__}
        return cls(**weights)


class RewardModel:
    """Stateful only in the burden tracker (the rolling seven-day curtailment, as the MILP keeps it)."""

    def __init__(
        self, cfg: dict, params: ThermalParams, criterion: ThermalCriterion, flex: dict[str, FlexLoad]
    ):
        self.cfg = cfg
        self.params = params
        self.criterion = criterion
        self.flex = flex
        self.weights = RewardWeights.from_config(cfg)
        self.burden = BurdenTracker()
        self.hot_spot_max = float(criterion.hot_spot_max_c)
        self.top_oil_max = float(criterion.top_oil_max_c)

    def evaluate(
        self,
        *,
        t: pd.Timestamp,
        result: StepResult,
        row: dict,
        supply: bool,
        headroom_now: float,
        eligible_ac: list[str],
        ev_shortfall_kwh: float,
        pump_shortfall_kwh: float = 0.0,
    ) -> tuple[float, dict[str, float]]:
        """Return ``(reward, terms)`` for the step just applied. ``row`` is the logged timeseries row."""
        w = self.weights
        h = w.step_hours
        t = pd.Timestamp(t)
        grid_price = float(tod_price(pd.DatetimeIndex([t]), self.cfg).iloc[0])
        ev_price = float(tod_price(pd.DatetimeIndex([t]), self.cfg, category="ev").iloc[0])
        # Plant.dt_p_kw is before PV; the runner row is the realised net import used by metrics.grid.
        grid_import = float(row["dt_p_kw"]) if supply else 0.0
        ev_kw = float(row["ev_kw"])
        terms = dict.fromkeys(TERM_NAMES, 0.0)
        grid_part = max(grid_import - ev_kw, 0.0)
        terms["energy_inr"] = w.energy * h * (ev_price * ev_kw + grid_price * grid_part)
        terms["discomfort_inr"] = w.discomfort * h * float(result.curtailed_kw)

        # Fairness: as in the MILP, each curtailed circuit pays its burden above the tier median (before
        # this step's curtailment is added).
        if eligible_ac:
            minutes = {k: v[0] for k, v in self.burden.totals(t, eligible_ac).items()}
            median = float(np.median(list(minutes.values())))
            for cid in eligible_ac:
                reduction = float(result.realised_kw.get(cid, 0.0)) if supply else 0.0
                if reduction > 1e-9:
                    terms["fairness_inr"] += w.fairness * max(minutes[cid] - median, 0.0) * w.step_minutes
                    self.burden.add(t, cid, w.step_minutes, reduction * h)

        kva = float(row["dt_kva"])
        ambient_c = float(row["ambient_c"])
        terms["ageing_inr"] = economic_step_cost_inr(self.cfg, self.params, kva, ambient_c)
        terms["degradation_inr"] = w.degradation * h * abs(float(result.bess_p_kw))
        terms["unserved_essential_inr"] = w.unmet_essential * h * float(result.critical_unserved_kw)
        terms["ev_shortfall_inr"] = w.unmet * float(ev_shortfall_kwh)
        terms["pump_shortfall_inr"] = w.unmet * float(pump_shortfall_kwh)
        if supply and math.isfinite(headroom_now):
            terms["thermal_slack_inr"] = w.slack * max(kva - headroom_now, 0.0)
        hot_excess = max(float(row["hot_spot_c"]) - self.hot_spot_max, 0.0)
        top_excess = max(float(row["top_oil_c"]) - self.top_oil_max, 0.0)
        terms["thermal_limit_excess_inr"] = w.slack * (hot_excess + top_excess)
        cost = sum(terms.values())
        return -cost, terms
