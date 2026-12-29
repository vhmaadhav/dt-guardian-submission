"""Distribution transformer thermal twin: IEC 60076-7-style difference equations for ONAN units.

Parameter and state types are defined in #11. Implementation: #28 (``steady_state``, ``step``,
top-oil and hot-spot difference equations), #29 (``relative_ageing``, loss-of-life integration and
``simulate``), #30 (``headroom``, implemented in :mod:`dtg.thermal.headroom` and re-exported here).
Parameter values come from config (``thermal_profiles`` in ``config/assumptions.yaml``, selected by
``transformer.thermal_profile``; see ``docs/thermal-method.md``, "Asset profiles"). None are hard-coded
here except the standard's ageing reference point (98 degC) and the ONAN cooling class.
The IEEE C57.91 cross-check (#31) is a separate model behind the same interface.
"""

import math
from dataclasses import dataclass
from typing import Any, Literal, cast

import numpy as np
import pandas as pd

from dtg.config import value

PaperType = Literal["non_upgraded", "upgraded"]
PAPER_TYPES: tuple[str, ...] = ("non_upgraded", "upgraded")
CRITERION_MODES: tuple[str, ...] = ("normal", "emergency")
AGEING_REFERENCE_HOT_SPOT_C = 98.0  # relative ageing is 1.0 here, for non-upgraded paper
UPGRADED_PAPER_REFERENCE_C = 110.0  # relative ageing is 1.0 here, for thermally upgraded paper
DEFAULT_SUBSTEP_MIN = 1.0  # internal sub-step inside a 15-min dispatch step


@dataclass(frozen=True)
class ThermalParams:
    """Ambient-independent IEC 60076-7 parameters for one asset. Every value comes from config (#16)."""

    rated_kva: float  # kVA, nameplate rating
    cooling: Literal["ONAN"]  # cooling class; only ONAN is modelled
    delta_theta_or_k: float  # K, top-oil rise over ambient at rated losses (#16)
    delta_theta_hr_k: float  # K, hot-spot-to-top-oil gradient at rated current, H*gr (#16)
    r_loss_ratio: float  # R, ratio of load loss to no-load loss at rated (#16)
    x_oil_exp: float  # x, exponent of top-oil rise against losses (profile key ``x``)
    y_winding_exp: float  # y, exponent of winding gradient against current (profile key ``y``)
    k11: float  # top-oil step-response factor
    k21: float  # hot-spot step-response factor, first term
    k22: float  # hot-spot step-response factor, second term
    tau_o_min: float  # min, top-oil time constant (profile key ``tau_o``)
    tau_w_min: float  # min, winding time constant (profile key ``tau_w``)
    paper: PaperType = "non_upgraded"  # paper class for relative ageing
    profile: str = "custom"  # name of the thermal profile these values came from

    @classmethod
    def from_config(cls, cfg: dict[str, Any], profile: str | None = None) -> "ThermalParams":
        """Build parameters for one asset profile from a loaded assumptions mapping.

        ``profile`` names an entry of ``thermal_profiles`` in the config. ``None`` selects
        ``transformer.thermal_profile`` (the default asset). The profile's rated hot spot must equal
        ``reference_ambient_c + delta_theta_or_k + delta_theta_hr_k``, otherwise the config is
        inconsistent and this raises.
        """
        cooling = str(value(cfg, "transformer.cooling"))
        if not cooling.startswith("ONAN"):
            raise ValueError(f"thermal model supports ONAN only, config says {cooling!r}")
        name = str(value(cfg, "transformer.thermal_profile")) if profile is None else profile
        profiles = cfg.get("thermal_profiles", {})
        if name not in profiles:
            raise ValueError(f"unknown thermal profile {name!r}; config has {sorted(profiles)}")

        def leaf(key: str) -> Any:
            return value(cfg, f"thermal_profiles.{name}.{key}")

        profile_cooling = str(leaf("cooling"))
        if not profile_cooling.startswith("ONAN"):
            raise ValueError(f"thermal profile {name!r} must be ONAN, config says {profile_cooling!r}")
        paper = str(leaf("paper"))
        if paper not in PAPER_TYPES:
            raise ValueError(f"thermal_profiles.{name}.paper must be one of {PAPER_TYPES}, got {paper!r}")
        rise_sum = (
            float(leaf("reference_ambient_c"))
            + float(leaf("delta_theta_or_k"))
            + float(leaf("delta_theta_hr_k"))
        )
        if abs(rise_sum - float(leaf("rated_hot_spot_c"))) > 0.01:
            raise ValueError(
                f"thermal profile {name!r}: reference_ambient_c + delta_theta_or_k + delta_theta_hr_k = "
                f"{rise_sum:g} degC, but rated_hot_spot_c = {leaf('rated_hot_spot_c')}"
            )
        return cls(
            rated_kva=float(value(cfg, "transformer.rating_kva")),
            cooling="ONAN",
            delta_theta_or_k=float(leaf("delta_theta_or_k")),
            delta_theta_hr_k=float(leaf("delta_theta_hr_k")),
            r_loss_ratio=float(leaf("r_loss_ratio")),
            x_oil_exp=float(leaf("x")),
            y_winding_exp=float(leaf("y")),
            k11=float(leaf("k11")),
            k21=float(leaf("k21")),
            k22=float(leaf("k22")),
            tau_o_min=float(leaf("tau_o")),
            tau_w_min=float(leaf("tau_w")),
            paper=cast(PaperType, paper),
            profile=name,
        )

    def min_time_constant_min(self) -> float:
        """Smallest of k22*tau_w, tau_o/k22 and k11*tau_o, in minutes (sets the stability limit)."""
        return min(self.k22 * self.tau_w_min, self.tau_o_min / self.k22, self.k11 * self.tau_o_min)


