"""P0 scenarios (E4 heatwave onset lag and forecast-value variants, E7 repeated curtailment).

Checks the YAML against the runner's own validation (keys documented in scenarios/README.md, override
paths, controller and forecaster names, heat-alert parsing), that the onset dates come from the committed
Lucknow weather, and that the declaration lag starts the heat alert on onset day 2.
"""

import copy
import datetime as dt

import pandas as pd
import pytest
import yaml

from dtg.config import load_assumptions, repo_root, value
from dtg.dispatch.registry import REGISTRY
from dtg.schema import STEP, TZ
from dtg.simulator import weather
from dtg.simulator.heat_alert import parse_heat_alert
from dtg.simulator.run import resolve

LAG = "heatwave_onset_lag_2024"
NOLAG = "heatwave_onset_nolag_2024"
GBM = "heatwave_onset_lag_2024_gbm"
ORACLE = "heatwave_onset_lag_2024_oracle"
CURTAIL = "repeated_curtail_5d"
P0 = (LAG, NOLAG, GBM, ORACLE, CURTAIL)
ONSET = dt.date(2024, 6, 7)

# The keys the runner reads (scenarios/README.md).
DOCUMENTED_KEYS = {
    "name",
    "description",
    "days",
    "variant",
    "seed",
    "thermal_profile",
    "criterion_mode",
    "controller",
    "forecaster",
    "ambient_forecast",
    "bess_kwh",
    "bess_topology",
    "events",
    "overrides",
    "headroom_every_steps",
    "save_loads",
    "heat_alert",
    "heat_alert_file",
}
FORECASTERS = {"persistence", "oracle", "quantile_gbm"}
EVENT_DISABLE = {"outages", "comms", "meter", "timeouts"}


def _load(name: str) -> dict:
    spec = yaml.safe_load((repo_root() / "scenarios" / f"{name}.yaml").read_text(encoding="utf-8"))
    # YAML reads bare ISO dates as datetime.date; the runner accepts both, the tests compare ISO strings.
    if "days" in spec:
        spec["days"] = {key: str(value) for key, value in spec["days"].items()}
    return spec


@pytest.fixture
def cfg():
    return copy.deepcopy(load_assumptions())


@pytest.mark.parametrize("name", P0)
def test_p0_yaml_passes_the_runner_validation(name):
    spec = _load(name)
    assert spec["name"] == name
    assert set(spec) <= DOCUMENTED_KEYS, set(spec) - DOCUMENTED_KEYS
    resolved, _, _ = resolve(spec)  # rejects unknown override paths and non-leaves
    assert resolved["controller"]["name"] in REGISTRY
    assert resolved["forecaster"]["name"] in FORECASTERS
    days = spec["days"]
    assert set(days) == {"start", "end"}
    start, end = dt.date.fromisoformat(str(days["start"])), dt.date.fromisoformat(str(days["end"]))
    assert start < end
    assert set(spec.get("events", {}).get("overrides", {}).get("disable", [])) <= EVENT_DISABLE
    if "heat_alert" in spec:
        assert parse_heat_alert(spec) is not None  # validates dates, level and source


@pytest.mark.parametrize("name", P0)
def test_p0_windows_are_complete_days_of_the_committed_weather(name):
    spec = _load(name)
    data = weather.to_15min(weather.load_weather())
    selected = data.loc[
        (data.index >= pd.Timestamp(spec["days"]["start"], tz=TZ))
        & (data.index < pd.Timestamp(spec["days"]["end"], tz=TZ))
    ]
    assert (
        len(selected)
        == (dt.date.fromisoformat(spec["days"]["end"]) - dt.date.fromisoformat(spec["days"]["start"])).days
        * 96
    )


def test_onset_is_the_first_day_of_the_longest_2024_run_above_the_heatwave_threshold(cfg):
    # The onset is taken from the data, not typed in: the longest 2024 run of days with a maximum at or
    # above weather.heatwave_tmax_c is the one heatwave_2024 uses, and it starts on ONSET.
    data = weather.to_15min(weather.load_weather())
    daily = weather._daily_max(data)
    runs = weather._heatwave_runs(daily, float(value(cfg, "weather.heatwave_tmax_c")))
    longest = sorted(runs, key=lambda run: (-len(run), run[0]))[0]
    assert longest[0].date() == ONSET
    assert len(longest) == 13
    chosen = weather.pick_days(data, "heatwave_run", 1, cfg=cfg)
    assert chosen.index.normalize()[0].date() == ONSET
    # The E7 block and the E4 window are the first days of that run.
    assert _load(CURTAIL)["days"]["start"] == ONSET.isoformat()
    assert _load(LAG)["days"]["start"] == ONSET.isoformat()


