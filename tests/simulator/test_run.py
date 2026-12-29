"""Independent checks of closed-loop physics, serialization and fault handling."""

import copy
import math
import os

import numpy as np
import pandas as pd
import pytest

from dtg.schema import validate_timeseries
from dtg.simulator.loads import generate_loads, net_kva
from dtg.simulator.outages import generate_events
from dtg.simulator.renewable import pv_kw
from dtg.simulator.run import action_payload, resolve, run_scenario, scenario_weather
from dtg.thermal.model import ThermalParams, simulate

pytestmark = pytest.mark.slow


def smoke():
    return resolve("scenarios/smoke.yaml")[0]


def test_smoke_determinism_and_physics(tmp_path):
    spec = smoke()
    a = run_scenario(spec, tmp_path / "a")
    b = run_scenario(spec, tmp_path / "b")
    assert len(a.timeseries) == 96
    validate_timeseries(a.timeseries)
    assert (a.out_path / "timeseries.csv").read_bytes() == (b.out_path / "timeseries.csv").read_bytes()
    assert {"seed", "git_sha", "git_dirty", "config_sha256", "runtime_s", "n_steps"} <= a.manifest.keys()
    _, cfg, _ = resolve(spec)
    met = scenario_weather(spec, cfg)
    loads = generate_loads(met.index, met.temperature_c, cfg, spec["seed"])
    pv = pv_kw(met.shortwave_wm2, None, met.temperature_c, cfg=cfg)
    kva = net_kva(loads, pv)
    np.testing.assert_allclose(a.timeseries.dt_kva, kva, atol=1e-6)
    thermal = simulate(kva.to_numpy(), met.temperature_c.to_numpy(), ThermalParams.from_config(cfg))
    for col in ["top_oil_c", "hot_spot_c", "loss_of_life_h"]:
        np.testing.assert_allclose(a.timeseries[col], thermal[col])


@pytest.mark.parametrize("battery", [0, 100])
def test_outage(battery):
    spec = smoke()
    spec["bess_kwh"] = battery
    spec["events"]["overrides"] = {
        "outages_local": [["22:00", "24:00"]],
        "disable": ["comms", "meter", "timeouts"],
    }
    out = run_scenario(spec, write=False)
    cut = out.timeseries.loc[~out.timeseries.supply_available]
    assert len(cut) == 8
    assert (cut.dt_kva == 0).all()
    if battery:
        assert (cut.critical_unserved_kw == 0).all()
        assert (cut.bess_soc > 0.1).all()
    else:
        assert (cut.critical_served_kw == 0).all()
        assert (cut.critical_unserved_kw > 7).all()


def test_override_and_blocks():
    spec = smoke()
    before = copy.deepcopy(spec)
    a = run_scenario(spec, write=False)
    assert spec == before
    spec["overrides"] = {"neighbourhood.household_scale": 0.2}
    b = run_scenario(spec, write=False)
    assert b.summary["peak_kva"] < a.summary["peak_kva"]
    assert b.manifest["resolved_overrides"]["neighbourhood.household_scale"] == 0.2
    hot = run_scenario("scenarios/hot_evening.yaml", write=False)
    assert len(hot.timeseries) == 288
    assert sum(e.type == "BLOCK_START" for e in hot.events) == hot.manifest["thermal_blocks"]


def test_local_outage_each_day():
    index = pd.date_range("2025-05-15", periods=192, freq="15min", tz="Asia/Kolkata")
    schedule = generate_events(index, None, 1, overrides={"outages_local": [["22:00", "24:00"]]})
    assert (~schedule.supply_available(index)).sum() == 16


@pytest.mark.slow
def test_heatwave_runtime(record_property):
    out = run_scenario("scenarios/heatwave_2024.yaml", write=False)
    assert len(out.timeseries) == 13 * 96
    runtime = out.manifest["runtime_s"]
    assert math.isfinite(runtime) and runtime > 0
    record_property("heatwave_runtime_s", runtime)
    # A wall-clock budget belongs to a specified benchmark machine/load, not every test runner.
    budget = os.environ.get("DTG_HEATWAVE_MAX_RUNTIME_S")
    if budget is not None:
        limit = float(budget)
        assert math.isfinite(limit) and limit > 0, "runtime budget must be finite and positive"
        assert runtime < limit


