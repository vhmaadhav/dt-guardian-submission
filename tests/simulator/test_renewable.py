import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions, value
from dtg.schema import TZ
from dtg.simulator.renewable import pv_kw, renewable_window, supply_available, tod_price
from dtg.simulator.weather import load_weather, to_15min


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions()


@pytest.fixture(scope="module")
def fifteen():
    return to_15min(load_weather())


@pytest.fixture(scope="module")
def day(fifteen):
    return fifteen.loc["2024-05-31"]


def _single(index, values):
    return pd.Series(values, index=index)


def test_pv_is_zero_when_there_is_no_irradiance(day, cfg):
    p = pv_kw(day["shortwave_wm2"], None, day["temperature_c"], cfg=cfg)
    dark = day["shortwave_wm2"] == 0
    assert dark.any()
    assert (p[dark] == 0).all()
    night = p.index.hour.isin([22, 23, 0, 1, 2, 3])
    assert (p[night] == 0).all()


def test_pv_peaks_around_midday(day, cfg):
    p = pv_kw(day["shortwave_wm2"], None, day["temperature_c"], cfg=cfg)
    assert p.max() > 0
    peak_hour = p.idxmax().hour
    assert 11 <= peak_hour <= 14


def test_pv_never_exceeds_kwp(fifteen, cfg):
    kwp = value(cfg, "pv.aggregate_kwp")
    p = pv_kw(fifteen["shortwave_wm2"], None, fifteen["temperature_c"], cfg=cfg)
    assert (p >= 0).all()
    assert (p <= kwp + 1e-9).all()


def test_pv_matches_formula_at_standard_conditions():
    index = pd.date_range("2025-05-15 12:00", periods=1, freq="15min", tz=TZ)
    p = pv_kw(
        _single(index, [1000.0]),
        40.0,
        _single(index, [25.0]),
        derate=0.8,
        temp_coeff=-0.004,
        cell_temp_coeff=0.03,
    )
    # T_cell = 25 + 0.03 * 1000 = 55 degC, so the temperature factor is 1 - 0.004 * 30 = 0.88
    assert p.iloc[0] == pytest.approx(40.0 * 1.0 * 0.8 * 0.88)


def test_pv_reads_kwp_and_derate_from_config_by_default(cfg):
    index = pd.date_range("2025-05-15 12:00", periods=1, freq="15min", tz=TZ)
    p = pv_kw(_single(index, [800.0]), None, _single(index, [30.0]), cfg=cfg)
    kwp = value(cfg, "pv.aggregate_kwp")
    derate = value(cfg, "pv.derate")
    cell = 30.0 + value(cfg, "pv.cell_temp_coeff") * 800.0
    expected = kwp * 0.8 * derate * (1 + value(cfg, "pv.temp_coeff_per_c") * (cell - 25.0))
    assert p.iloc[0] == pytest.approx(expected)


GRID_BASE = 6.50  # LMV-1 urban top slab, UPERC FY2025-26 p.501
EV_BASE = 7.70  # LMV-11 public EV LT, UPERC FY2025-26 p.520


def test_grid_tod_summer_bands_follow_the_order(cfg):
    # LMV-6 summer (Apr-Sep), UPERC FY2025-26 p.513: 05-10 h -15 %, 19-03 h +15 %, otherwise 0 %
    times = pd.DatetimeIndex(
        [
            "2024-05-31 04:45",  # 03-05 h: 0 %
            "2024-05-31 05:00",  # 05-10 h: -15 %
            "2024-05-31 09:45",
            "2024-05-31 10:00",  # 10-19 h: 0 %
            "2024-05-31 18:45",
            "2024-05-31 19:00",  # 19-03 h: +15 %
            "2024-05-31 23:30",
            "2024-06-01 02:45",  # wraps past midnight: still +15 %
            "2024-06-01 03:00",  # 03-05 h: 0 %
        ]
    ).tz_localize(TZ)
    expected = GRID_BASE * np.array([1.0, 0.85, 0.85, 1.0, 1.0, 1.15, 1.15, 1.15, 1.0])
    assert np.allclose(tod_price(times, cfg).to_numpy(), expected)