@pytest.mark.parametrize("name", [LAG, GBM, ORACLE])
def test_heat_alert_starts_on_onset_day_2(name, cfg):
    spec = _load(name)
    lag = int(value(cfg, "forecasting.heatwave_declaration_lag_days"))
    assert lag == 1  # IMD declares on the second day of the criteria
    alert = parse_heat_alert(spec)
    assert min(alert.dates) == ONSET + dt.timedelta(days=lag)
    index = pd.date_range(
        f"{spec['days']['start']} 00:00", f"{spec['days']['end']} 00:00", freq=STEP, tz=TZ, inclusive="left"
    )
    mask = alert.mask(index)
    assert not mask[:96].any()  # onset day: no heat alert
    assert mask[96:].all()  # day 2 onward: alert on every step
    assert alert.dates_outside(index) == []


def test_no_lag_twin_alerts_from_onset_day_1(cfg):
    spec = _load(NOLAG)
    alert = parse_heat_alert(spec)
    assert min(alert.dates) == ONSET
    index = pd.date_range(
        f"{spec['days']['start']} 00:00", f"{spec['days']['end']} 00:00", freq=STEP, tz=TZ, inclusive="left"
    )
    assert alert.mask(index).all()


def test_lag_and_no_lag_twins_differ_only_in_the_alert_dates():
    lag, nolag = _load(LAG), _load(NOLAG)
    for spec in (lag, nolag):
        spec.pop("name")
        spec.pop("description")
        spec["heat_alert"].pop("dates")
        spec["heat_alert"].pop("source")
    assert lag == nolag


@pytest.mark.parametrize("name", [GBM, ORACLE])
def test_forecast_value_variants_differ_only_in_the_forecaster(name):
    base, variant = _load(LAG), _load(name)
    for spec in (base, variant):
        spec.pop("name")
        spec.pop("description")
        spec.pop("forecaster")
    assert base == variant
    assert _load(name)["forecaster"]["name"] in FORECASTERS
    assert _load(LAG)["forecaster"]["name"] == "persistence"


def test_repeated_curtail_block_uses_the_overloaded_household_scale():
    spec = _load(CURTAIL)
    assert spec["days"] == {"start": "2024-06-07", "end": "2024-06-12"}  # five days
    assert spec["bess_kwh"] == 0
    assert spec["overrides"] == _load("overloaded_1p5")["overrides"]
    assert spec["controller"]["name"] == "dt_guardian"


def test_heat_alert_source_is_explicit_text():
    for name in (LAG, NOLAG, GBM, ORACLE):
        source = _load(name)["heat_alert"]["source"]
        assert isinstance(source, str) and "manual" in source


@pytest.mark.parametrize("controller", ["dt_guardian", "dtg_no_fairness", "rotation"])
def test_p0_fairness_uses_the_integrated_config_floor(controller):
    import math
    from types import SimpleNamespace

    from dtg.experiments import headline as H
    from dtg.experiments import metrics as M

    cell = H.cell_spec(_load(CURTAIL), controller)
    _, resolved_cfg, _ = resolve(cell)
    floor = value(resolved_cfg, "dispatch.fairness_min_curtailment_kwh")
    assert floor == value(load_assumptions(), "dispatch.fairness_min_curtailment_kwh")
    circuits = pd.DataFrame({"curtailed_min": [15.0, 0.0], "curtailed_kwh": [floor / 2, 0.0]})
    run = SimpleNamespace(
        manifest={"resolved_config": resolved_cfg}, load_tables={"curtailment_by_load": circuits}
    )
    metrics = M.fairness_indices(run)
    assert all(math.isnan(metrics[key]) for key in M.FAIRNESS_KEYS)
    assert metrics["fairness_reason"] == f"curtailment below {floor:g} kWh; fairness undefined"
