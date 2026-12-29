"""Metric families on hand-built toy runs (exact values), comparisons, NaN handling and docs sync.

Toy runs use the real assumptions (thermal criterion, ageing cost, tariff) and hand-made timeseries, load
tables and summaries, so each expected value can be checked by hand. The smoke run is the only real run.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions, value
from dtg.experiments import metrics as M
from dtg.schema import STEP, TZ
from dtg.simulator.events import Event
from dtg.simulator.run import RunResult, run_scenario

ROOT = Path(__file__).resolve().parents[2]
# Local summer day: 05:00-10:00 is the -15 % grid band; 09:00-16:00 is the solar window.
START = "2025-05-15 08:00"
CFG = load_assumptions()

BASE = dict(
    hot_spot_c=80.0,
    top_oil_c=60.0,
    dt_kva=100.0,
    dt_kva_pu=0.5,
    loss_of_life_h=0.0,
    rel_ageing=0.1,
    critical_served_kw=0.0,
    critical_unserved_kw=0.0,
    unserved_kw=0.0,
    supply_available=True,
    pv_kw=0.0,
    dt_p_kw=100.0,
    ev_kw=0.0,
    flex_kw=0.0,
    bau_p_kw=100.0,
    bess_p_kw=0.0,
    shifted_kw=0.0,
    curtailed_kw=0.0,
    fc_p10_kva=90.0,
    fc_p90_kva=110.0,
    bau_kva=100.0,
    v_proxy_max_pu=1.0,
    v_proxy_min_pu=1.0,
    reverse_flow_kw=0.0,
    binding_constraint="none",
)


def toy_frame(n: int = 8, **overrides) -> pd.DataFrame:
    index = pd.date_range(START, periods=n, freq=STEP, tz=TZ, name="timestamp")
    data = {}
    for key, default in BASE.items():
        values = overrides.pop(key, default)
        data[key] = np.broadcast_to(np.asarray(values), (n,)).copy()
    if overrides:
        raise ValueError(f"unknown toy columns {sorted(overrides)}")
    frame = pd.DataFrame(data, index=index)
    frame["supply_available"] = frame["supply_available"].astype(bool)
    return frame


def toy_meta() -> pd.DataFrame:
    rows = [
        ("CLINIC", "critical", "T0", True, "behavioural"),
        ("TELECOM", "critical", "T0", True, "behavioural"),
        ("HH-001", "household_low_income", "T2", False, "behavioural"),
        ("HH-002", "household_middle_income", "T2", False, "behavioural"),
        ("SHOP-1", "shop", "T2", False, "behavioural"),
        ("PUMP-1", "pump", "T3", False, "direct"),
        ("EV-01", "ev_charger", "T3", False, "direct"),
        ("LIGHTING", "street_lighting", "T1", False, "behavioural"),
    ]
    return pd.DataFrame(rows, columns=["id", "load_class", "tier", "critical_bus", "control"])


def toy_circuits(minutes=(30.0, 0.0, 60.0), continuous=(15.0, 0.0, 30.0)) -> pd.DataFrame:
    ids = [f"HH-{k:03d}-AC" for k in range(1, len(minutes) + 1)]
    return pd.DataFrame(
        {
            "load_id": ids,
            "tier": ["T2"] * len(ids),
            "curtailed_min": list(minutes),
            "curtailed_kwh": [m / 60 for m in minutes],
            "max_continuous_min": list(continuous),
            "max_daily_min": list(minutes),
        }
    )


def toy_pumps(runs=(3.5, 4.0, 5.0)) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "load_id": [f"PUMP-{k}" for k in range(1, len(runs) + 1)],
            "date": ["2025-05-15"] * len(runs),
            "run_h": list(runs),
            "target_run_h": [4.0] * len(runs),
        }
    )


def toy_summary(**overrides) -> dict:
    summary = {
        "ev_eligible_sessions": 0,
        "ev_completed_sessions": 0,
        "ev_completion_pct": None,
        "ev_requested_kwh": 0,
        "ev_delivered_kwh": 0,
    }
    summary.update(overrides)
    return summary


def toy_run(n: int = 8, *, events=(), summary=None, tables=None, **overrides) -> RunResult:
    frame = toy_frame(n, **overrides)
    if tables is None:
        tables = {
            "loads_meta": toy_meta(),
            "curtailment_by_load": toy_circuits(),
            "pump_run_by_day": toy_pumps(),
        }
    return RunResult(
        timeseries=frame,
        events=list(events),
        manifest={"scenario": {"criterion_mode": "normal"}, "resolved_config": CFG},
        summary=toy_summary() if summary is None else summary,
        out_path=None,
        load_tables=tables,
    )


def _numeric(value_):
    return isinstance(value_, (int, float)) and not isinstance(value_, bool)


def _same(a, b, rel=1e-6):
    if isinstance(a, str) or isinstance(b, str):
        return a == b
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return a == pytest.approx(b, rel=rel, abs=1e-9)


# ---------------------------------------------------------------------------- families


def test_transformer_family_exact():
    events = [
        Event(pd.Timestamp(START, tz=TZ), "ESCALATION", {"code": "INSUFFICIENT_FLEX"}),
        Event(pd.Timestamp(START, tz=TZ), "ESCALATION", {"code": "INSUFFICIENT_FLEX"}),
        Event(pd.Timestamp(START, tz=TZ), "ESCALATION", {"code": "OTHER"}),
    ]
    run = toy_run(
        hot_spot_c=[80, 121, 119, 125, 80, 80, 80, 80],  # over 120 at steps 1 and 3
        top_oil_c=[60, 60, 106, 60, 60, 60, 60, 60],  # over 105 at step 2
        dt_kva_pu=[0.5, 0.5, 0.5, 0.5, 1.6, 0.5, 0.5, 0.5],  # over 1.5 pu at step 4
        rel_ageing=[0.1] * 8,
        loss_of_life_h=[0, 0, 0, 0, 0, 0, 0, 2.0],
        events=events,
    )
    out = M.transformer_safety(run)
    assert out["max_hot_spot_c"] == 125
    assert out["max_top_oil_c"] == 106
    assert out["loss_of_life_h"] == 2.0
    assert out["mean_relative_ageing_pu"] == pytest.approx(0.1)
    # 600 000 INR replacement / 180 000 h design life x 2 h of loss of life
    assert out["ageing_cost_inr"] == pytest.approx(600_000 / 180_000 * 2.0)
    assert out["minutes_over_hot_spot_min"] == 30  # steps 1 and 3
    assert out["minutes_over_top_oil_min"] == 15  # step 2
    assert out["minutes_over_current_min"] == 15  # step 4
    assert out["minutes_over_normal_criterion_min"] == 60  # steps 1 to 4, each counted once
    assert out["insufficient_flex_events_n"] == 2


def test_reliability_family_exact():
    run = toy_run(
        critical_unserved_kw=[0, 0, 0, 4, 4, 0, 0, 0],
        critical_served_kw=[5, 5, 5, 1, 1, 5, 5, 5],
        unserved_kw=[0, 0, 0, 10, 10, 0, 0, 0],
        supply_available=[True, True, True, False, False, True, True, True],
    )
    out = M.reliability(run)
    assert out["essential_eens_kwh"] == pytest.approx(8 * 0.25)  # 8 kW-steps of T0 demand unserved
    assert out["essential_connections_n"] == 2  # CLINIC and TELECOM
    assert out["essential_customer_min_lost"] == pytest.approx(2 * 15 * 2)  # 2 connections, 2 steps
    assert out["critical_bus_availability_pct"] == pytest.approx(100 * 32 / 40)
    assert out["total_unserved_kwh"] == pytest.approx(20 * 0.25)
    assert out["outage_min"] == 30
    assert out["customer_connections_n"] == 3  # HH-001, HH-002, SHOP-1; not pumps, EV or lighting
    assert out["customer_min_lost_all"] == pytest.approx(3 * 30)
    assert out["connection_reason"] == "available"


def test_grid_family_exact():
    run = toy_run(
        n=16,
        dt_kva=[100, 100, 100, 100, 300] + [100] * 11,
        dt_kva_pu=[0.5, 0.5, 0.5, 0.5, 1.5, 0.5, 1.2] + [0.5] * 9,
        shifted_kw=[0, 0, 4] + [0] * 13,
        flex_kw=[2.0] * 16,  # 12 steps (09:00-16:00) x 2 kW, and 4 steps before 09:00
        pv_kw=10.0,
        dt_p_kw=[-3.0] + [4.0] * 15,  # one reverse-flow step, PV exported 3 kW
    )
    out = M.grid(run)
    assert out["peak_kva"] == 300
    assert out["peak_pu"] == 1.5
    assert out["peak_import_kw"] == 4.0
    assert out["hours_above_1pu_h"] == pytest.approx(2 * 0.25)  # steps with 1.5 and 1.2 pu
    assert out["load_shifted_kwh"] == pytest.approx(4 * 0.25)
    assert out["flex_kwh_solar_window_kwh"] == pytest.approx(12 * 2 * 0.25)
    # PV used on site: 10 kW each step, less the 3 kW exported at the reverse-flow step
    assert out["pv_self_consumption_kwh"] == pytest.approx((10 * 15 + 7) * 0.25)
    assert out["renewable_aligned_kwh"] == pytest.approx(12 * 2 * 0.25 + (10 * 15 + 7) * 0.25)
    assert out["reverse_flow_h"] == pytest.approx(0.25)
    assert out["min_net_kw"] == -3.0


def test_tod_cost_uses_grid_and_ev_categories():
    run = toy_run(
        n=2,
        dt_p_kw=[4.0, 4.0],
        ev_kw=[2.0, 0.0],
    )
    grid_price = 6.50 * (1 - 0.15)  # May is summer; 08:00 sits in the 05:00-10:00 band (-15 %)
    ev_price = 7.70  # 08:00 is outside the solar window, so no EV discount
    expected = 0.25 * (2.0 * grid_price + 2.0 * ev_price) + 0.25 * (4.0 * grid_price)
    assert M.grid(run)["tod_energy_cost_inr"] == pytest.approx(expected)
    assert value(CFG, "tariff.grid_tod_summer_bands")[0][2] == -15


def test_customer_family_exact():
    summary = toy_summary(
        ev_eligible_sessions=4,
        ev_completion_pct=75.0,
        ev_requested_kwh=20.0,
        ev_delivered_kwh=15.0,
    )
    run = toy_run(curtailed_kw=[0, 2, 2, 0, 0, 0, 0, 0], summary=summary)
    out = M.customer(run)
    assert out["curtailed_kwh"] == pytest.approx(4 * 0.25)
    assert out["max_consecutive_interruption_min"] == 30  # longest over the three circuits
    assert out["ev_completion_pct"] == 75.0
    assert out["ev_eligible_sessions_n"] == 4
    assert out["ev_unmet_kwh"] == pytest.approx(5.0)
    assert out["pump_shortfall_h"] == pytest.approx(0.5)  # 4 - 3.5; overrun on PUMP-3 is not netted
    assert out["ev_reason"] == out["pump_reason"] == out["circuit_reason"] == "available"


def test_fairness_family_exact():
    # Circuits curtailed 300, 0, 600 minutes = 15 kWh in total, above the 5 kWh floor.
    tables = {"loads_meta": toy_meta(), "curtailment_by_load": toy_circuits((300.0, 0.0, 600.0))}
    out = M.fairness_indices(toy_run(tables=tables))
    assert out["fairness_spread_min"] == 600
    assert out["fairness_worst_served_min"] == 600
    assert out["fairness_jain_index"] == pytest.approx(0.6)  # (900)^2 / (3 x 450000)
    assert out["fairness_gini_index"] == pytest.approx(120 / 270)
    assert out["fairness_reason"] == "available"


def test_fairness_config_floor_is_five_kwh():
    assert value(CFG, "dispatch.fairness_min_curtailment_kwh") == 5


def test_fairness_is_nan_below_the_curtailment_floor_and_reported_at_it():
    floor = 5.0
    # 30 + 60 minutes = 1.5 kWh, below the floor: every fairness key is NaN and the reason names it.
    below = M.fairness_from_circuits(toy_circuits((30.0, 0.0, 60.0)), floor)
    assert all(math.isnan(below[k]) for k in M.FAIRNESS_KEYS)
    assert below["fairness_reason"] == "curtailment below 5 kWh; fairness undefined"
    # Just under the floor (4.9998 kWh) is still NaN.
    just_under = M.fairness_from_circuits(toy_circuits((299.99, 0.0, 0.0)), floor)
    assert math.isnan(just_under["fairness_jain_index"])
    assert just_under["fairness_reason"].startswith("curtailment below 5 kWh")
    # Exactly the floor is reported, and the inclusive boundary is the one the reason describes.
    at_floor = M.fairness_from_circuits(toy_circuits((300.0, 0.0, 0.0)), floor)
    assert at_floor["fairness_reason"] == "available"
    assert at_floor["fairness_jain_index"] == pytest.approx(1 / 3)
    assert at_floor["fairness_spread_min"] == 300
    # Above the floor is reported as before.
    above = M.fairness_from_circuits(toy_circuits((30.0, 0.0, 600.0)), floor)
    assert above["fairness_reason"] == "available"
    assert above["fairness_jain_index"] == pytest.approx((630**2) / (3 * (30**2 + 600**2)))


def test_zero_curtailment_is_undefined_not_equal():
    # results-v1 reported Jain = 1.0 for runs that curtailed nothing; that is now NaN with a reason.
    out = M.fairness_from_circuits(toy_circuits((0.0, 0.0, 0.0)), 5.0)
    assert all(math.isnan(out[k]) for k in M.FAIRNESS_KEYS)
    assert out["fairness_reason"].startswith("curtailment below 5 kWh")


def test_fairness_reason_names_the_missing_circuit_table_and_stays_out_of_circuit_reason():
    out = M.fairness_from_circuits(None, 5.0)
    assert math.isnan(out["fairness_jain_index"])
    assert out["fairness_reason"] == "no opt-in circuits in this run"
    empty = M.fairness_from_circuits(toy_circuits((0.0, 0.0, 0.0)).iloc[:0], 5.0)
    assert empty["fairness_reason"] == "no opt-in circuits in this run"


def _action(load_id, payload_extra, t=None):
    payload = {"load_id": load_id, "kind": "curtail", "kw": 1.0, "realised_kw": 1.0, "why": "T9 prose"}
    payload.update(payload_extra)
    return Event(pd.Timestamp(START, tz=TZ) if t is None else t, "ACTION", payload)


def test_action_tiers_prefers_the_structured_event_tier():
    run = toy_run(events=[_action("HH-001-AC", {"tier": "T3"})])  # loads_meta says T2 for HH-001
    assert M.action_tiers(run)["HH-001-AC"] == "T3"


def test_action_tiers_falls_back_to_loads_meta_for_old_logs_and_ignores_prose():
    # Old log: ACTION has no tier field and its why prose claims T3. The tier comes from loads_meta.
    old = _action("HH-001", {"why": "HH-001 · T3 · moved 21:15 to 13:00"})
    tiers = M.action_tiers(toy_run(events=[old]))
    assert tiers["HH-001"] == "T2"
    assert tiers["PUMP-1"] == "T3"  # no ACTION for this load at all: loads_meta still supplies it
    # EV session ids are "vehicle/date"; an old log resolves them through the vehicle's loads_meta row.
    ev_old = _action("EV-01/2024-05-31", {"why": "EV-01 · T9 prose"})
    assert M.action_tiers(toy_run(events=[ev_old]))["EV-01/2024-05-31"] == "T3"


def test_action_tiers_leaves_unknown_loads_absent():
    ghost = _action("GHOST-1", {"tier": ""})  # empty tier is not a tier
    tiers = M.action_tiers(toy_run(events=[ghost], tables={}))
    assert "GHOST-1" not in tiers
    assert tiers == {}
    no_meta = M.action_tiers(toy_run(events=[_action("HH-009", {"tier": "T2"})], tables={}))
    assert no_meta == {"HH-009": "T2"}


def test_forecast_family_exact():
    run = toy_run(bau_kva=[100, 100, 120, 80, 100, 100, 100, 100])
    out = M.forecast(run)
    assert out["forecast_coverage_pct"] == pytest.approx(75.0)  # 120 above p90 and 80 below p10 are misses
    assert out["forecast_coverage_gap_pp"] == pytest.approx(-5.0)
    assert out["forecast_mean_width_kva"] == pytest.approx(20.0)
    assert out["forecast_reason"] == "available"


def test_commercial_family_exact_and_excludes_bess_and_outages():
    bau = np.arange(10, 110, 10.0)  # 10..100; the 90th percentile is 91, so only the 100 kVA step is selected
    run = toy_run(
        n=10,
        bau_kva=bau,
        bau_p_kw=[100.0] * 10,
        dt_p_kw=[100.0] * 9 + [60.0],
        bess_p_kw=[0.0] * 9 + [10.0],  # battery discharge is not demand-side flexibility
    )
    out = M.commercial(run)
    assert out["verified_flex_steps_n"] == 1
    assert out["verified_flex_mean_kw"] == pytest.approx(100 - (60 + 10))
    assert out["verified_flex_kwh"] == pytest.approx(30 * 0.25)
    # The highest BAU step is in an outage (dt_p 0 would show a 100 kW reduction): it must not be counted.
    # The threshold is taken over supplied steps only, so the 90 kVA step is the selected one.
    out_outage = M.commercial(
        toy_run(
            n=10,
            bau_kva=bau,
            bau_p_kw=[100.0] * 10,
            dt_p_kw=[100.0] * 9 + [0.0],
            supply_available=[True] * 9 + [False],
        )
    )
    assert out_outage["verified_flex_steps_n"] == 1
    assert out_outage["verified_flex_kwh"] == pytest.approx(0.0)


def test_no_control_has_zero_verified_flexibility():
    out = M.commercial(
        toy_run(n=10, bau_kva=np.arange(10, 110, 10.0), bau_p_kw=[100.0] * 10, dt_p_kw=[100.0] * 10)
    )
    assert out["verified_flex_kwh"] == 0
    assert out["verified_flex_mean_kw"] == 0


# ---------------------------------------------------------------------------- compare


def test_compare_deltas_and_percentages():
    base = toy_run(
        dt_kva=[100, 100, 100, 300, 100, 100, 100, 100], dt_p_kw=[100, 100, 100, 200, 100, 100, 100, 100]
    )
    run = toy_run(
        dt_kva=[100, 100, 100, 240, 100, 100, 100, 100], dt_p_kw=[100, 100, 100, 150, 100, 100, 100, 100]
    )
    diff = M.compare(run, base)
    assert diff["peak_kva_delta"] == pytest.approx(-60)
    assert diff["peak_kva_pct"] == pytest.approx(-20)
    assert diff["peak_import_kw_delta"] == pytest.approx(-50)
    assert diff["peak_import_kw_pct"] == pytest.approx(-25)
    assert diff["peak_import_reduction_kw"] == pytest.approx(50)
    # every numeric metric gets both keys
    numeric = [k for k, m in M.METRICS.items() if m.family != "reason"]
    for key in numeric:
        assert f"{key}_delta" in diff and f"{key}_pct" in diff
    assert not any(k.endswith("_reason") for k in diff)


def test_compare_with_itself_is_zero_and_zero_baseline_gives_nan_pct():
    run = toy_run(critical_unserved_kw=[0, 0, 0, 4, 0, 0, 0, 0])
    same = M.compare(run, run)
    assert all(v == 0 or math.isnan(v) for v in same.values())
    other = toy_run()  # no critical unserved energy in the baseline
    diff = M.compare(run, other)
    assert diff["essential_eens_kwh_delta"] == pytest.approx(1.0)
    assert math.isnan(diff["essential_eens_kwh_pct"])


def test_compare_values_guards_near_zero_float_noise_denominator():
    a = {k: 0.0 for k, m in M.METRICS.items() if m.family != "reason"}
    b = dict(a)
    a["verified_flex_kwh"] = 16.4
    b["verified_flex_kwh"] = -1.108e-12
    a["peak_kva"] = 180.0
    b["peak_kva"] = 200.0
    diff = M.compare_values(a, b)
    assert math.isnan(diff["verified_flex_kwh_pct"])
    assert diff["peak_kva_pct"] == pytest.approx(-10.0)


# ---------------------------------------------------------------------------- NaN handling


def test_missing_inputs_give_nan_with_reason_never_zero():
    no_circuits = toy_run(tables={"loads_meta": toy_meta(), "curtailment_by_load": toy_circuits().iloc[:0]})
    out = M.compute(no_circuits)
    assert math.isnan(out["fairness_jain_index"])
    assert out["fairness_reason"] == "no opt-in circuits in this run"
    assert math.isnan(out["max_consecutive_interruption_min"])
    assert out["circuit_reason"] == "no opt-in circuits in this run"

    no_quantiles = toy_run(fc_p10_kva=[np.nan] * 8, fc_p90_kva=[np.nan] * 8)
    out = M.compute(no_quantiles)
    assert math.isnan(out["forecast_coverage_pct"])
    assert out["forecast_reason"] == "forecast quantiles are all NaN"

    no_ev = toy_run(summary={"ev_eligible_sessions": 0, "ev_completion_pct": None})
    out = M.compute(no_ev)
    assert math.isnan(out["ev_completion_pct"])
    assert out["ev_reason"].startswith("no eligible EV sessions")

    old_summary = toy_run(summary={})
    assert M.compute(old_summary)["ev_reason"] == "summary has no ev_* block"

    no_meta = toy_run(tables={"curtailment_by_load": toy_circuits(), "pump_run_by_day": toy_pumps()})
    out = M.compute(no_meta)
    assert math.isnan(out["essential_customer_min_lost"])
    assert math.isnan(out["customer_min_lost_all"])
    assert out["connection_reason"].startswith("loads_meta not in run outputs")

    no_pumps = toy_run(
        tables={
            "loads_meta": toy_meta(),
            "curtailment_by_load": toy_circuits(),
            "pump_run_by_day": toy_pumps().iloc[:0],
        }
    )
    assert M.compute(no_pumps)["pump_reason"] == "no pumps in this run"


def test_compute_rejects_a_registry_mismatch(monkeypatch):
    original = M.transformer_safety
    monkeypatch.setattr(M, "transformer_safety", lambda run: {**original(run), "undocumented_thing": 1.0})
    with pytest.raises(RuntimeError, match="undocumented_thing"):
        M.compute(toy_run())


# ---------------------------------------------------------------------------- real runs


def test_smoke_run_metrics_and_schema_of_keys(tmp_path):
    run = run_scenario("scenarios/smoke.yaml", out_dir=tmp_path / "smoke", write=True)
    assert run.manifest["runtime_s"] < 5
    out = M.compute(run)
    assert list(out) == list(M.METRICS)
    assert out["peak_kva"] == pytest.approx(run.summary["peak_kva"])
    assert out["essential_eens_kwh"] == 0 and out["curtailed_kwh"] == 0
    assert math.isnan(out["ev_completion_pct"])  # the one-day smoke run truncates every EV session
    assert (
        out["circuit_reason"] == "available"
    )  # DT-REF has opt-in circuits; none is curtailed in a no-control run
    # Zero curtailment: fairness is undefined (NaN with the reason), not reported as equal (1.0).
    assert math.isnan(out["fairness_jain_index"])
    assert out["fairness_reason"] == "curtailment below 5 kWh; fairness undefined"
    assert out["max_consecutive_interruption_min"] == 0
    for name in ("loads_meta", "curtailment_by_load", "pump_run_by_day"):
        assert (tmp_path / "smoke" / f"{name}.csv").exists()


def test_directory_and_memory_paths_agree(tmp_path):
    run = run_scenario("scenarios/outage_2h.yaml", out_dir=tmp_path / "outage", write=True)
    in_memory = M.compute(run)
    from_disk = M.compute(tmp_path / "outage")
    assert list(from_disk) == list(in_memory)
    for key, value_ in in_memory.items():
        assert _same(value_, from_disk[key]) if _numeric(value_) else value_ == from_disk[key], key


def test_load_tables_are_deterministic(tmp_path):
    spec = "scenarios/outage_2h.yaml"
    first = run_scenario(spec, out_dir=tmp_path / "a", write=True)
    second = run_scenario(spec, out_dir=tmp_path / "b", write=True)
    for name in ("loads_meta", "curtailment_by_load", "pump_run_by_day"):
        assert (tmp_path / "a" / f"{name}.csv").read_bytes() == (tmp_path / "b" / f"{name}.csv").read_bytes()
    assert first.load_tables["pump_run_by_day"].equals(second.load_tables["pump_run_by_day"])


# ---------------------------------------------------------------------------- docs


def test_metrics_doc_is_up_to_date():
    doc = (ROOT / "docs" / "metrics.md").read_text(encoding="utf-8")
    assert M.render_markdown() == doc, "docs/metrics.md is out of date; run `make metrics-docs`"


def test_every_registry_entry_is_documented_in_the_page():
    doc = (ROOT / "docs" / "metrics.md").read_text(encoding="utf-8")
    for key in M.METRICS:
        assert f"`{key}`" in doc


# ---------------------------------------------------------------------------- network (#96)


def test_network_family_exact_on_toy_run():
    run = toy_run(
        8,
        reverse_flow_kw=[0.0, 10.0, 20.0, 0.0, 0.0, 5.0, 0.0, 0.0],
        v_proxy_max_pu=[1.0, 1.07, 1.0, 1.0, 1.0, 1.0, 1.0, np.nan],
        v_proxy_min_pu=[1.0, 1.0, 0.93, 1.0, 1.0, 1.0, 1.0, np.nan],
        binding_constraint=[
            "none",
            "reverse_flow",
            "reverse_flow",
            "thermal",
            "none",
            "ageing",
            "none",
            "none",
        ],
    )
    out = M.compute(run)
    assert out["reverse_flow_hours"] == pytest.approx(3 * 0.25)
    assert out["max_reverse_flow_kw"] == pytest.approx(20.0)
    # Step 1 is above 1.06 pu and step 2 below 0.94 pu; the NaN outage step is not a violation.
    assert out["voltage_violation_minutes"] == pytest.approx(2 * 15.0)
    assert out["binding_constraint_share_reverse_flow"] == pytest.approx(2 / 8)
    assert out["binding_constraint_share_thermal"] == pytest.approx(1 / 8)
    assert out["binding_constraint_share_ageing"] == pytest.approx(1 / 8)
    assert out["binding_constraint_share_voltage_high"] == 0.0
    assert out["binding_constraint_share_voltage_low"] == 0.0
    assert out["binding_constraint_share_none"] == pytest.approx(4 / 8)
    assert out["pv_curtailed_kwh"] == 0.0
    assert out["network_reason"] == "available"
    assert sum(out[f"binding_constraint_share_{x}"] for x in M.BINDING_LABELS) == pytest.approx(1.0)


def test_network_metrics_are_nan_with_reason_when_columns_are_missing():
    run = toy_run(8)
    run.timeseries = run.timeseries.drop(columns=["v_proxy_max_pu", "binding_constraint"])
    out = M.compute(run)
    assert math.isnan(out["reverse_flow_hours"]) and math.isnan(out["binding_constraint_share_none"])
    assert math.isnan(out["voltage_violation_minutes"])
    assert out["network_reason"].startswith("run lacks")
    assert out["pv_curtailed_kwh"] == 0.0


def test_reverse_flow_hours_match_reverse_flow_h_and_pv_self_consumption_is_unchanged():
    dt_p = [-5.0, 10.0, -1.0, 0.0, 3.0, 3.0, 3.0, 3.0]
    with_flow = toy_run(
        8, dt_p_kw=dt_p, pv_kw=[20.0] * 8, reverse_flow_kw=[5.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    )
    out = M.compute(with_flow)
    assert out["reverse_flow_hours"] == pytest.approx(out["reverse_flow_h"]) == pytest.approx(2 * 0.25)
    # The network columns do not feed pv_self_consumption_kwh, which depends on dt_p_kw and pv_kw only.
    without_flow = M.compute(toy_run(8, dt_p_kw=dt_p, pv_kw=[20.0] * 8))
    assert out["pv_self_consumption_kwh"] == pytest.approx(without_flow["pv_self_consumption_kwh"])


def test_metrics_registry_documents_every_network_key():
    network_keys = [k for k, m in M.METRICS.items() if m.family == "network"]
    assert {
        "reverse_flow_hours",
        "max_reverse_flow_kw",
        "voltage_violation_minutes",
        "pv_curtailed_kwh",
    } <= set(network_keys)
    assert {f"binding_constraint_share_{x}" for x in M.BINDING_LABELS} <= set(network_keys)
    assert "binding_constraint_share`: the runner" not in M.render_markdown()


# ---------------------------------------------------------------------------- DT load loss (losses_kwh)

PROFILE = "is1180_eel2_200kva"


def test_dt_load_loss_scales_with_k_squared():
    # P_LL,rated x sum(K^2) x 0.25 h over 8 steps; doubling the loading quadruples the load loss.
    p_ll_kw = value(CFG, f"thermal_profiles.{PROFILE}.p_ll_rated_w") / 1000.0
    half = M.losses(toy_run(dt_kva_pu=0.5))["losses_kwh"]
    full = M.losses(toy_run(dt_kva_pu=1.0))["losses_kwh"]
    assert full == pytest.approx(p_ll_kw * 8 * 0.25 * 1.0**2)
    assert half == pytest.approx(p_ll_kw * 8 * 0.25 * 0.5**2)
    assert full == pytest.approx(4.0 * half)


def test_identical_loading_gives_identical_load_loss():
    a = M.losses(toy_run(dt_kva_pu=0.7))["losses_kwh"]
    b = M.losses(toy_run(dt_kva_pu=0.7))["losses_kwh"]
    assert a == pytest.approx(b)


def test_dt_load_loss_nan_with_reason_when_rated_leaf_is_missing():
    import copy

    cfg = copy.deepcopy(CFG)
    del cfg["thermal_profiles"][PROFILE]["p_ll_rated_w"]
    run = toy_run()
    run.manifest["resolved_config"] = cfg
    out = M.losses(run)
    assert math.isnan(out["losses_kwh"])
    assert "p_ll_rated_w" in out["losses_reason"]


def test_rated_load_loss_is_consistent_with_pspcl_caps_and_ratio():
    # The rated load loss and no-load loss come from the same 670 W @0.5 pu and 2100 W @1.0 pu caps
    # that give r_loss_ratio; the derived pair must reproduce all three.
    p_ll = value(CFG, f"thermal_profiles.{PROFILE}.p_ll_rated_w")
    r = value(CFG, f"thermal_profiles.{PROFILE}.r_loss_ratio")
    p_nl = 2100.0 - p_ll
    assert p_nl + 0.25 * p_ll == pytest.approx(670.0, abs=0.5)
    assert p_ll / p_nl == pytest.approx(r, abs=0.01)


def test_dt_load_loss_nan_with_reason_on_non_finite_loading():
    for bad in (float("nan"), float("inf")):
        run = toy_run(dt_kva_pu=0.7)
        run.timeseries.loc[run.timeseries.index[0], "dt_kva_pu"] = bad
        out = M.losses(run)
        assert math.isnan(out["losses_kwh"])
        assert "non-finite" in out["losses_reason"]


def test_service_energy_separates_tariff_window_from_solar():
    ts = toy_frame(8, flex_kw=12.0, dt_p_kw=12.0)
    energy = M.service_energy(ts, CFG)
    assert energy["flex_kwh_solar_window_kwh"] == 12
    assert energy["pv_kwh"] == energy["direct_pv_kwh"] == energy["pv_charge_kwh"] == 0
    assert "renewable_aligned_kwh" not in energy
    ts = toy_frame(4, pv_kw=10.0, dt_p_kw=2.0)
    assert M.service_energy(ts, CFG)["direct_pv_kwh"] == 10


def test_service_energy_measures_export_curtailment_and_storage_residuals():
    import copy

    cfg = copy.deepcopy(CFG)
    cfg["bess"]["energy_kwh"]["value"] = 100
    # Gross load 4, 4, 4 and 2 kW, with the last step islanded.
    ts = toy_frame(
        4,
        pv_kw=[10, 5, 0, 0],
        dt_p_kw=[-4, 2, 2, 0],
        bess_p_kw=[-2, -3, 2, 2],
        supply_available=[True, True, True, False],
    )
    ts["pv_potential_kw"] = [10, 5, 0, 8]
    ts["bess_soc"] = 0.9 + np.cumsum([2 * 0.95, 3 * 0.95, -2 / 0.95, -2 / 0.95]) * 0.25 / 100
    energy = M.service_energy(ts, cfg)
    assert energy["pv_kwh"] == 3.75
    assert energy["pv_curtailed_kwh"] == 2
    assert energy["direct_pv_kwh"] == 2
    assert energy["pv_charge_kwh"] == 0.75
    assert energy["grid_charge_kwh"] == 0.5
    assert energy["export_kwh"] == energy["pv_export_kwh"] == 1
    assert energy["import_kwh"] == energy["discharge_kwh"] == 1
    assert energy["storage_loss_kwh"] == pytest.approx(1.25 * 0.05 + 1 / 0.95 - 1)
    assert energy["max_residual_kwh"] < 1e-6
    ts.loc[ts.index[1], "bess_soc"] += 0.01  # cancels over the run, fails within a step
    with pytest.raises(ValueError, match="residual"):
        M.service_energy(ts, cfg)


def test_zero_kwp_runner_does_not_credit_daytime_pumping_as_pv():
    spec = {
        "days": {"synthetic": {"tmax": 44, "tmin": 30, "n": 1}},
        "import_limit_kva": None,
        "overrides": {
            "pv.aggregate_kwp": 0,
            "ev_yard.vehicles": 0,
            "pumps.bau_windows": "09:00-13:00,12:00-16:00",
        },
        "events": {"overrides": {"disable": ["outages", "comms", "meter", "timeouts"]}},
    }
    result = run_scenario(spec, write=False)
    energy = M.service_energy(result.timeseries, result.manifest["resolved_config"])
    assert result.load_tables["pump_run_by_day"].run_h.sum() > 0
    assert energy["flex_kwh_solar_window_kwh"] > 0
    assert energy["pv_kwh"] == energy["direct_pv_kwh"] == energy["pv_charge_kwh"] == 0
    assert energy["max_residual_kwh"] < 1e-6


def test_service_energy_detects_mismatch_with_measured_load():
    ts = toy_frame(4, pv_kw=10, dt_p_kw=2)
    ts["served_load_kw"] = [12, 12, 11, 13]
    with pytest.raises(ValueError, match="residual"):
        M.service_energy(ts, CFG)
