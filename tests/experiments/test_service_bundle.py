"""Recompute the published decision from the immutable evidence, without running the simulator."""

import hashlib
import json

import pandas as pd
import pytest

from dtg.config import repo_root
from dtg.dashboard.build import build_water_dashboard
from dtg.experiments.service_study import pick_arms, score, solar_contrast

ROOT = repo_root()
BUNDLE = ROOT / "results/service_v1"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def test_frozen_winners_and_integrity():
    lock = ROOT / "config/service_lock.json"
    development = BUNDLE / "development"
    assert digest(lock) == digest(development / "selection.json")
    assert pick_arms(pd.read_csv(development / "pairs.csv")) == ("C", "D")
    for folder, count in ((development, 520), (BUNDLE, 1040)):
        meta = read(folder / "manifest.json")
        assert meta["synthetic"] and not meta["git_dirty"]
        assert meta["inputs"] == read(lock)["inputs"]
        assert meta["selection_sha256"] == digest(lock)
        assert (meta["rival"], meta["candidate"]) == ("C", "D")
        assert meta["policy_weeks"] == count == len(pd.read_csv(folder / "pairs.csv"))
        for name, expected in meta["outputs"].items():
            assert digest(folder / name) == expected


def test_recompute_decision():
    df = pd.read_csv(BUNDLE / "pairs.csv")
    assert set(df.week) == set(range(1, 14))
    assert set(df.status) == {"ok"}
    assert set(df.windows) == {56}
    assert set(df.profile) == {"short", "buffered"}
    assert set(df.allowance) == {"0.8", "0.9", "1.0", "unlimited"}
    assert set(df.solar) == {"actual", "zero", "smooth"}
    for (_, _, _, solar), g in df.groupby(["week", "profile", "allowance", "solar"]):
        arms = {"A", "B", "C", "D", "E", "E_model"} if solar == "actual" else {"C", "D"}
        assert len(g) == len(arms) and set(g.controller) == arms
        assert g.inputs_sha256.nunique() == 1
    for solar, g in df.groupby("solar"):
        assert score(g, "C", "D") == read(BUNDLE / "scores.json")[solar]
    assert solar_contrast(df, "C", "D") == read(BUNDLE / "solar_contrast.json")
    assert build_water_dashboard(BUNDLE) == (BUNDLE / "water-replay.html").read_text()


def test_payer_inputs_and_ledger():
    payer = BUNDLE / "payer"
    meta = read(payer / "manifest.json")
    assert not meta["git_dirty"]
    assert meta["inputs_sha256"]["pairs.csv"] == digest(BUNDLE / "pairs.csv")
    svc = pd.read_csv(payer / "service.csv")
    assert svc.loc[svc.additional_windows <= 0, "partial_gap_inr_per_gain"].isna().all()
    for row in svc.itertuples():
        assert row.funder_gap_inr == pytest.approx(
            row.incremental_cost_inr - row.loss_credit_inr - row.transferred_inr
        )


def test_pitch_counts_and_secondary_timer_comparison():
    x = pd.read_csv(BUNDLE / "pairs.csv")
    actual = x[x.solar.eq("actual")]
    assert actual.groupby("controller").misses.sum().to_dict() == {
        "A": 2673,
        "B": 540,
        "C": 69,
        "D": 68,
        "E": 68,
        "E_model": 68,
    }
    assert actual.controlled_breach_steps.sum() == 0
    assert set(actual.groupby("controller").fixed_infeasible_steps.sum()) == {5972}
    assert (x.loc[x.solar == "zero", ["pv_kwh", "direct_pv_kwh", "pv_charge_kwh"]] == 0).all().all()
    primary = score(actual, "C", "D")
    assert primary["terminal_failures"] == [44, 61] and not primary["passed"]
    secondary = score(actual, "B", "C")
    assert secondary["terminal_failures"] == [32, 44] and not secondary["passed"]
    assert secondary["ci_pp"] == pytest.approx([7.09135, 9.27198], abs=0.00001)
    costs = actual.groupby("controller").pump_cost_inr.sum() / 8
    assert costs.B - costs.C == pytest.approx(752.61, abs=0.005)
    storage = pd.read_csv(BUNDLE / "payer/storage_replay.csv").set_index("policy")
    assert storage.world_sha256.nunique() == 1
    assert storage.loc["reserve_only", "avoided_vs_no_bess_kwh"] == pytest.approx(72.675)
    assert storage.loc["reserve_flex", "avoided_vs_max_recharge_kwh"] == 0
    for arm in ("reserve_only", "reserve_flex"):
        assert storage.loc[arm, "initial_kwh"] == storage.loc[arm, "final_kwh"]


def test_rehearsal_day_spends_all_opening_stock():
    rows = [json.loads(line) for line in (BUNDLE / "decision_log.jsonl").read_text().splitlines()]
    for arm in ("C", "D"):
        trace = [r for r in rows if r["controller"] == arm]
        assert trace[0]["timestamp"].startswith("2025-04-01")
        assert sum(trace[0]["stock_start"]) == 8
        for day, pumped in enumerate((8, 16)):
            ticks = trace[96 * day : 96 * (day + 1)]
            assert sum(len(t["due"]) for t in ticks) == 8
            assert sum(sum(t["short_h"]) for t in ticks) == 0
            assert sum(len(t["on"]) for t in ticks) / 4 == pumped
            assert sum(ticks[-1]["stock_end"]) == 0
