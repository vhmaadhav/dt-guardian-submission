"""Dynamic thermal headroom for a distribution transformer (#30).

Headroom answers one question for each future 15-minute step: what is the largest constant load the
transformer can carry for the next ``hold_steps`` steps without breaking the operating criterion?
The method is described in ``docs/thermal-method.md`` (section "Headroom"). In short:

* ``headroom(...)[k]`` is the largest constant load ``L`` in ``[0, current_max_pu * rated]`` (kVA) such
  that holding ``L`` for ``hold_steps`` steps, starting at step ``k``, keeps the hot spot at or below
  ``hot_spot_max_c`` and the top oil at or below ``top_oil_max_c`` at every step end. The search is a
  bisection to within ``tol_kva``. If even ``L = 0`` breaks a limit, the headroom is 0.
* The thermal state at the start of step ``k`` is predicted by simulating the expected load
  ``base_kva[:k]`` from the current state, with the forecast ambient ``ambient_fc_c[:k]``. ``base_kva``
  is required. It is the load the caller expects, for example the forecast quantile chosen by the risk
  policy.
* The ageing budget is not part of the per-step headroom. It is a 24 h mean, so :func:`check_profile`
  enforces it on a whole planned profile in the dispatcher's verify-and-tighten loop (#41).
* Hot spot and top oil are checked at 15-minute step ends only. Excursions inside a step are not checked.
* Every calculation here uses the same explicit sub-step, ``SUBSTEP_MIN`` (3 min). It must be at most
  half the smallest thermal time constant (4 min at the default parameters), and :func:`headroom`
  raises if it is not. Because all functions share the sub-step, a headroom value and a
  :func:`check_profile` result on the same state agree exactly.
* Higher load or higher ambient gives higher temperatures at every step (the discrete update has
  non-negative coefficients). The feasible loads therefore form an interval that starts at 0, and the
  bisection is exact to ``tol_kva``.

:func:`time_to_limit` reports the first sub-step (3 min resolution) at which a limit is exceeded.
:func:`readout` gathers the values the UI needs.

This module imports :mod:`dtg.thermal.model`. ``model`` re-exports :func:`headroom` lazily, so there is
no circular import whichever module is loaded first.
"""

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from dtg.thermal.model import ThermalCriterion, ThermalParams, ThermalState, _substeps, simulate, step

SUBSTEP_MIN = 3.0  # explicit sub-step (min) shared by every function in this module
DT_MIN = 15.0  # dispatch step (min)
DEFAULT_HOLD_STEPS = 4  # steps a candidate load is held in the headroom search
DEFAULT_TOL_KVA = 0.5  # bisection tolerance (kVA)
AGEING_WINDOW_MIN = 24.0 * 60.0  # rolling ageing window (min)
VIOLATION_CODES = ("HOT_SPOT", "TOP_OIL", "CURRENT", "AGEING_BUDGET")
_AGEING_TOL = 1e-9  # guards the budget comparison against float rounding


@dataclass(frozen=True)
class ProfileCheck:
    """Result of checking a planned kVA profile against a criterion.

    ``first_violation_step`` is the first step index at which a hot-spot, top-oil or current limit is
    exceeded (step ends only). ``mean_ageing`` is the mean relative ageing V over the profile. It is
    computed as the change in loss of life divided by the profile duration. ``window_mean_ageing`` is
    the 24 h mean that the ageing budget is compared with. It combines the profile with
    ``past_mean_ageing`` when that is given. ``trajectory`` has one row per step, as returned by
    :func:`dtg.thermal.model.simulate`.
    """

    ok: bool
    first_violation_step: int | None
    violations: list[str]
    max_hot_spot_c: float
    max_top_oil_c: float
    max_current_pu: float
    mean_ageing: float
    window_mean_ageing: float
    trajectory: pd.DataFrame


def _as_1d(values: Any, name: str) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    if arr.ndim != 1:
        raise ValueError(f"{name} must be a 1-D array, got shape {arr.shape}")
    return arr


def _require_substep(params: ThermalParams) -> None:
    limit = 0.5 * params.min_time_constant_min()
    if SUBSTEP_MIN > limit:
        raise ValueError(
            f"headroom sub-step {SUBSTEP_MIN} min exceeds half the smallest time constant ({limit} min)"
        )


