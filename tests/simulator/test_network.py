"""LV feeder proxy (#96): drop formula, feeder allocation, normalised slacks, binding labels, crafted day.

All numbers are hand-checkable. The crafted day runs the real plant with no control, a 400 kWp PV override
and a tight reverse-flow cap, so the reverse-flow label must appear exactly where export exceeds the cap.
"""

from __future__ import annotations

import copy
import math

import pandas as pd
import pytest

from dtg.config import load_assumptions, value
from dtg.schema import STEP, TZ
from dtg.simulator import network as N
from dtg.simulator.run import run_scenario
from dtg.thermal.model import ThermalParams, steady_state

CFG = load_assumptions()


def _model(**overrides) -> N.VoltageModel:
    cfg = copy.deepcopy(CFG)
    for path, val in overrides.items():
        node = cfg
        parts = path.split(".")
        for part in parts[:-1]:
            node = node[part]
        node[parts[-1]]["value"] = val
    return N.VoltageModel.from_config(cfg)


def test_voltage_model_reads_documented_parameters():
    model = _model()
    assert model.v_ll == 433 and model.source_pu == 1.0
    assert model.v_max == pytest.approx(1.06) and model.v_min == pytest.approx(0.94)
    length = value(CFG, "network.voltage.feeder_length_km_f1")
    assert model.r_ohm["F1"] == pytest.approx(value(CFG, "network.voltage.r_ohm_per_km") * length)
    assert model.x_ohm["F1"] == pytest.approx(value(CFG, "network.voltage.x_ohm_per_km") * length)
    assert model.kappa == pytest.approx(433**2 / 1000)


def test_drop_formula_is_r_p_plus_x_q_over_v_squared():
    model = _model()
    # 100 kW import and 40 kvar on F1: dV = (R * 100000 + X * 40000) / 433^2 in pu
    expected = (model.r_ohm["F1"] * 100.0 + model.x_ohm["F1"] * 40.0) / model.kappa
    assert model.drop_pu("F1", 100.0, 40.0) == pytest.approx(expected)
    assert model.voltage_pu("F1", 100.0, 40.0) == pytest.approx(1.0 - expected)


def test_export_raises_voltage_and_import_lowers_it():
    model = _model()
    assert model.voltage_pu("F3", -60.0, 0.0) > 1.0
    assert model.voltage_pu("F3", 60.0, 0.0) < 1.0
    assert model.voltage_pu("F3", 0.0, 0.0) == pytest.approx(1.0)


def test_pv_split_sums_to_one_and_f2_gets_the_rest():
    shares = N.feeder_pv_shares(CFG)
    assert shares == {"F1": 0.5, "F2": 0.0, "F3": 0.5}
    assert sum(shares.values()) == pytest.approx(1.0)


def test_feeder_flows_sum_to_net_import_and_respect_bess_share():
    feeder_of = pd.Series({"A": "F1", "B": "F2", "C": "F3", "D": "F3"})
    p = pd.Series({"A": 40.0, "B": 10.0, "C": 25.0, "D": 15.0})
    q = pd.Series({"A": 10.0, "B": 0.0, "C": 5.0, "D": 5.0})
    pv_share = {"F1": 0.5, "F2": 0.0, "F3": 0.5}
    bess_share = pd.Series({"F1": 0.0, "F2": 0.0, "F3": 1.0})  # critical-bus battery on F3
    flows = N.feeder_flows(p, q, feeder_of, pv_kw=30.0, pv_share=pv_share, bess_kw=8.0, bess_share=bess_share)
    assert flows["F1"] == (pytest.approx(40.0 - 15.0), pytest.approx(10.0))
    assert flows["F2"] == (pytest.approx(10.0), pytest.approx(0.0))
    assert flows["F3"] == (pytest.approx(40.0 - 15.0 - 8.0), pytest.approx(10.0))
    total_p = sum(v[0] for v in flows.values())
    total_q = sum(v[1] for v in flows.values())
    assert total_p == pytest.approx(p.sum() - 8.0 - 30.0)
    assert total_q == pytest.approx(q.sum())


def test_bess_shares_follow_topology():
    loads = pd.DataFrame(
        {"F1": [0.6], "F2": [0.1], "F3": [0.3]}, index=pd.DatetimeIndex([pd.Timestamp("2025-05-15", tz=TZ)])
    )
    critical = N.bess_feeder_shares("critical_bus", loads)
    assert critical.iloc[0].tolist() == [0.0, 0.0, 1.0]
    busbar = N.bess_feeder_shares("lv_busbar", loads)
    assert busbar.iloc[0].tolist() == pytest.approx([0.6, 0.1, 0.3])


def test_load_shares_from_bau_loads_are_normalised_and_cover_the_index():
    class _Loads:
        meta = pd.DataFrame({"id": ["A", "B", "C"], "feeder": ["F1", "F2", "F3"]})
        p_kw = pd.DataFrame(
            {"A": [30.0, 0.0], "B": [10.0, 0.0], "C": [60.0, 0.0]},
            index=pd.date_range("2025-05-15 12:00", periods=2, freq=STEP, tz=TZ),
        )

    index = pd.date_range("2025-05-15 12:00", periods=3, freq=STEP, tz=TZ)
    shares = N.load_feeder_shares(_Loads(), index)
    assert shares.iloc[0].tolist() == pytest.approx([0.3, 0.1, 0.6])
    # Steps with no load fall back to equal shares; steps beyond the loads take the nearest known share.
    assert shares.iloc[1].tolist() == pytest.approx([1 / 3, 1 / 3, 1 / 3])
    assert shares.iloc[2].sum() == pytest.approx(1.0)