def test_grid_tod_winter_bands_follow_the_order(cfg):
    # LMV-6 winter (Oct-Mar): 17-23 h +15 %, 23-05 h -15 %, otherwise 0 %
    times = pd.DatetimeIndex(
        [
            "2024-01-15 11:00",  # 11-17 h: 0 %
            "2024-01-15 17:00",  # 17-23 h: +15 %
            "2024-01-15 22:45",
            "2024-01-15 23:00",  # 23-05 h: -15 %
            "2024-01-16 02:00",  # wraps past midnight: -15 %
            "2024-01-16 05:00",  # 05-11 h: 0 %
        ]
    ).tz_localize(TZ)
    expected = GRID_BASE * np.array([1.0, 1.15, 1.15, 0.85, 0.85, 1.0])
    assert np.allclose(tod_price(times, cfg).to_numpy(), expected)


def test_grid_tod_season_switches_on_april_first_and_october_first(cfg):
    # 02:00 is in the summer evening band (+15 %) in April and in the winter night band (-15 %) in March
    times = pd.DatetimeIndex(
        ["2024-03-31 02:00", "2024-04-01 02:00", "2024-09-30 02:00", "2024-10-01 02:00"]
    ).tz_localize(TZ)
    expected = GRID_BASE * np.array([0.85, 1.15, 1.15, 0.85])
    assert np.allclose(tod_price(times, cfg).to_numpy(), expected)
    # 06:00 is a summer discount hour (05-10 h) in April but a no-change hour (05-11 h) in March
    assert tod_price(pd.DatetimeIndex(["2024-03-31 06:00"]).tz_localize(TZ), cfg).iloc[0] == pytest.approx(
        GRID_BASE
    )
    assert tod_price(pd.DatetimeIndex(["2024-04-01 06:00"]).tz_localize(TZ), cfg).iloc[0] == pytest.approx(
        GRID_BASE * 0.85
    )


def test_grid_tod_has_no_midday_discount(day, cfg):
    # The UPERC ToD gives no reduction in 10-19 h in summer, so the grid signal does not mark the solar window
    price = tod_price(day.index, cfg)
    midday = (price.index.hour >= 10) & (price.index.hour < 19)
    assert np.allclose(price[midday], GRID_BASE)


def test_ev_price_is_discounted_only_inside_solar_window(day, cfg):
    discount = value(cfg, "tariff.public_ev_discount_pct") / 100.0
    price = tod_price(day.index, cfg, category="ev")
    inside = (price.index.hour >= 9) & (price.index.hour < 16)
    assert np.allclose(price[inside], EV_BASE * (1 - discount))
    assert price.index[inside].min().hour == 9 and price.index[inside].max().hour == 15
    assert np.allclose(price[~inside], EV_BASE)


def test_ev_price_has_no_evening_or_seasonal_rate(cfg):
    times = pd.DatetimeIndex(
        ["2024-01-15 20:00", "2024-05-31 20:00", "2024-05-31 02:00", "2024-01-15 02:00"]
    ).tz_localize(TZ)
    assert np.allclose(tod_price(times, cfg, category="ev").to_numpy(), EV_BASE)


def test_tod_price_rejects_unknown_category(day, cfg):
    with pytest.raises(ValueError, match="category"):
        tod_price(day.index, cfg, category="diesel")


def test_tod_price_names_the_series(day, cfg):
    assert tod_price(day.index, cfg).name == "tod_price_inr_kwh"
    assert tod_price(day.index, cfg, category="ev").name == "tod_price_inr_kwh"


def test_renewable_window_is_nine_to_four(day):
    window = renewable_window(day.index)
    assert window.loc["2024-05-31 09:00"] and window.loc["2024-05-31 15:45"]
    assert not window.loc["2024-05-31 08:45"] and not window.loc["2024-05-31 16:00"]
    assert window.sum() == 28


def test_supply_available_with_no_outages_is_always_true(day):
    assert supply_available(day.index, []).all()


def test_outage_interval_is_half_open_and_accepts_naive_timestamps(day):
    outages = [("2024-05-31 12:00", "2024-05-31 13:00")]
    available = supply_available(day.index, outages)
    assert available.loc["2024-05-31 11:45"] and available.loc["2024-05-31 13:00"]
    assert not available.loc["2024-05-31 12:00"] and not available.loc["2024-05-31 12:45"]
    assert (~available).sum() == 4


def test_outage_end_must_follow_start(day):
    with pytest.raises(ValueError):
        supply_available(day.index, [("2024-05-31 13:00", "2024-05-31 12:00")])


def test_signals_reject_naive_index():
    naive = pd.date_range("2024-05-31", periods=4, freq="15min")
    with pytest.raises(ValueError):
        tod_price(naive)