@dataclass(frozen=True)
class ThermalCriterion:
    """Operating limits for one asset profile. Limits are asset-specific, never a universal constant."""

    hot_spot_max_c: float  # degC
    top_oil_max_c: float  # degC
    current_max_pu: float  # pu of rated current
    ageing_budget: float  # rolling 24 h mean relative ageing rate (dimensionless)
    mode: Literal["normal", "emergency"]

    @classmethod
    def from_config(cls, cfg: dict[str, Any], mode: str = "normal") -> "ThermalCriterion":
        """Build the normal or emergency criterion from ``thermal_criterion`` in the assumptions."""
        if mode not in CRITERION_MODES:
            raise ValueError(f"mode must be one of {CRITERION_MODES}, got {mode!r}")
        prefix = f"thermal_criterion.{mode}_"
        return cls(
            hot_spot_max_c=float(value(cfg, prefix + "hot_spot_max_c")),
            top_oil_max_c=float(value(cfg, prefix + "top_oil_max_c")),
            current_max_pu=float(value(cfg, prefix + "current_max_pu")),
            ageing_budget=float(value(cfg, "thermal_criterion.ageing_budget_24h_max")),
            mode=cast(Literal["normal", "emergency"], mode),
        )


@dataclass(frozen=True)
class ThermalState:
    """Thermal state at one instant. ``dtheta_h1`` and ``dtheta_h2`` are difference-equation memory."""

    top_oil_c: float  # degC
    hot_spot_c: float  # degC
    loss_of_life_h: float  # hours of equivalent 98 degC operation accumulated so far
    dtheta_h1: float  # K, hot-spot rise state, first difference-equation term
    dtheta_h2: float  # K, hot-spot rise state, second difference-equation term


def _check_kva(kva: float) -> None:
    if kva < 0:
        raise ValueError(f"kva must be non-negative, got {kva}")


def _substeps(dt_min: float, substep_min: float, params: ThermalParams) -> tuple[int, float]:
    """Return ``(n, dt)`` with ``n * dt == dt_min`` and ``dt`` at most half the smallest time constant."""
    if dt_min <= 0 or substep_min <= 0:
        raise ValueError(f"dt_min and substep_min must be positive, got {dt_min} and {substep_min}")
    limit = min(substep_min, 0.5 * params.min_time_constant_min())
    n = max(1, math.ceil(dt_min / limit - 1e-9))
    return n, dt_min / n


def steady_state(kva: float, ambient_c: float, params: ThermalParams) -> ThermalState:
    """Return the state in which every derivative is zero for constant ``kva`` and ``ambient_c``."""
    _check_kva(kva)
    k = kva / params.rated_kva
    top_oil_rise = params.delta_theta_or_k * (
        (1 + k * k * params.r_loss_ratio) / (1 + params.r_loss_ratio)
    ) ** (params.x_oil_exp)
    gradient = params.delta_theta_hr_k * k**params.y_winding_exp
    dtheta_h1 = params.k21 * gradient
    dtheta_h2 = (params.k21 - 1.0) * gradient
    top_oil_c = ambient_c + top_oil_rise
    return ThermalState(
        top_oil_c=top_oil_c,
        hot_spot_c=top_oil_c + dtheta_h1 - dtheta_h2,
        loss_of_life_h=0.0,
        dtheta_h1=dtheta_h1,
        dtheta_h2=dtheta_h2,
    )