def test_kva_at_hot_spot_inverts_the_steady_state_model():
    params = ThermalParams.from_config(CFG)
    kva = N.kva_at_hot_spot(120.0, 40.0, params)
    assert steady_state(kva, 40.0, params).hot_spot_c == pytest.approx(120.0, abs=1e-3)
    assert N.kva_at_hot_spot(98.0, 44.0, params) < N.kva_at_hot_spot(98.0, 30.0, params)
    assert N.kva_at_hot_spot(120.0, 40.0, params) > N.kva_at_hot_spot(98.0, 40.0, params)
    assert N.ageing_reference_c(params) == 98.0


def test_normalised_slacks_are_fractions_of_the_allowed_margin():
    model = _model()
    slacks = N.normalised_slacks(
        kva=150.0,
        p_kw=-20.0,
        thermal_kva=200.0,
        ageing_kva=180.0,
        v_high=1.03,
        v_low=0.97,
        rated_kva=200.0,
        reverse_flow_k=1.0,
        model=model,
    )
    assert slacks["thermal"] == pytest.approx(0.25)
    assert slacks["ageing"] == pytest.approx(30.0 / 180.0)
    assert slacks["reverse_flow"] == pytest.approx((200.0 - 20.0) / 200.0)
    assert slacks["voltage_high"] == pytest.approx((1.06 - 1.03) / 0.06)
    assert slacks["voltage_low"] == pytest.approx((0.97 - 0.94) / 0.06)


def test_violations_give_negative_slack_and_nan_inputs_are_skipped():
    model = _model()
    slacks = N.normalised_slacks(
        kva=250.0,
        p_kw=-300.0,
        thermal_kva=200.0,
        ageing_kva=math.nan,
        v_high=math.nan,
        v_low=0.92,
        rated_kva=200.0,
        reverse_flow_k=1.0,
        model=model,
    )
    assert slacks["thermal"] < 0 and slacks["reverse_flow"] < 0 and slacks["voltage_low"] < 0
    assert "ageing" not in slacks and "voltage_high" not in slacks


def test_binding_label_is_the_smallest_slack_below_tolerance_else_none():
    assert N.binding_label({"thermal": 0.5, "ageing": 0.03, "reverse_flow": 0.9}, 0.05) == "ageing"
    assert N.binding_label({"thermal": 0.5, "ageing": 0.2}, 0.05) == "none"
    assert N.binding_label({"voltage_low": -0.1, "thermal": 0.0}, 0.05) == "voltage_low"
    assert N.binding_label({}, 0.05) == "none"
    assert set(N.BINDING_LABELS) == {
        "thermal",
        "ageing",
        "reverse_flow",
        "voltage_high",
        "voltage_low",
        "none",
    }


def test_crafted_high_pv_day_labels_reverse_flow_exactly_where_export_exceeds_the_cap():
    spec = {
        "name": "crafted_reverse_flow",
        "variant": "DT-REF",
        "seed": 20261207,
        "days": {"synthetic": {"tmax": 44, "tmin": 30, "n": 1}},
        "controller": {"name": "no_control", "params": {}},
        "forecaster": {"name": "oracle"},
        "bess_kwh": 0,
        "overrides": {"pv.aggregate_kwp": 400, "dispatch.reverse_flow_k": 0.25},
        "events": {"overrides": {"disable": ["outages", "comms", "meter", "timeouts"]}},
    }
    result = run_scenario(spec, write=False)
    ts = result.timeseries
    cap = 0.25 * float(value(CFG, "transformer.rating_kva"))
    exporting = ts.dt_p_kw < -1e-9
    assert exporting.any(), "a 400 kWp day must export at midday"
    assert (ts.reverse_flow_kw.clip(lower=0) == -ts.dt_p_kw.clip(upper=0)).all()
    over_cap = ts.reverse_flow_kw > cap
    assert over_cap.any(), "the crafted cap must be exceeded at midday"
    assert (ts.binding_constraint[over_cap] == "reverse_flow").all()
    # reverse_flow is labelled only when the margin is below tolerance: export above 95 % of the cap.
    near_cap = ts.reverse_flow_kw > 0.95 * cap
    assert (
        ts.binding_constraint[ts.binding_constraint == "reverse_flow"].index.isin(ts.index[near_cap])
    ).all()
    assert set(ts.binding_constraint) <= set(N.BINDING_LABELS)
    # Steps with no export near the cap and low loading have no binding constraint.
    calm = (ts.reverse_flow_kw < 0.9 * cap) & (ts.dt_kva_pu < 0.5)
    assert calm.any() and (ts.binding_constraint[calm] == "none").all()
    assert (ts.binding_constraint == "ageing").any()
    assert ts.v_proxy_max_pu.between(0.9, 1.1).all() and ts.v_proxy_min_pu.between(0.9, 1.1).all()
    assert (ts.v_proxy_max_pu >= ts.v_proxy_min_pu).all()


def test_outage_steps_have_no_feeder_values_and_no_binding():
    spec = {
        "name": "crafted_outage",
        "variant": "DT-REF",
        "seed": 20261207,
        "days": {"synthetic": {"tmax": 40, "tmin": 28, "n": 1}},
        "controller": {"name": "no_control", "params": {}},
        "forecaster": {"name": "oracle"},
        "bess_kwh": 0,
        "events": {"overrides": {"outages": [["2025-05-15 12:00", "2025-05-15 13:00"]]}},
    }
    ts = run_scenario(spec, write=False).timeseries
    off = ~ts.supply_available.astype(bool)
    assert off.any()
    assert ts.v_proxy_max_pu[off].isna().all() and ts.v_proxy_min_pu[off].isna().all()
    assert (ts.binding_constraint[off] == "none").all()
    assert (ts.reverse_flow_kw[off] == 0).all()