def _over_limit(state: ThermalState, criterion: ThermalCriterion) -> bool:
    return state.hot_spot_c > criterion.hot_spot_max_c or state.top_oil_c > criterion.top_oil_max_c


def _hold_is_safe(
    state: ThermalState,
    kva: float,
    ambient: np.ndarray,
    k: int,
    hold_steps: int,
    dt_min: float,
    params: ThermalParams,
    criterion: ThermalCriterion,
) -> bool:
    """True if holding ``kva`` for ``hold_steps`` from ``state`` breaks no limit at any step end."""
    last = ambient.size - 1
    current = state
    for j in range(hold_steps):
        current = step(current, kva, float(ambient[min(k + j, last)]), dt_min, params, SUBSTEP_MIN)
        if _over_limit(current, criterion):
            return False
    return True


def _largest_hold(
    state: ThermalState,
    ambient: np.ndarray,
    k: int,
    params: ThermalParams,
    criterion: ThermalCriterion,
    hold_steps: int,
    dt_min: float,
    tol_kva: float,
) -> float:
    """Largest constant load (kVA, within ``tol_kva``) that can be held from ``state`` at step ``k``."""
    cap = criterion.current_max_pu * params.rated_kva
    if _hold_is_safe(state, cap, ambient, k, hold_steps, dt_min, params, criterion):
        return cap
    if not _hold_is_safe(state, 0.0, ambient, k, hold_steps, dt_min, params, criterion):
        return 0.0
    lo, hi = 0.0, cap
    while hi - lo > tol_kva:
        mid = 0.5 * (lo + hi)
        if _hold_is_safe(state, mid, ambient, k, hold_steps, dt_min, params, criterion):
            lo = mid
        else:
            hi = mid
    return lo


def headroom(
    state: ThermalState,
    ambient_fc_c: np.ndarray,
    params: ThermalParams,
    criterion: ThermalCriterion,
    horizon_steps: int,
    base_kva: np.ndarray | None = None,
    hold_steps: int = DEFAULT_HOLD_STEPS,
    dt_min: float = DT_MIN,
    tol_kva: float = DEFAULT_TOL_KVA,
) -> np.ndarray:
    """Maximum kVA for each of the next ``horizon_steps`` 15-minute steps (see the module docstring).

    ``base_kva`` is the expected load per step. Only its first ``horizon_steps - 1`` values affect the
    result, and it must have at least ``horizon_steps`` entries. ``ambient_fc_c`` must have at least
    ``horizon_steps`` entries. The hold window that runs past the end of the forecast repeats the last
    ambient value.
    """
    if base_kva is None:
        raise ValueError("headroom needs base_kva, the expected load per step (e.g. the chosen quantile)")
    ambient = _as_1d(ambient_fc_c, "ambient_fc_c")
    base = _as_1d(base_kva, "base_kva")
    if horizon_steps < 1:
        raise ValueError(f"horizon_steps must be at least 1, got {horizon_steps}")
    if ambient.size < horizon_steps or base.size < horizon_steps:
        raise ValueError(
            f"ambient_fc_c ({ambient.size}) and base_kva ({base.size}) "
            f"must cover horizon_steps={horizon_steps}"
        )
    if hold_steps < 1:
        raise ValueError(f"hold_steps must be at least 1, got {hold_steps}")
    if tol_kva <= 0:
        raise ValueError(f"tol_kva must be positive, got {tol_kva}")
    _require_substep(params)

    result = np.empty(horizon_steps)
    current = state
    for k in range(horizon_steps):
        result[k] = _largest_hold(current, ambient, k, params, criterion, hold_steps, dt_min, tol_kva)
        if k + 1 < horizon_steps:
            current = step(current, float(base[k]), float(ambient[k]), dt_min, params, SUBSTEP_MIN)
    return result


