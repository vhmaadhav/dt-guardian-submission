import numpy as np
import pandas as pd
import pytest

from dtg.schema import STEP, STEPS_PER_DAY, TIMESERIES_COLUMNS, TZ, validate_timeseries

EXPECTED_COLUMNS = [
    "timestamp",
    "ambient_c",
    "ambient_fc_c",
    "pv_kw",
    "dt_p_kw",
    "dt_q_kvar",
    "dt_kva",
    "dt_kva_pu",
    "top_oil_c",
    "hot_spot_c",
    "rel_ageing",
    "loss_of_life_h",
    "headroom_kva",
    "headroom_kva_applied",
    "fc_p10_kva",
    "fc_p50_kva",
    "fc_p90_kva",
    "tod_price_inr_kwh",
    "supply_available",
    "heat_alert",
    "bess_soc",
    "bess_p_kw",
    "critical_served_kw",
    "critical_unserved_kw",
    "curtailed_kw",
    "shifted_kw",
    "v_min_pu",
    "v_max_pu",
    "losses_kw",
    "v_proxy_max_pu",
    "v_proxy_min_pu",
    "reverse_flow_kw",
    "binding_constraint",
]


def _frame(periods: int = 8, freq=STEP, tz=TZ) -> pd.DataFrame:
    index = pd.date_range("2026-10-21 00:00", periods=periods, freq=freq, tz=tz, name="timestamp")
    data = {name: np.zeros(periods) for name in TIMESERIES_COLUMNS if name != "timestamp"}
    data["supply_available"] = np.ones(periods, dtype=bool)
    return pd.DataFrame(data, index=index)


def test_grid_constants():
    assert STEP == pd.Timedelta("15min")
    assert STEPS_PER_DAY * STEP == pd.Timedelta("1day")
    assert TZ == "Asia/Kolkata"


def test_columns_match_run_output_contract():
    assert list(TIMESERIES_COLUMNS) == EXPECTED_COLUMNS
    assert TIMESERIES_COLUMNS["supply_available"] == "bool"
    assert TIMESERIES_COLUMNS["dt_kva"] == "kVA"


def test_valid_frame_passes():
    validate_timeseries(_frame())


def test_missing_column_raises():
    df = _frame().drop(columns=["dt_kva"])
    with pytest.raises(ValueError, match="dt_kva"):
        validate_timeseries(df)


def test_naive_timestamps_raise():
    df = _frame(tz=None)
    with pytest.raises(ValueError, match="naive"):
        validate_timeseries(df)


def test_non_15_min_index_raises():
    df = _frame(freq="30min")
    with pytest.raises(ValueError, match="regular"):
        validate_timeseries(df)


def test_gap_in_index_raises():
    df = _frame()
    df = df.drop(df.index[3])
    with pytest.raises(ValueError, match="regular"):
        validate_timeseries(df)
