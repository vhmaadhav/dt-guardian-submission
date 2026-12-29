"""PV output, time-of-day tariff, renewable window and upstream supply signals (#23).

PV model (simple, documented): ``P = kWp * (G / 1000) * derate * (1 + temp_coeff * (T_cell - 25))``
with ``T_cell = T_amb + cell_temp_coeff * G``. The cell-temperature rise uses the NOCT
approximation ``(NOCT - 20) / 800`` with NOCT about 45 degC, which gives about 0.03 degC per W/m2.
Output is clipped to ``[0, kWp]`` to represent the inverter AC limit.

Tariff: two price signals, both from the UPERC FY2025-26 order unless marked press-reported
(``docs/research/primary-extracts.md``, section 3):

* ``category="grid"``: the grid time-of-day (ToD) proxy. The base is the LMV-1 urban top energy slab
  (``tariff.grid_base_inr_kwh``). The multiplier is the LMV-6 / HV-2 ToD of the order, which depends on the
  season (summer April to September, winter October to March). The grid ToD has no midday discount, so it
  is a proxy for the evening ramp, not for the renewable share (see ``docs/supply-gap.md``).
* ``category="ev"``: the public EV charging rate (LMV-11 LT, 7.70 INR/kWh), with no other time-of-day
  rate. Inside the solar window it is discounted by ``tariff.public_ev_discount_pct`` (press-reported,
  not in the order).

All timestamps are tz-aware and converted to ``Asia/Kolkata`` before window tests. A window start is
inclusive and its end is exclusive. A window whose end is earlier than its start wraps past midnight.
"""

from typing import Any

import numpy as np
import pandas as pd

from dtg.config import load_assumptions, value
from dtg.schema import TZ


def _cfg(cfg: dict[str, Any] | None) -> dict[str, Any]:
    return load_assumptions() if cfg is None else cfg


