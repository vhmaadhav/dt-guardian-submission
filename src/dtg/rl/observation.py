"""Observation vector for the RL environment: documented, normalised features in [0, 1].

Every feature is computed from what a local controller sees at the start of a step: the forecast, the thermal
state and headroom, the plant's device states and the supply schedule. The environment and the policy adapter
(:class:`dtg.rl.policies.PolicyController`) both use :class:`ObservationBuilder`, so a policy sees the same
vector in training and in the headline runner. ``docs/rl.md`` gives the table; :func:`feature_names` is the
authoritative order.

Scales (documented constants, not calibrated): ambient and forecast ambient over 0 to 50 degC; top oil and hot
spot over 0 to 150 degC; DT kVA and headroom in per unit of the rated kVA, clipped at 2 pu; outage elapsed
over
24 h; EV energy over the fleet's daily need; prices over the highest grid band and the EV tariff. A value
outside its scale is clipped, never wrapped.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from dtg.config import value
from dtg.dispatch.assets import ControlLevel, FlexLoad
from dtg.dispatch.types import Observation
from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP
from dtg.simulator.loads import LoadSet
from dtg.simulator.plant import Plant
from dtg.simulator.renewable import tod_price
from dtg.thermal.model import ThermalParams

AMBIENT_SCALE_C = 50.0
TEMP_SCALE_C = 150.0
PU_SCALE = 2.0
OUTAGE_SCALE_STEPS = 96
STEP_MIN = float(STEP / pd.Timedelta(minutes=1))
QUANTILES = (0.1, 0.5, 0.9)
MIN_HORIZON_STEPS = 1
MAX_HORIZON_STEPS = 96


def feature_names(horizon_steps: int) -> tuple[str, ...]:
    """Names of the observation features, in vector order, for ``horizon_steps`` forecast steps."""
    if not MIN_HORIZON_STEPS <= horizon_steps <= MAX_HORIZON_STEPS:
        raise ValueError(f"horizon_steps must be in [{MIN_HORIZON_STEPS}, {MAX_HORIZON_STEPS}]")
    names = ["time_sin", "time_cos", "season_summer", "ambient_now"]
    names += [f"ambient_fc_{k}" for k in range(horizon_steps)]
    names += [f"dt_p{round(q * 100)}_fc_{k}" for k in range(horizon_steps) for q in QUANTILES]
    names += [
        "top_oil",
        "hot_spot",
        "headroom_now",
        "bess_soc",
        "bess_present",
        "supply_available",
        "outage_elapsed",
        "ev_energy_remaining",
        "ev_present",
        "pump_run_remaining",
        "ac_available_frac",
        "ac_budget_remaining",
        "price_grid",
        "price_ev",
    ]
    return tuple(names)


def _clip01(x: float) -> float:
    if not math.isfinite(x):
        return 0.0
    return min(1.0, max(0.0, x))


class ObservationBuilder:
    """Stateful only in the outage counter: it counts consecutive steps without supply.

        Create one builder per episode (or per controller run). Call :meth:`build` exactly once per step, in
    order.
    """

    def __init__(
        self,
        cfg: dict,
        plant: Plant,
        loads: LoadSet,
        thermal: ThermalParams,
        *,
        horizon_steps: int = 8,
    ) -> None:
        self.names = feature_names(horizon_steps)
        self.horizon_steps = horizon_steps
        self.cfg = cfg
        self.plant = plant
        self.flex: dict[str, FlexLoad] = {f.id: f for f in loads.flex_loads}
        self.rated_kva = float(thermal.rated_kva)
        self.summer_months = {int(m) for m in value(cfg, "tariff.grid_tod_summer_months")}
        bands = list(value(cfg, "tariff.grid_tod_summer_bands")) + list(
            value(cfg, "tariff.grid_tod_winter_bands")
        )
        max_band_pct = max(abs(float(pct)) for _, _, pct in bands)
        self.grid_price_scale = float(value(cfg, "tariff.grid_base_inr_kwh")) * (1.0 + max_band_pct / 100.0)
        self.ev_price_scale = float(value(cfg, "tariff.lmv11_ev_public_lt_inr_kwh"))
        self.n_vehicles = int(value(cfg, "ev_yard.vehicles"))
        self.ev_energy_scale_kwh = self.n_vehicles * float(value(cfg, "ev_yard.daily_need_kwh"))
        self.outage_steps = 0

    def build(
        self,
        *,
        obs: Observation,
        forecast: QuantileForecast,
        headroom_kva: np.ndarray,
        ambient_fc_c: np.ndarray,
        supply: bool,
    ) -> np.ndarray:
        """Return the observation for the step at ``obs.t`` as a float32 vector in [0, 1]."""
        t = pd.Timestamp(obs.t)
        n = self.horizon_steps
        self.outage_steps = 0 if supply else self.outage_steps + 1
        minute = t.hour * 60 + t.minute
        angle = 2.0 * math.pi * minute / 1440.0
        values: list[float] = [
            (math.sin(angle) + 1.0) / 2.0,
            (math.cos(angle) + 1.0) / 2.0,
            1.0 if t.month in self.summer_months else 0.0,
            _clip01(obs.ambient_c / AMBIENT_SCALE_C),
        ]
        values += [_clip01(float(ambient_fc_c[k]) / AMBIENT_SCALE_C) for k in range(n)]
        pu_scale = PU_SCALE * self.rated_kva
        for k in range(n):
            values += [_clip01(float(forecast.quantiles[q][k]) / pu_scale) for q in QUANTILES]
        headroom_now = float(headroom_kva[0]) if len(headroom_kva) else math.nan
        values += [
            _clip01(obs.thermal.top_oil_c / TEMP_SCALE_C),
            _clip01(obs.thermal.hot_spot_c / TEMP_SCALE_C),
            _clip01(headroom_now / pu_scale),
        ]
        bess = self.plant.bess
        values += [
            0.0 if bess is None else _clip01(bess.soc),
            0.0 if bess is None else 1.0,
            1.0 if supply else 0.0,
            _clip01(self.outage_steps / OUTAGE_SCALE_STEPS),
        ]
        states = self.plant.device_states(t)
        online = obs.endpoint_online
        ev_energy = 0.0
        ev_present = 0
        for sid, s in states["ev"].items():
            if s["present"] and self.flex[sid].controllable and online.get(sid, True):
                ev_present += 1
                ev_energy += s["remaining_kwh"]
        values += [
            _clip01(ev_energy / self.ev_energy_scale_kwh),
            _clip01(ev_present / max(1, self.n_vehicles)),
        ]
        target_min = 0.0
        remaining_min = 0.0
        for did, ps in states["pumps"].items():
            target = float(self.flex[did].daily_run_h or 0.0) * 60.0
            target_min += target
            remaining_min += max(0.0, target - ps["run_minutes_today"])
        values.append(_clip01(remaining_min / target_min) if target_min > 0 else 0.0)
        circuits = [
            cid
            for cid, f in self.flex.items()
            if f.control is ControlLevel.OPT_IN and f.controllable and online.get(cid, True)
        ]
        available = 0
        budget = 0.0
        for cid in circuits:
            c = states["curtailment"][cid]
            cont_left = max(0.0, c["max_curtail_continuous_min"] - c["curtailed_continuous_min"])
            day_left = max(0.0, c["max_curtail_daily_min"] - c["curtailed_min_today"])
            available += cont_left >= STEP_MIN and day_left >= STEP_MIN
            budget += min(
                1.0, min(cont_left / c["max_curtail_continuous_min"], day_left / c["max_curtail_daily_min"])
            )
        values += [
            available / len(circuits) if circuits else 0.0,
            budget / len(circuits) if circuits else 0.0,
        ]
        index = pd.DatetimeIndex([t])
        grid_price = float(tod_price(index, self.cfg).iloc[0])
        ev_price = float(tod_price(index, self.cfg, category="ev").iloc[0])
        values += [
            _clip01(grid_price / self.grid_price_scale),
            _clip01(ev_price / self.ev_price_scale),
        ]
        vector = np.asarray(values, dtype=np.float32)
        if vector.shape != (len(self.names),):
            raise RuntimeError(f"observation has {vector.shape[0]} features, expected {len(self.names)}")
        return vector
