"""Shared timeseries schema: the 15-minute grid, timezone, and the run-output CSV columns.

Defined in #11 and used by the scenario runner (#25) and every analysis script. Units follow
the convention in ``docs/architecture.md``: kW, kvar, kVA, degC, kWh, SoC 0-1, tz-aware
Asia/Kolkata, 15-minute steps. A run output is a DataFrame whose index is named ``timestamp``
(written as the first CSV column) plus the remaining columns in ``TIMESERIES_COLUMNS``.
"""

import pandas as pd

STEP = pd.Timedelta("15min")
STEPS_PER_DAY = 96
TZ = "Asia/Kolkata"

TIMESERIES_COLUMNS: dict[str, str] = {
    "timestamp": "tz-aware Asia/Kolkata (index)",
    "ambient_c": "°C",
    "ambient_fc_c": "°C",
    "pv_kw": "kW",
    "dt_p_kw": "kW",
    "dt_q_kvar": "kvar",
    "dt_kva": "kVA",
    "dt_kva_pu": "pu",
    "top_oil_c": "°C",
    "hot_spot_c": "°C",
    "rel_ageing": "pu (1.0 at 98 °C hot-spot)",
    "loss_of_life_h": "h",
    "headroom_kva": "kVA",
    "headroom_kva_applied": "kVA (effective headroom; equals headroom_kva except on heat-alert steps)",
    "fc_p10_kva": "kVA",
    "fc_p50_kva": "kVA",
    "fc_p90_kva": "kVA",
    "tod_price_inr_kwh": "INR/kWh",
    "supply_available": "bool",
    "heat_alert": "bool (manual heat-alert day, #97; False when no alert is configured)",
    "bess_soc": "0-1",
    "bess_p_kw": "kW (+ discharge)",
    "critical_served_kw": "kW",
    "critical_unserved_kw": "kW",
    "curtailed_kw": "kW",
    "shifted_kw": "kW",
    "v_min_pu": "pu",
    "v_max_pu": "pu",
    "losses_kw": "kW",
    # LV feeder proxy (#96, dtg.simulator.network). v_min_pu, v_max_pu, losses_kw stay NaN until #47.
    "v_proxy_max_pu": "pu (worst feeder voltage proxy; NaN in outage)",
    "v_proxy_min_pu": "pu (lowest feeder voltage proxy; NaN in outage)",
    "reverse_flow_kw": "kW (>= 0, magnitude of net export from the DT)",
    "binding_constraint": "thermal | ageing | reverse_flow | voltage_high | voltage_low | none",
}


def validate_timeseries(df: pd.DataFrame) -> None:
    """Raise ValueError unless ``df`` matches the run-output schema.

    Checks that the index is a tz-aware DatetimeIndex on a regular 15-minute grid, and that
    every column in ``TIMESERIES_COLUMNS`` except ``timestamp`` (which is the index) is present.
    """
    missing = [name for name in TIMESERIES_COLUMNS if name != "timestamp" and name not in df.columns]
    if missing:
        raise ValueError(f"missing timeseries columns: {missing}")
    index = df.index
    if not isinstance(index, pd.DatetimeIndex):
        raise ValueError("index must be a DatetimeIndex named 'timestamp'")
    if index.tz is None:
        raise ValueError(f"timestamps are naive; expected tz-aware {TZ}")
    if not ((index[1:] - index[:-1]) == STEP).all():
        raise ValueError(f"index is not a regular {STEP} grid (sorted, unique, no gaps)")
