"""Fast checks of the controlled solar design and the 20 saved runs, without solving again."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("review_solar", ROOT / "scripts" / "review_solar.py")
solar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(solar)


def test_smoothing_preserves_daily_energy_support_and_clips_at_rating():
    pv = pd.Series(np.r_[np.zeros(22), np.full(32, 50.0), [1.0] * 9, np.zeros(33)])
    smooth = solar.smooth_pv(pv, 50)
    assert smooth.sum() == pytest.approx(pv.sum(), abs=1e-9)
    assert smooth.max() == 50 and smooth.min() >= 0
    assert (smooth[pv == 0] == 0).all()
    assert 0 < smooth.diff().abs().max() < pv.diff().abs().max()
    assert solar.smooth_pv(pv * 0, 50).sum() == 0
    with pytest.raises(ValueError):
        solar.smooth_pv(pv, 49)


def test_future_outage_and_wrong_current_state_are_rejected():
    signals = SimpleNamespace(supply_available=[False, True, True])
    ctx = SimpleNamespace(supply=False, signals=signals, t="17:30")
    solar.check_supply(ctx)
    for bad in ([False, True, False], [True, True, True]):
        signals.supply_available = bad
        with pytest.raises(ValueError):
            solar.check_supply(ctx)


def test_current_only_masks_horizon_and_unconnected_requests():
    run = solar.TracedRun(solar.CLOUD, hide_future_outages=True)
    ctx = solar.current_only(run, run.begin_step(24), None)
    assert np.all(ctx.signals.pv_fc_kw == ctx.pv_kw)
    assert np.all(ctx.forecast.p90 == ctx.obs.dt_kva)
    assert np.all(ctx.ambient_fc_c == ctx.obs.ambient_c)
    assert np.isnan(ctx.headroom_kva).all()
    state = run.controller.plant.device_states(ctx.t)
    assert all(v["present"] for v in state["ev"].values())
    assert set(ctx.obs.endpoint_online) == set(ctx.present)
    assert {k for k, f in ctx.present.items() if f.load_class == "ev_charger"} == set(state["ev"])
    assert len(state["ev"]) < len(run.plant.device_states(ctx.t)["ev"])


def test_contrast_direction_and_duplicate_guard():
    rows = [
        dict(grid_case=g, pv_case=p, controller=c, pump_shortfall_h=h)
        for g in solar.GRIDS
        for p, pair in (("variable", [7, 2]), ("smooth", [6, 5]))
        for c, h in zip(solar.PAIR, pair, strict=True)
    ]
    assert solar.effect(rows) == {"outage": 4, "grid_on": 4}
    with pytest.raises(ValueError):
        solar.effect(rows[:-1] + [rows[0]])


def test_saved_review_has_reconciled_raw_and_controlled_cells():
    solar.verify()
    summary = solar.read(solar.REVIEW / "summary.json")
    assert summary["effect_h"] == {"outage": 0, "grid_on": 0}
    assert all(r["pump_shortfall_h"] == 0 for r in summary["paired"])
    assert all(r["ev_unmet_kwh"] is None for r in summary["paired"] + summary["original"])
    assert sum(r["fallback_n"] for r in summary["original"]) == 0


def test_clock_window_energy_cannot_substitute_for_pv_use():
    summary = solar.read(solar.REVIEW / "summary.json")
    traces = solar.read(solar.REVIEW / "traces.json")
    row = summary["paired"][0]
    row["pv_self_consumption_kwh"] = row["flex_kwh_solar_window_kwh"]
    with pytest.raises(ValueError, match="local PV"):
        solar.check_bundle(summary, traces)