def _local(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    if not isinstance(index, pd.DatetimeIndex) or index.tz is None:
        raise ValueError(f"index must be a tz-aware DatetimeIndex; expected tz {TZ}")
    return index.tz_convert(TZ)


def _as_local_timestamp(moment: str | pd.Timestamp) -> pd.Timestamp:
    ts = pd.Timestamp(moment)
    return ts.tz_localize(TZ) if ts.tzinfo is None else ts.tz_convert(TZ)


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def _in_window(index: pd.DatetimeIndex, start: str, end: str) -> np.ndarray:
    """True where local time of day is in ``[start, end)``; an ``end`` before ``start`` wraps midnight."""
    local = _local(index)
    start_min, end_min = _minutes(start), _minutes(end)
    if end_min == start_min:
        raise ValueError(f"window {start}-{end} is empty or full-day; give distinct start and end")
    minute_of_day = local.hour * 60 + local.minute
    if end_min > start_min:
        return np.asarray((minute_of_day >= start_min) & (minute_of_day < end_min))
    return np.asarray((minute_of_day >= start_min) | (minute_of_day < end_min))


def pv_kw(
    radiation_wm2: pd.Series,
    kwp: float | None,
    ambient_c: pd.Series,
    derate: float | None = None,
    temp_coeff: float | None = None,
    cell_temp_coeff: float | None = None,
    cfg: dict[str, Any] | None = None,
) -> pd.Series:
    """Return aggregate PV output in kW on the radiation index.

    ``kwp=None`` reads ``pv.aggregate_kwp``. ``derate``, ``temp_coeff`` and ``cell_temp_coeff``
    default to ``pv.derate``, ``pv.temp_coeff_per_c`` and ``pv.cell_temp_coeff``. ``ambient_c``
    must share the index of ``radiation_wm2``.
    """
    c = _cfg(cfg)
    kwp = float(value(c, "pv.aggregate_kwp")) if kwp is None else float(kwp)
    derate = float(value(c, "pv.derate")) if derate is None else derate
    temp_coeff = float(value(c, "pv.temp_coeff_per_c")) if temp_coeff is None else temp_coeff
    cell_temp_coeff = float(value(c, "pv.cell_temp_coeff")) if cell_temp_coeff is None else cell_temp_coeff
    if not ambient_c.index.equals(radiation_wm2.index):
        raise ValueError("ambient_c and radiation_wm2 must share an index")
    if ambient_c.isna().any() or radiation_wm2.isna().any():
        raise ValueError("PV inputs contain NaN")

    irradiance = radiation_wm2.clip(lower=0.0).astype(float)
    cell_temp = ambient_c.astype(float) + cell_temp_coeff * irradiance
    output = kwp * (irradiance / 1000.0) * derate * (1.0 + temp_coeff * (cell_temp - 25.0))
    return output.clip(lower=0.0, upper=kwp).rename("pv_kw")


def renewable_window(index: pd.DatetimeIndex, cfg: dict[str, Any] | None = None) -> pd.Series:
    """True inside the solar window (``tariff.solar_window_start`` to ``solar_window_end``, 09:00-16:00)."""
    c = _cfg(cfg)
    mask = _in_window(index, value(c, "tariff.solar_window_start"), value(c, "tariff.solar_window_end"))
    return pd.Series(mask, index=index, name="renewable_window")


def _grid_multiplier(index: pd.DatetimeIndex, cfg: dict[str, Any]) -> np.ndarray:
    """Multiplier on the grid base price: the LMV-6 / HV-2 ToD bands for the season of each timestamp."""
    local = _local(index)
    summer = np.isin(local.month, np.asarray(value(cfg, "tariff.grid_tod_summer_months"), dtype=int))
    multiplier = np.ones(len(index), dtype=float)
    for bands, season in (
        (value(cfg, "tariff.grid_tod_summer_bands"), summer),
        (value(cfg, "tariff.grid_tod_winter_bands"), ~summer),
    ):
        for start, end, pct in bands:
            multiplier[_in_window(index, start, end) & season] = 1.0 + float(pct) / 100.0
    return multiplier


def tod_price(
    index: pd.DatetimeIndex, cfg: dict[str, Any] | None = None, category: str = "grid"
) -> pd.Series:
    """Return the price in INR/kWh on ``index`` for ``category``.

    ``"grid"``: ``tariff.grid_base_inr_kwh`` (6.50, LMV-1 urban top slab) times the LMV-6 / HV-2 ToD
    multiplier for the season (summer April to September: 05:00-10:00 at -15 %, 19:00-03:00 at +15 %;
    winter October to March: 17:00-23:00 at +15 %, 23:00-05:00 at -15 %).

    ``"ev"``: ``tariff.lmv11_ev_public_lt_inr_kwh`` (7.70), reduced by ``tariff.public_ev_discount_pct``
    inside the solar window (09:00-16:00). No other time-of-day rate applies to EV charging.
    """
    c = _cfg(cfg)
    if category == "grid":
        base = float(value(c, "tariff.grid_base_inr_kwh"))
        return pd.Series(base * _grid_multiplier(index, c), index=index, name="tod_price_inr_kwh")
    if category == "ev":
        base = float(value(c, "tariff.lmv11_ev_public_lt_inr_kwh"))
        discount = float(value(c, "tariff.public_ev_discount_pct")) / 100.0
        solar = _in_window(index, value(c, "tariff.solar_window_start"), value(c, "tariff.solar_window_end"))
        price = np.full(len(index), base, dtype=float)
        price[solar] = base * (1.0 - discount)
        return pd.Series(price, index=index, name="tod_price_inr_kwh")
    raise ValueError(f"category must be 'grid' or 'ev', got {category!r}")


def supply_available(index: pd.DatetimeIndex, outages: list[tuple[Any, Any]]) -> pd.Series:
    """True where upstream supply is available. ``outages`` is a list of ``(start, end)`` pairs.

    Each interval is half-open: ``start <= t < end`` is an outage. Naive timestamps are read as
    ``Asia/Kolkata``. An empty list means supply is available throughout. The outage list comes
    from the outage generator (#24).
    """
    local = _local(index)
    available = np.ones(len(index), dtype=bool)
    for start, end in outages:
        start_ts = _as_local_timestamp(start)
        end_ts = _as_local_timestamp(end)
        if end_ts <= start_ts:
            raise ValueError(f"outage end must be after start: {start} to {end}")
        available &= ~np.asarray((local >= start_ts) & (local < end_ts))
    return pd.Series(available, index=index, name="supply_available")
