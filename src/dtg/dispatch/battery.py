"""Risk-dependent critical-bus reserve policy (#45)."""

import numpy as np

from dtg.config import value


def reserve_soc(bess, forecast, signals, cfg):
    if bess is None:
        return 0.0
    risk = float((~signals.supply_available[:24]).mean())
    width = float(np.mean(forecast.width()[:24]) / max(np.mean(forecast.p50[:24]), 1.0))
    reserve = (
        value(cfg, "dispatch.reserve_base")
        + value(cfg, "dispatch.reserve_risk_gain") * risk
        + value(cfg, "dispatch.reserve_width_gain") * width
    )
    return float(np.clip(reserve, bess.soc_min, bess.soc_max))


def heat_reserve_extra(cfg, signals) -> np.ndarray:
    """Per-step SoC reserve increment on heat-alert steps (#97).

    Returns an array of the same length as the horizon signals: ``heat_resilience.bess_reserve_extra``
    on alert steps and zero elsewhere. With no heat alert configured the array is all zeros, so the
    reserve constraint is exactly the one computed by :func:`reserve_soc`.
    """
    n = len(np.asarray(signals.supply_available))
    mask = signals.heat_alert_mask()
    if mask is None:
        return np.zeros(n)
    return np.where(mask, float(value(cfg, "heat_resilience.bess_reserve_extra")), 0.0)