def step(
    state: ThermalState,
    kva: float,
    ambient_c: float,
    dt_min: float,
    params: ThermalParams,
    substep_min: float = DEFAULT_SUBSTEP_MIN,
) -> ThermalState:
    """Advance the thermal state by ``dt_min`` minutes at constant ``kva`` and ``ambient_c``.

    The interval is split into equal explicit (forward Euler) sub-steps no longer than ``substep_min``
    and no longer than half the smallest time constant. Loss of life is integrated with the hot-spot
    temperature at the end of each sub-step (IEC 60076-7 eq. C.13), so a sub-step's ageing uses the
    temperature it reaches.
    """
    _check_kva(kva)
    n, dt = _substeps(dt_min, substep_min, params)
    k = kva / params.rated_kva
    top_oil_target_rise = params.delta_theta_or_k * (
        (1 + k * k * params.r_loss_ratio) / (1 + params.r_loss_ratio)
    ) ** (params.x_oil_exp)
    gradient = params.delta_theta_hr_k * k**params.y_winding_exp
    tau_o = params.tau_o_min
    tau_w = params.tau_w_min

    top_oil_c = state.top_oil_c
    dtheta_h1 = state.dtheta_h1
    dtheta_h2 = state.dtheta_h2
    loss_of_life_h = state.loss_of_life_h
    for _ in range(n):
        d_top_oil = dt / (params.k11 * tau_o) * (top_oil_target_rise - (top_oil_c - ambient_c))
        d_h1 = dt / (params.k22 * tau_w) * (params.k21 * gradient - dtheta_h1)
        d_h2 = dt / ((1.0 / params.k22) * tau_o) * ((params.k21 - 1.0) * gradient - dtheta_h2)
        top_oil_c += d_top_oil
        dtheta_h1 += d_h1
        dtheta_h2 += d_h2
        hot_spot_c = top_oil_c + dtheta_h1 - dtheta_h2
        loss_of_life_h += float(relative_ageing(hot_spot_c, params.paper)) * dt / 60.0

    return ThermalState(
        top_oil_c=top_oil_c,
        hot_spot_c=top_oil_c + dtheta_h1 - dtheta_h2,
        loss_of_life_h=loss_of_life_h,
        dtheta_h1=dtheta_h1,
        dtheta_h2=dtheta_h2,
    )


def relative_ageing(hot_spot_c: float | np.ndarray, paper: str = "non_upgraded") -> float | np.ndarray:
    """Relative ageing rate V at a hot-spot temperature (1.0 at the paper's reference temperature).

    Accepts a scalar or an array. Returns a ``float`` for a scalar input and an ndarray otherwise.
    Non-upgraded paper: V = 2 ** ((theta_h - 98) / 6).
    Thermally upgraded paper: V = exp(15000/383 - 15000/(theta_h + 273)).
    """
    theta = np.asarray(hot_spot_c, dtype=float)
    if paper == "non_upgraded":
        result = np.power(2.0, (theta - AGEING_REFERENCE_HOT_SPOT_C) / 6.0)
    elif paper == "upgraded":
        result = np.exp(15000.0 / (UPGRADED_PAPER_REFERENCE_C + 273.0) - 15000.0 / (theta + 273.0))
    else:
        raise ValueError(f"paper must be one of {PAPER_TYPES}, got {paper!r}")
    return float(result) if result.ndim == 0 else result


def simulate(
    kva: np.ndarray,
    ambient_c: np.ndarray,
    params: ThermalParams,
    init: ThermalState | None = None,
    dt_min: float = 15.0,
    substep_min: float = DEFAULT_SUBSTEP_MIN,
) -> pd.DataFrame:
    """Run :func:`step` over a load and ambient series, one row per ``dt_min`` step.

    Row ``i`` holds the state at the end of step ``i`` (after ``kva[i]`` and ``ambient_c[i]`` have
    been applied). ``init`` defaults to the steady state at the first sample. ``rel_ageing`` is V at
    the end-of-step hot spot; ``loss_of_life_h`` is the cumulative integral.
    """
    kva_arr = np.asarray(kva, dtype=float)
    ambient_arr = np.asarray(ambient_c, dtype=float)
    if kva_arr.ndim != 1 or ambient_arr.shape != kva_arr.shape:
        raise ValueError("kva and ambient_c must be 1-D arrays of the same length")
    if init is None:
        if kva_arr.size == 0:
            raise ValueError("need init when the series is empty")
        init = steady_state(float(kva_arr[0]), float(ambient_arr[0]), params)

    state = init
    rows = []
    for kva_i, ambient_i in zip(kva_arr, ambient_arr, strict=True):
        state = step(state, float(kva_i), float(ambient_i), dt_min, params, substep_min)
        rows.append(
            (
                state.top_oil_c,
                state.hot_spot_c,
                relative_ageing(state.hot_spot_c, params.paper),
                state.loss_of_life_h,
            )
        )
    return pd.DataFrame(rows, columns=["top_oil_c", "hot_spot_c", "rel_ageing", "loss_of_life_h"])


def __getattr__(name: str) -> Any:
    """Re-export ``headroom`` from :mod:`dtg.thermal.headroom` (#30).

    ``headroom.py`` imports this module, so the name is resolved lazily here. A plain import at the
    top or the bottom of this file would be circular and would fail depending on which module loads
    first.
    """
    if name == "headroom":
        from dtg.thermal.headroom import headroom

        return headroom
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
