import numpy as np
import pandas as pd
import pytest

from dtg.dispatch.water_policy import request_order
from dtg.experiments.service_study import score, smooth_pv
from dtg.simulator.water import WaterState, service_config


def test_timer_stops_and_carries():
    w = WaterState(6, service_config())
    assert request_order("B", 35, w, 4, []) == []
    assert request_order("B", 36, w, 4, []) == [0, 1, 2, 3]
    w.runtime[2] = 4
    assert 2 not in request_order("B", 36, w, 4, [])
    assert request_order("B", 88, w, 4, []) == []


def test_quarterly_mass():
    a = np.arange(192, dtype=float)
    out = smooth_pv(a)
    np.testing.assert_allclose(out.reshape(2, 96).sum(1), a.reshape(2, 96).sum(1))


def test_time_and_delivery_order():
    w = WaterState(2, service_config())
    assert not request_order("C", 29, w, 4, [])
    assert request_order("C", 30, w, 4, []) == [0]
    w.stock = [0.0] * 4
    assert request_order("C", 21, w, 4, [])[0] == 0


def test_pair_guard_and_bootstrap():
    rows = [
        dict(
            week=i,
            profile="short",
            allowance="1",
            solar="actual",
            controller=p,
            windows=100,
            misses=0,
            inputs_sha256=str(i),
            status="ok",
            worst_lane_misses=0,
            unmet_h=0,
            end_deficit_h=0,
            controlled_breach_steps=0,
        )
        for i in range(7)
        for p in ("C", "E")
    ]
    d = pd.DataFrame(rows)
    s = score(d, "C", "E")
    assert s["ci_pp"] == [0.0, 0.0] and s["relative_pct"] is None and not s["passed"]
    d.loc[d.controller == "C", "misses"] = 5
    assert score(d.sample(frac=1), "C", "E")["passed"]
    d.loc[0, "inputs_sha256"] = "wrong"
    with pytest.raises(ValueError):
        score(d, "C", "E")


def test_terminal_deficit_fails_even_if_cheap_arm_drains_more():
    df = pd.DataFrame(
        [
            dict(
                week=i,
                profile="short",
                allowance="1",
                solar="actual",
                controller=p,
                windows=100,
                misses=6 if p == "C" else 0,
                inputs_sha256=str(i),
                status="ok",
                worst_lane_misses=0,
                unmet_h=0,
                end_deficit_h=2 if p == "C" else 1,
                controlled_breach_steps=0,
            )
            for i in range(7)
            for p in ("C", "E")
        ]
    )
    assert not score(df, "C", "E")["checks"]["terminal"]


def test_metered_variants_share_current_cap():
    state = WaterState(2, service_config())
    state.stock = [0.0] * 4
    for arm in ("D", "E", "E_model"):
        assert len(request_order(arm, 26, state, 1, [0] * 61)) <= 1


def test_no_future_leakage_veto_and_accounting():
    from dataclasses import replace

    from dtg.experiments.service_study import issued_load, make_week, replay

    w = make_week(2024, 1)
    changed = replace(w, p=w.p.copy(), pv=w.pv.copy(), grid=w.grid.copy())
    changed.p[64:] = 400
    changed.pv[64:] = 0
    changed.grid[64:] = False
    logs = []
    for case in (w, changed):
        trace = []
        replay(case, 1, "short", 0.8, "actual", "E", service_config(), issued_load(case), trace=trace)
        logs.append([r["requested"] for r in trace[:64]])
    assert logs[0] == logs[1] and any(logs[0])
    trace = []
    d = replay(
        w,
        1,
        "short",
        0.8,
        "zero",
        "B",
        service_config(),
        issued_load(w),
        trace=trace,
        veto=frozenset({(36, 0)}),
    )
    assert 0 not in trace[36]["on"] and 0 in trace[36]["vetoed"]
    assert d["windows"] == 56 and d["controlled_breach_steps"] == 0
    assert d["direct_pv_kwh"] == d["pv_kwh"] == 0
    assert d["pump_clock_window_kwh"] > 0


def test_fast_path_matches_scenario_run():
    from dtg.dispatch.assets import Tier
    from dtg.dispatch.types import Action, ActionKind, Plan, WhyRecord
    from dtg.experiments.lean_core import TIERS
    from dtg.experiments.service_study import issued_load, make_week, replay
    from dtg.simulator.run import ScenarioRun

    w = make_week(2024, 1)
    trace = []
    replay(w, 1, "short", 0.8, "actual", "B", service_config(), issued_load(w), trace=trace)
    spec = dict(
        name="water_service",
        days={"start": "2024-04-01", "end": "2024-04-08"},
        seed=w.seed,
        overrides=dict(TIERS[-1].overrides),
        bess_kwh=0,
        events={"overrides": {"outage_profile": "scaled_rural", "disable": ["comms", "meter", "timeouts"]}},
        water_profile="short",
        import_limit_kva=0.8 * w.params.rated_kva,
    )
    run = ScenarioRun(spec, external_control=True, headroom=False)
    for t, row in enumerate(trace[:96]):
        ctx = run.begin_step(t)
        actions = [
            Action(
                ctx.t,
                k,
                ActionKind.SHIFT,
                3.7 if i in row["requested"] else 0,
                WhyRecord(k, Tier.T3, "test", 0, None, 0, 0, None),
            )
            for i, k in enumerate(run.pump_ids)
        ]
        record = run.apply(ctx, Plan(ctx.t, actions, [], "rule_based", 0.0))
        assert record.kva == pytest.approx(row["kva"]), t
        assert run.water.stock == row["stock_end"], t


def test_blank_grid_does_not_create_service_or_reveal_future():
    from dataclasses import replace

    from dtg.experiments.service_study import issued_load, make_week, replay

    w = make_week(2024, 2)
    dark = replace(w, grid=np.zeros_like(w.grid, dtype=bool))
    fc = issued_load(dark)
    assert (fc == w.params.rated_kva * 0.75).all()
    for arm in ("E", "A", "B", "D", "C"):
        d = replay(dark, 2, "short", 0.8, "actual", arm, service_config(), fc)
        assert (d["misses"], d["end_deficit_h"], d["pumped_h"]) == (52, 8, 0)


def test_same_solar_advantage_does_not_prove_mechanism():
    from dtg.experiments.service_study import solar_contrast

    rows = pd.DataFrame(
        [
            dict(
                week=i, profile="short", allowance=1, solar=pv, controller=a, windows=56, misses=int(a == "C")
            )
            for i in range(4)
            for pv in ("actual", "smooth")
            for a in ("C", "D")
        ]
    )
    assert solar_contrast(rows, "C", "D")["ci_pp"] == [0, 0]
    rows.loc[rows.solar == "smooth", "misses"] = 0
    assert solar_contrast(rows, "C", "D")["ci_pp"][0] > 0
    with pytest.raises(ValueError):
        solar_contrast(rows.iloc[:-1], "C", "D")