def test_ev_completion_excludes_boundaries_and_gaps():
    from dtg.simulator.session_metrics import ev_summary

    index = pd.date_range("2025-05-01", periods=192, freq="15min", tz="Asia/Kolkata")

    def session(arr, dep, delivered=5):
        return dict(
            arrival=index[0] + pd.Timedelta(hours=arr),
            departure=index[0] + pd.Timedelta(hours=dep),
            energy_need_kwh=5,
            energy_delivered_kwh=delivered,
        )

    records = {
        "met": session(19, 31),
        "missed": session(20, 32, 3),
        "end_cut": session(43, 55),
        "start_cut": session(-5, 7),
    }
    summary = ev_summary(records, index)
    assert summary["ev_eligible_sessions"] == 2
    assert summary["ev_completion_pct"] == 50
    assert summary["ev_delivered_kwh"] == 8
    assert summary["ev_truncated_sessions"] == 2
    gapped = index[:96].append(index[192 - 24 :])
    assert ev_summary({"crosses_gap": session(19, 43)}, gapped)["ev_eligible_sessions"] == 0
    out = run_scenario("scenarios/hot_days_disjoint.yaml", write=False)
    assert out.summary["ev_completion_pct"] is None
    assert out.summary["ev_truncated_sessions"] == 60


@pytest.mark.parametrize(
    "name", ["hot_evening", "heatwave_2024", "outage_2h", "legacy_dt", "overloaded_1p5", "forecast_miss_4C"]
)
def test_headline_has_observed_ev_sessions(name):
    out = run_scenario(f"scenarios/{name}.yaml", write=False)
    assert out.manifest["thermal_blocks"] == 1
    assert out.summary["ev_eligible_sessions"] > 0


def test_heat_alert_run_records_signal_events_and_manifest():
    spec = {
        "name": "unit_heat_alert",
        "days": {"synthetic": {"tmax": 44, "tmin": 30, "n": 1}},
        "seed": 20261207,
        "controller": {"name": "no_control"},
        "forecaster": {"name": "oracle"},
        "bess_kwh": 0,
        "events": {"overrides": {"disable": ["outages", "comms", "meter", "timeouts"]}},
        "heat_alert": {
            "dates": ["2025-05-15"],
            "level": "red",
            "source": "manual — runner plumbing test",
        },
        "overrides": {"heat_resilience.cooling_centre_kw": 3},
    }
    out = run_scenario(spec, write=False)
    assert out.timeseries["heat_alert"].astype(bool).all()
    assert out.timeseries.headroom_kva.isna().all()  # no_control never builds headroom
    assert out.timeseries.headroom_kva_applied.isna().all()
    assert out.manifest["heat_alert"]["dates"] == ["2025-05-15"]
    assert out.manifest["heat_alert"]["source"] == "manual — runner plumbing test"
    assert out.manifest["heat_alert"]["steps"] == 96
    assert out.summary["heat_alert_steps"] == 96
    assert out.summary["heat_alert_days"] == 1
    events = [e for e in out.events if e.type == "HEAT_ALERT"]
    assert len(events) == 1
    assert events[0].payload["level"] == "red"
    assert events[0].payload["cooling_centre_kw"] == 3.0
    meta = out.load_tables["loads_meta"].set_index("id")
    assert meta.loc["COOLING-CENTRE", "tier"] == "T0"
    assert bool(meta.loc["COOLING-CENTRE", "critical_bus"])
    assert int(meta["vulnerable"].astype(bool).sum()) > 0


def test_scenario_without_heat_alert_has_no_signal_or_manifest_block():
    out = run_scenario(smoke(), write=False)
    assert not out.timeseries["heat_alert"].any()
    assert out.manifest["heat_alert"] is None
    assert out.summary["heat_alert_steps"] == 0
    assert not any(e.type == "HEAT_ALERT" for e in out.events)


def test_action_payload_has_structured_tier_and_round_trips():
    import json

    from dtg.dispatch.assets import Tier
    from dtg.dispatch.types import Action, ActionKind, WhyRecord
    from dtg.schema import TZ

    why = WhyRecord("HH-001-AC", Tier.T2, "moved 21:15 to 13:00", -1.2, None, 30.0, 10.0, True)
    action = Action(pd.Timestamp("2025-05-15 18:15", tz=TZ), "HH-001-AC", ActionKind.CURTAIL, 1.2, why)
    payload = action_payload(action, 1.1)
    assert payload["tier"] == "T2" and isinstance(payload["tier"], str)
    assert payload["why"] == why.sentence()  # the prose is kept for humans, not for metrics
    assert payload["realised_kw"] == 1.1
    assert json.loads(json.dumps(payload))["tier"] == "T2"
