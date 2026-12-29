"""Regression and tamper checks for the paired reserve study."""

import copy

import numpy as np
import pytest

from dtg.experiments.reserve_study import (
    POLICIES,
    check_pairs,
    evaluate,
    hide_future,
    worlds,
)
from dtg.simulator.run import ScenarioRun


def test_holdout_worlds_are_reproducible_and_vary_actual_outage_windows():
    specs = worlds()
    assert specs == worlds()
    selected = [s for s in specs if s["family"] != "anchor"]
    assert len({s["seed"] for s in selected}) == len(selected) == 48
    assert len({str(s["events"]) for s in selected}) >= 24
    assert len({s["name"] for s in specs}) == len(specs)


def test_hide_future_removes_true_supply_pv_load_and_unconnected_ev_sessions():
    spec = next(s for s in worlds() if s["name"] == "outage_6h_30kwh_busbar")
    run = ScenarioRun(spec)
    ctx = run.begin_step(0)
    private = hide_future(ctx)
    assert not private.supply and private.signals.supply_available[1:].all()
    assert not private.signals.supply_available[0]
    assert not ctx.signals.supply_available[1]  # no mutation of the scoring path
    assert np.all(private.signals.pv_fc_kw == ctx.pv_kw)
    assert np.all(private.forecast.p90 == ctx.obs.dt_kva)
    assert all(f.load_class != "ev_charger" for f in private.present.values())


@pytest.fixture(scope="module")
def rows():
    spec = next(s for s in worlds() if s["name"] == "outage_6h_30kwh_busbar")
    return [evaluate((spec, policy)) for policy in POLICIES]


def test_causal_policies_reach_the_headline_battery_bound_without_shedding_comfort(rows):
    check_pairs(rows, [rows[0]["world"]])
    for row in rows:
        if row["policy"] in {"reserve_only", "reserve_tariff", "reserve_flex"}:
            assert row["essential_eens_kwh"] == pytest.approx(56.66947970414)
            assert row["curtailed_kwh"] == 0
        if row["policy"] == "reserve_flex":
            assert row["ev_completion_pct"] == 82.5
            assert row["ev_truncated_sessions"] == 20
            assert 0 < row["ev_truncated_delivered_kwh"] < row["ev_truncated_requested_kwh"]
            assert row["pump_shortfall_h"] == 0
            assert row["minutes_over_normal_criterion_min"] == 0


@pytest.mark.parametrize("bad", ["missing", "duplicate", "mismatch", "nan", "impossible", "unattained"])
def test_incomplete_or_unphysical_pairs_cannot_enter_a_report(rows, bad):
    data = copy.deepcopy(rows)
    if bad == "missing":
        data.pop()
    elif bad == "duplicate":
        data.append(data[0])
    elif bad == "mismatch":
        data[0]["inputs_sha256"] = "a" * 64
    elif bad == "nan":
        data[0]["peak_kva"] = float("nan")
    elif bad == "impossible":
        data[0]["essential_eens_kwh"] = 0.0
    elif bad == "unattained":
        next(r for r in data if r["policy"] == "reserve_only")["essential_eens_kwh"] += 2
    with pytest.raises(ValueError):
        check_pairs(data, [rows[0]["world"]])


def test_legacy_replay_protects_critical_and_flexible_service_within_normal_limits():
    spec = next(s for s in worlds() if s["name"] == "legacy_dt")
    row = evaluate((spec, "reserve_flex"))
    assert row["max_hot_spot_c"] < 120
    assert row["minutes_over_normal_criterion_min"] == 0
    assert row["essential_eens_kwh"] == row["curtailed_kwh"] == 0
    assert row["pump_shortfall_h"] == row["pump_excess_h"] == 0
    assert row["ev_eligible_sessions_n"] == 40
    assert row["ev_completion_pct"] == 100
