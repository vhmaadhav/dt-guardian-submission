"""Heat-alert input adapter and load-model flags (#97): manual/file dates, validation, cooling centre."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions, value
from dtg.dispatch.types import Signals
from dtg.schema import STEP, TZ
from dtg.simulator.heat_alert import LEVELS, HeatAlert, parse_heat_alert
from dtg.simulator.loads import generate_loads


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions()


def _index(days: int = 2, start: str = "2024-05-28") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=days * 96, freq=STEP, tz=TZ)


def _ambient(index: pd.DatetimeIndex) -> pd.Series:
    return pd.Series(np.full(len(index), 40.0), index=index)


def test_inline_dates_are_validated_deduped_and_sorted():
    spec = {
        "heat_alert": {
            "dates": ["2024-05-30", "2024-05-28", "2024-05-30"],
            "level": "red",
            "source": "manual — IMD red alert",
        }
    }
    alert = parse_heat_alert(spec)
    assert alert is not None
    assert alert.dates == (date(2024, 5, 28), date(2024, 5, 30))
    assert alert.levels == {date(2024, 5, 28): "red", date(2024, 5, 30): "red"}
    assert alert.source == "manual — IMD red alert"
    assert alert.file is None
    index = _index()
    mask = alert.mask(index)
    assert mask.dtype == bool
    assert mask[: 96 * 1].all()  # 28 May is an alert day
    assert not mask[96 * 1 :].any()  # 29 May is not
    assert alert.level_for(date(2024, 5, 29)) is None
    assert alert.dates_outside(index) == ["2024-05-30"]
    assert alert.manifest()["dates"] == ["2024-05-28", "2024-05-30"]


def test_file_adapter_merges_and_keeps_the_more_severe_level(tmp_path):
    path = tmp_path / "alerts.csv"
    path.write_text(
        "date,level\n2024-05-28,yellow\n2024-05-29,red\n2024-05-29,orange\n\n",
        encoding="utf-8",
    )
    spec = {
        "heat_alert": {"dates": ["2024-05-28"], "level": "orange", "source": "file adapter test"},
        "heat_alert_file": "alerts.csv",
    }
    alert = parse_heat_alert(spec, root=tmp_path)
    assert alert is not None
    assert alert.dates == (date(2024, 5, 28), date(2024, 5, 29))
    assert alert.levels[date(2024, 5, 28)] == "orange"  # inline orange beats file yellow
    assert alert.levels[date(2024, 5, 29)] == "red"  # duplicate row keeps the more severe level
    assert alert.file == "alerts.csv"


def test_file_only_input_needs_no_inline_level(tmp_path):
    path = tmp_path / "alerts.csv"
    path.write_text("date,level\n2024-05-30,red\n", encoding="utf-8")
    alert = parse_heat_alert(
        {"heat_alert": {"source": "file only"}, "heat_alert_file": str(path)},
    )
    assert alert is not None
    assert alert.dates == (date(2024, 5, 30),)


def test_absent_input_is_the_default_off_path():
    assert parse_heat_alert({}) is None
    assert parse_heat_alert({"name": "no alert here"}) is None


@pytest.mark.parametrize(
    ("spec", "match"),
    [
        ({"heat_alert": {"dates": ["2024-05-28"], "source": "x"}}, "require an explicit level"),
        ({"heat_alert": {"dates": [], "level": "red", "source": "x"}}, "at least one alert date"),
        ({"heat_alert": {"dates": ["28-05-2024"], "level": "red", "source": "x"}}, "invalid date"),
        ({"heat_alert": {"dates": ["2024-05-28"], "level": "purple", "source": "x"}}, "unknown heat-alert"),
        ({"heat_alert": {"dates": ["2024-05-28"], "level": "red"}}, "source must be explicit"),
        (
            {"heat_alert": {"dates": ["2024-05-28"], "level": "red", "source": "  "}},
            "source must be explicit",
        ),
        (
            {"heat_alert": {"dates": ["2024-05-28"], "level": "red", "source": "x", "extra": 1}},
            "unknown keys",
        ),
        ({"heat_alert": "2024-05-28"}, "expected a mapping"),
        ({"heat_alert": {"dates": "2024-05-28", "level": "red", "source": "x"}}, "dates must be a list"),
    ],
)
def test_malformed_scenario_input_is_rejected(spec, match):
    with pytest.raises(ValueError, match=match):
        parse_heat_alert(spec)


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("date,level\n", "no alert rows"),
        ("", "is empty"),
        ("date,level,extra\n2024-05-28,red,1\n", "header must be"),
        ("date,level\n2024-05-28\n", "expected 2 columns"),
        ("date,level\n2024-05-28,purple\n", "unknown heat-alert"),
        ("date,level\n28-05-2024,red\n", "invalid date"),
    ],
)
def test_malformed_file_is_rejected(tmp_path, text, match):
    path = tmp_path / "bad.csv"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        parse_heat_alert({"heat_alert": {"source": "bad file"}, "heat_alert_file": str(path)})


def test_missing_file_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="not found"):
        parse_heat_alert({"heat_alert": {"source": "missing"}, "heat_alert_file": str(tmp_path / "nope.csv")})


def test_levels_are_the_three_colour_codes():
    assert LEVELS == ("yellow", "orange", "red")
    with pytest.raises(ValueError, match="unknown level"):
        HeatAlert(dates=(date(2024, 5, 28),), levels={date(2024, 5, 28): "purple"}, source="x")


def test_signals_default_is_no_alert_and_mask_validates_shape():
    base = Signals(np.zeros(4), np.ones(4, dtype=bool), np.zeros(4))
    assert base.heat_alert_mask() is None
    assert base.heat_alert is None
    quiet = Signals(np.zeros(4), np.ones(4, dtype=bool), np.zeros(4), heat_alert=np.zeros(4, dtype=bool))
    assert quiet.heat_alert_mask() is None
    active = Signals(np.zeros(4), np.ones(4, dtype=bool), np.zeros(4), heat_alert=[False, True, True, False])
    np.testing.assert_array_equal(active.heat_alert_mask(), [False, True, True, False])
    wrong = Signals(np.zeros(4), np.ones(4, dtype=bool), np.zeros(4), heat_alert=np.zeros(3, dtype=bool))
    with pytest.raises(ValueError, match="shape"):
        wrong.heat_alert_mask()


def test_generate_loads_marks_low_income_cooling_vulnerable(cfg):
    index = _index(1)
    loads = generate_loads(index, _ambient(index), cfg, 1)
    vulnerable = [f for f in loads.flex_loads if f.vulnerable]
    low_count = int(value(cfg, "neighbourhood.low_income_count"))
    assert vulnerable, "the low-income class should have opt-in cooling circuits"
    for flex in vulnerable:
        assert flex.load_class == "household_ac_opt_in"
        assert flex.tier.name == "T2"
        assert int(flex.id[3:6]) <= low_count
    meta = loads.meta.set_index("id")["vulnerable"]
    assert set(meta[meta.astype(bool)].index) == {f.id for f in vulnerable}


def test_cooling_centre_exists_only_on_alert_days(cfg):
    index = _index(2)
    alert = parse_heat_alert(
        {
            "heat_alert": {
                "dates": ["2024-05-29"],
                "level": "red",
                "source": "cooling centre test",
            }
        }
    )
    hot_cfg = dict(cfg)
    hot_cfg["heat_resilience"] = {
        **cfg["heat_resilience"],
        "cooling_centre_kw": {**cfg["heat_resilience"]["cooling_centre_kw"], "value": 3.0},
    }
    loads = generate_loads(index, _ambient(index), hot_cfg, 1, heat_alert=alert)
    assert "COOLING-CENTRE" in loads.p_kw.columns
    centre = loads.meta.set_index("id").loc["COOLING-CENTRE"]
    assert centre["tier"] == "T0"
    assert bool(centre["critical_bus"])
    assert centre["load_class"] == "cooling_centre"
    assert loads.p_kw["COOLING-CENTRE"].iloc[96:].eq(3.0).all()
    assert loads.p_kw["COOLING-CENTRE"].iloc[:96].eq(0.0).all()

    default = generate_loads(index, _ambient(index), cfg, 1, heat_alert=alert)
    assert "COOLING-CENTRE" not in default.p_kw.columns


def test_cooling_centre_without_alert_is_rejected(cfg):
    cfg_with_centre = dict(cfg)
    cfg_with_centre["heat_resilience"] = {
        **cfg["heat_resilience"],
        "cooling_centre_kw": {**cfg["heat_resilience"]["cooling_centre_kw"], "value": 3.0},
    }
    index = _index(1)
    with pytest.raises(ValueError, match="requires a heat_alert"):
        generate_loads(index, _ambient(index), cfg_with_centre, 1)