def _substep_step_maxima(
    state: ThermalState,
    kva_arr: np.ndarray,
    ambient_arr: np.ndarray,
    params: ThermalParams,
    dt_min: float,
    substep_min: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(sub_hot_max, sub_top_max, end_hot, end_top)`` per step across all sub-steps."""
    n_sub, dt_sub = _substeps(dt_min, substep_min, params)
    n_steps = kva_arr.size
    sub_hot_max = np.empty(n_steps, dtype=float)
    sub_top_max = np.empty(n_steps, dtype=float)
    end_hot = np.empty(n_steps, dtype=float)
    end_top = np.empty(n_steps, dtype=float)
    current = state
    for idx in range(n_steps):
        kva_i = float(kva_arr[idx])
        amb_i = float(ambient_arr[idx])
        peak_hot = -np.inf
        peak_top = -np.inf
        for _ in range(n_sub):
            current = step(current, kva_i, amb_i, dt_sub, params, dt_sub)
            if current.hot_spot_c > peak_hot:
                peak_hot = current.hot_spot_c
            if current.top_oil_c > peak_top:
                peak_top = current.top_oil_c
        sub_hot_max[idx] = peak_hot
        sub_top_max[idx] = peak_top
        end_hot[idx] = current.hot_spot_c
        end_top[idx] = current.top_oil_c
    return sub_hot_max, sub_top_max, end_hot, end_top


def substep_peaks(
    state: ThermalState,
    kva: np.ndarray,
    ambient_c: np.ndarray,
    params: ThermalParams,
    dt_min: float = DT_MIN,
    substep_min: float = SUBSTEP_MIN,
) -> dict[str, float]:
    """Report step-end and intra-step sub-step peak temperatures for ``kva`` and ``ambient_c``."""
    kva_arr = _as_1d(kva, "kva")
    ambient_arr = _as_1d(ambient_c, "ambient_c")
    if kva_arr.size == 0:
        raise ValueError("kva profile is empty")
    if ambient_arr.shape != kva_arr.shape:
        raise ValueError("kva and ambient_c must have the same length")
    _require_substep(params)
    sub_hot_max, sub_top_max, end_hot, end_top = _substep_step_maxima(
        state, kva_arr, ambient_arr, params, dt_min, substep_min
    )
    peak_hot = float(sub_hot_max.max())
    peak_top = float(sub_top_max.max())
    end_peak_hot = float(end_hot.max())
    end_peak_top = float(end_top.max())
    return {
        "max_hot_spot_c": peak_hot,
        "max_top_oil_c": peak_top,
        "step_end_max_hot_spot_c": end_peak_hot,
        "step_end_max_top_oil_c": end_peak_top,
        "intra_step_hot_spot_overshoot_c": max(0.0, peak_hot - end_peak_hot),
        "intra_step_top_oil_overshoot_c": max(0.0, peak_top - end_peak_top),
    }


def check_profile(
    state: ThermalState,
    kva: np.ndarray,
    ambient_c: np.ndarray,
    params: ThermalParams,
    criterion: ThermalCriterion,
    dt_min: float = DT_MIN,
    past_mean_ageing: float | None = None,
    check_substeps: bool = False,
) -> ProfileCheck:
    """Simulate a planned kVA profile from ``state`` and check it against ``criterion``.

    Hot spot, top oil and current are checked at step ends by default (``check_substeps=False``); pass
    ``check_substeps=True`` to also flag intra-step excursions across ``SUBSTEP_MIN`` sub-steps. The
    ageing budget is checked on the 24 h window: the profile (``len(kva) * dt_min`` minutes) plus the
    remaining window, which is ``past_mean_ageing`` for the time before the profile. If
    ``past_mean_ageing`` is None, the window mean is the profile mean alone. The caller should pass the
    past mean whenever it knows it.
    """
    kva_arr = _as_1d(kva, "kva")
    ambient_arr = _as_1d(ambient_c, "ambient_c")
    if kva_arr.size == 0:
        raise ValueError("kva profile is empty")
    if ambient_arr.shape != kva_arr.shape:
        raise ValueError("kva and ambient_c must have the same length")
    _require_substep(params)

    trajectory = simulate(kva_arr, ambient_arr, params, init=state, dt_min=dt_min, substep_min=SUBSTEP_MIN)
    duration_min = kva_arr.size * dt_min
    mean_ageing = float(trajectory["loss_of_life_h"].iloc[-1] - state.loss_of_life_h) / (duration_min / 60.0)
    past_min = max(0.0, AGEING_WINDOW_MIN - duration_min)
    if past_mean_ageing is None or past_min == 0.0:
        window_mean = mean_ageing
    else:
        window_mean = (past_mean_ageing * past_min + mean_ageing * duration_min) / (past_min + duration_min)

    hot = trajectory["hot_spot_c"].to_numpy()
    top = trajectory["top_oil_c"].to_numpy()
    if check_substeps:
        sub_hot_max, sub_top_max, _, _ = _substep_step_maxima(
            state, kva_arr, ambient_arr, params, dt_min, SUBSTEP_MIN
        )
        hot_checked = np.maximum(hot, sub_hot_max)
        top_checked = np.maximum(top, sub_top_max)
    else:
        hot_checked = hot
        top_checked = top
    current_pu = kva_arr / params.rated_kva
    max_current_pu = float(current_pu.max())
    current_cap = criterion.current_max_pu

    bad_hot = hot_checked > criterion.hot_spot_max_c
    bad_top = top_checked > criterion.top_oil_max_c
    bad_current = current_pu > current_cap
    first = np.flatnonzero(bad_hot | bad_top | bad_current)
    violations = []
    if bad_hot.any():
        violations.append("HOT_SPOT")
    if bad_top.any():
        violations.append("TOP_OIL")
    if max_current_pu > current_cap:
        violations.append("CURRENT")
    if window_mean > criterion.ageing_budget + _AGEING_TOL:
        violations.append("AGEING_BUDGET")

    return ProfileCheck(
        ok=not violations,
        first_violation_step=int(first[0]) if first.size else None,
        violations=violations,
        max_hot_spot_c=float(hot_checked.max()),
        max_top_oil_c=float(top_checked.max()),
        max_current_pu=max_current_pu,
        mean_ageing=mean_ageing,
        window_mean_ageing=float(window_mean),
        trajectory=trajectory,
    )


def time_to_limit(
    state: ThermalState,
    kva: float,
    ambient_fc_c: np.ndarray,
    params: ThermalParams,
    criterion: ThermalCriterion,
    dt_min: float = DT_MIN,
) -> float | None:
    """Minutes until the hot-spot or top-oil limit is exceeded if ``kva`` is held over the forecast.

    The answer is the end of the first 3-min sub-step that exceeds a limit. It is 0.0 if ``state``
    already exceeds one. It is None if no limit is exceeded within the forecast horizon.
    """
    ambient = _as_1d(ambient_fc_c, "ambient_fc_c")
    _require_substep(params)
    if _over_limit(state, criterion):
        return 0.0
    n_sub = max(1, int(np.ceil(dt_min / SUBSTEP_MIN - 1e-9)))
    dt_sub = dt_min / n_sub
    current = state
    elapsed = 0.0
    for ambient_i in ambient:
        for _ in range(n_sub):
            current = step(current, kva, float(ambient_i), dt_sub, params, dt_sub)
            elapsed += dt_sub
            if _over_limit(current, criterion):
                return elapsed
    return None


def readout(
    state: ThermalState,
    kva_now: float,
    ambient_fc_c: np.ndarray,
    base_kva: np.ndarray,
    params: ThermalParams,
    criterion: ThermalCriterion,
    dt_min: float = DT_MIN,
) -> dict[str, Any]:
    """Values for the UI at the current step.

    ``headroom_now_kva`` is ``headroom[0] - kva_now`` and can be negative when the load is above the
    headroom. ``sustainable_min`` is :func:`time_to_limit` at the current load. ``predicted_max_hot_spot_c``
    is the largest hot spot when ``base_kva`` is simulated from the current state. ``base_kva`` and
    ``ambient_fc_c`` must have the same length. ``dt_min`` is the step of ``base_kva``
    and ``ambient_fc_c`` (default :data:`DT_MIN`).
    """
    ambient = _as_1d(ambient_fc_c, "ambient_fc_c")
    base = _as_1d(base_kva, "base_kva")
    if ambient.shape != base.shape:
        raise ValueError("ambient_fc_c and base_kva must have the same length")
    now_headroom = float(headroom(state, ambient, params, criterion, 1, base_kva=base, dt_min=dt_min)[0])
    predicted = simulate(base, ambient, params, init=state, dt_min=dt_min, substep_min=SUBSTEP_MIN)
    return {
        "current_kva": float(kva_now),
        "current_pu": float(kva_now) / params.rated_kva,
        "hot_spot_c": state.hot_spot_c,
        "top_oil_c": state.top_oil_c,
        "headroom_now_kva": now_headroom - float(kva_now),
        "sustainable_min": time_to_limit(state, kva_now, ambient, params, criterion, dt_min=dt_min),
        "predicted_max_hot_spot_c": float(predicted["hot_spot_c"].max()),
        "mode": criterion.mode,
    }
