"""Lean Peri-Urban Core tier (#181): tier overrides, counts, costs, benefits, net, report and runner cells.

Uses the real register (config/assumptions.yaml) for cost leaves and toy frames for benefits. The report
test runs ``scripts/lean_core_report.py`` in a temporary directory; the runner is loaded and its cell list
built, but no cell is run (the simulator is not run by tests).
"""

from __future__ import annotations

import importlib.util
import json
import math
import shutil

import pandas as pd
import pytest

from dtg.config import load_assumptions, repo_root, value
from dtg.experiments import economics as E
from dtg.experiments import lean_core as L
from dtg.experiments import metrics as M


@pytest.fixture(scope="module")
def cfg() -> dict:
    return load_assumptions()


@pytest.fixture(scope="module")
def assumptions(cfg) -> dict[str, E.Assumption]:
    return E.assumptions_from_config(cfg)


def _load_script(name: str):
    path = repo_root() / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tier(key: str) -> L.Tier:
    return L.tier_by_key(key)


# ---------------------------------------------------------------------------
# 1. Tier overrides and order
# ---------------------------------------------------------------------------


def test_tier_keys_and_order():
    assert L.TIER_KEYS == ("full_core", "lean_core_yard", "lean_core_pumps")
    assert [t.key for t in L.TIERS] == list(L.TIER_KEYS)


def test_lean_tiers_zero_all_opt_in_shares_and_pumps_also_zero_yard():
    full = _tier("full_core")
    yard = _tier("lean_core_yard")
    pumps = _tier("lean_core_pumps")
    assert dict(full.overrides) == {}
    for tier in (yard, pumps):
        for key in L.OPT_IN_SHARE_KEYS:
            assert tier.overrides[key] == 0
    assert "ev_yard.vehicles" not in yard.overrides
    assert pumps.overrides["ev_yard.vehicles"] == 0
    assert not yard.household_relays and not pumps.household_relays
    assert yard.ev_yard and not pumps.ev_yard


def test_tier_by_key_rejects_unknown():
    with pytest.raises(KeyError):
        L.tier_by_key("nope")


# ---------------------------------------------------------------------------
# 2. Counts
# ---------------------------------------------------------------------------


def test_tier_counts(cfg):
    full = L.tier_counts(_tier("full_core"), cfg, 54)
    yard = L.tier_counts(_tier("lean_core_yard"), cfg, 54)
    pumps = L.tier_counts(_tier("lean_core_pumps"), cfg, 54)
    assert full == {
        "n_opt_in_relays": 54,
        "n_pump_starters": int(value(cfg, "pumps.count")),
        "n_evse": int(value(cfg, "ev_yard.vehicles")),
    }
    assert yard["n_opt_in_relays"] == 0 and yard["n_evse"] == full["n_evse"]
    assert pumps["n_opt_in_relays"] == 0 and pumps["n_evse"] == 0
    assert pumps["n_pump_starters"] == full["n_pump_starters"] == int(value(cfg, "pumps.count"))


def test_tier_counts_rejects_negative_relays(cfg):
    with pytest.raises(ValueError):
        L.tier_counts(_tier("full_core"), cfg, -1)


# ---------------------------------------------------------------------------
# 3. Cost
# ---------------------------------------------------------------------------


def test_pumps_only_capex_is_gateway_plus_pump_relays(cfg, assumptions):
    pumps = _tier("lean_core_pumps")
    cost = L.tier_cost(assumptions, L.tier_counts(pumps, cfg, 54))
    gateway = assumptions["economics.capex.edge_gateway_inr"].point
    relay = assumptions["economics.capex.smart_relay_inr"].point
    assert cost.capex_inr.point == pytest.approx(gateway + int(value(cfg, "pumps.count")) * relay)
    full = L.tier_cost(assumptions, L.tier_counts(_tier("full_core"), cfg, 54))
    assert cost.capex_inr.point < full.capex_inr.point
    assert cost.annual_inr.point < full.annual_inr.point


def test_in_home_hardware_is_zero_for_lean_and_full_relays_for_full(assumptions):
    relay = assumptions["economics.capex.smart_relay_inr"].point
    assert L.in_home_hardware_capex(assumptions, 0).point == 0.0
    assert L.in_home_hardware_capex(assumptions, 54).point == pytest.approx(54 * relay)
    with pytest.raises(ValueError):
        L.in_home_hardware_capex(assumptions, -1)


# ---------------------------------------------------------------------------
# 4. Households and per-household spend
# ---------------------------------------------------------------------------


def test_connected_households_is_sum_of_three_classes(cfg):
    expected = sum(int(value(cfg, key)) for key in L.HOUSEHOLD_COUNT_KEYS)
    assert L.connected_households(cfg) == expected
    assert expected > 0


def test_per_household_month_divides_by_households_times_twelve():
    got = L.per_household_month(E.Range(1200.0, 2400.0, 3600.0), 10)
    assert (got.low, got.point, got.high) == pytest.approx((10.0, 20.0, 30.0))
    with pytest.raises(ValueError):
        L.per_household_month(E.Range(1.0, 2.0, 3.0), 0)


def test_operator_share_is_positive_and_paired_low_with_low(assumptions):
    got = L.operator_inr_month_per_dt(assumptions)
    op = assumptions["economics.opex.operator_inr_month"]
    fte = assumptions["economics.opex.operator_fte_per_dt"]
    mnt = assumptions["economics.opex.maintenance_inr_month_per_dt"]
    assert got.low == pytest.approx(op.low * fte.low + mnt.low)
    assert got.high == pytest.approx(op.high * fte.high + mnt.high)
    assert got.low <= got.point <= got.high


# ---------------------------------------------------------------------------
# 5. Benefits on a toy frame
# ---------------------------------------------------------------------------


def _toy_pair(tier: str, days: float, *, tod_nc=1000.0, tod_dg=800.0, loss_nc=10.0, loss_dg=8.0):
    base = {
        "tier": tier,
        "days": days,
        "peak_pu": 0.95,
        "verified_flex_kwh": 0.0,
        "tod_energy_cost_inr": 0.0,
        "renewable_aligned_kwh": 0.0,
        "losses_kwh": 0.0,
        "max_hot_spot_c": 100.0,
        "solver_fallback_greedy_steps": 0,
        "opt_in_circuits_n": 0,
    }
    nc = {**base, "controller": "no_control", "peak_pu": 0.95, "tod_energy_cost_inr": tod_nc,
          "losses_kwh": loss_nc, "verified_flex_kwh": 0.0, "renewable_aligned_kwh": 5.0}  # fmt: skip
    dg = {**base, "controller": "dt_guardian", "peak_pu": 0.85, "tod_energy_cost_inr": tod_dg,
          "losses_kwh": loss_dg, "verified_flex_kwh": 12.0, "renewable_aligned_kwh": 9.0,
          "max_hot_spot_c": 90.0, "solver_fallback_greedy_steps": 3, "opt_in_circuits_n": 54}  # fmt: skip
    return [nc, dg]


def test_tier_benefits_annualises_by_days_and_signs_tod_saving():
    frame1 = pd.DataFrame(_toy_pair("lean_core_pumps", 1.0))
    one = L.tier_benefits(frame1, "lean_core_pumps", 6.5)
    assert one is not None
    assert one["tod_saving_inr_yr"] == pytest.approx(200.0 * E.DAYS_PER_YEAR)
    assert one["tod_saving_inr_yr"] > 0
    assert one["run_days"] == 1.0
    assert one["peak_reduction_pct"] == pytest.approx(100.0 * (0.95 - 0.85) / 0.95)
    assert one["verified_flex_kwh_yr"] == pytest.approx(12.0 * E.DAYS_PER_YEAR)
    assert one["hot_spot_reduction_c"] == pytest.approx(10.0)
    assert one["renewable_aligned_delta_kwh"] == pytest.approx(4.0)
    assert one["loss_saving_inr_yr"] == pytest.approx(2.0 * E.DAYS_PER_YEAR * 6.5)

    frame3 = pd.DataFrame(_toy_pair("lean_core_pumps", 3.0))
    three = L.tier_benefits(frame3, "lean_core_pumps", 6.5)
    assert three is not None
    assert three["tod_saving_inr_yr"] == pytest.approx(200.0 * E.DAYS_PER_YEAR / 3.0)
    assert three["tod_saving_inr_yr"] < one["tod_saving_inr_yr"]


def test_tier_benefits_negative_tod_is_a_cost():
    frame = pd.DataFrame(_toy_pair("lean_core_pumps", 1.0, tod_nc=500.0, tod_dg=600.0))
    got = L.tier_benefits(frame, "lean_core_pumps", 6.5)
    assert got is not None and got["tod_saving_inr_yr"] < 0


def test_tier_benefits_loss_nan_when_losses_missing():
    frame = pd.DataFrame(_toy_pair("lean_core_pumps", 1.0, loss_dg=float("nan")))
    got = L.tier_benefits(frame, "lean_core_pumps", 6.5)
    assert got is not None and math.isnan(got["loss_saving_inr_yr"])


def test_tier_benefits_none_when_a_controller_row_is_missing():
    rows = _toy_pair("lean_core_pumps", 1.0)
    assert L.tier_benefits(pd.DataFrame(rows[:1]), "lean_core_pumps", 6.5) is None
    assert L.tier_benefits(pd.DataFrame(rows[1:]), "lean_core_pumps", 6.5) is None
    assert L.tier_benefits(pd.DataFrame(rows), "lean_core_yard", 6.5) is None


# ---------------------------------------------------------------------------
# 6. Net and break-even arithmetic
# ---------------------------------------------------------------------------


def test_core_net_known_lines_only_pairs_bounds_pessimistically():
    annual = E.Range(100.0, 200.0, 300.0)
    benefits = {"tod_saving_inr_yr": 1000.0, "loss_saving_inr_yr": float("nan")}
    net = L.core_net(annual, benefits)
    assert (net.low, net.point, net.high) == pytest.approx((700.0, 800.0, 900.0))


def test_core_net_adds_finite_loss_saving():
    annual = E.Range(100.0, 200.0, 300.0)
    benefits = {"tod_saving_inr_yr": 1000.0, "loss_saving_inr_yr": 50.0}
    assert L.core_net(annual, benefits).point == pytest.approx(850.0)


def test_core_net_nan_when_no_benefits():
    assert not L.core_net(E.Range(1.0, 2.0, 3.0), None).finite


def test_break_even_arithmetic_and_nan_cases():
    annual = E.Range(100.0, 200.0, 300.0)
    benefits = {
        "tod_saving_inr_yr": 100.0,
        "loss_saving_inr_yr": 20.0,
        "verified_flex_kwh_yr": 40.0,
    }
    assert L.break_even_flex_inr_kwh(annual, benefits) == pytest.approx((200.0 - 120.0) / 40.0)
    assert math.isnan(L.break_even_flex_inr_kwh(annual, None))
    assert math.isnan(L.break_even_flex_inr_kwh(annual, {**benefits, "verified_flex_kwh_yr": 0.0}))


# ---------------------------------------------------------------------------
# 7. Report script: no runs, then toy runs
# ---------------------------------------------------------------------------


def _write_toy_participation_sweep(path, opt_in_circuits_n: int = 54) -> None:
    """Write the minimal participation_sweep.csv row needed by lean_core_report without repo results/."""
    pd.DataFrame(
        [
            {
                "group": "loading",
                "scenario": "hot_evening",
                "controller": "dt_guardian",
                "opt_in_circuits_n": opt_in_circuits_n,
            }
        ]
    ).to_csv(path, index=False)


def test_report_no_runs_then_toy_runs(tmp_path, cfg):
    report = _load_script("lean_core_report")
    _write_toy_participation_sweep(tmp_path / "participation_sweep.csv")

    assert report.main(["--results-dir", str(tmp_path), "--out", str(tmp_path)]) == 0
    md = (tmp_path / "lean_core.md").read_text(encoding="utf-8")
    assert "Do not edit by hand" in md
    assert L.SYNTHETIC in md
    for tier in L.TIERS:
        assert tier.label in md
    assert "n/a: runs not committed" in md
    csv = pd.read_csv(tmp_path / "lean_core.csv")
    assert len(csv) == 3
    assert list(csv.columns) == list(L.ROW_COLUMNS)
    assert csv["benefits_status"].str.startswith("n/a").all()
    assert csv["tod_saving_inr_yr"].isna().all()
    assert set(csv.loc[csv["tier"] == "full_core", "n_opt_in_relays"]) == {54}

    runs = []
    for tier in L.TIER_KEYS:
        runs += _toy_pair(tier, 1.0)
    pd.DataFrame(runs).to_csv(tmp_path / "lean_core_runs.csv", index=False)
    assert report.main(["--results-dir", str(tmp_path), "--out", str(tmp_path)]) == 0
    csv = pd.read_csv(tmp_path / "lean_core.csv")
    assert csv["tod_saving_inr_yr"].notna().all()
    assert csv["loss_saving_inr_yr"].notna().all()
    assert csv["benefits_status"].str.startswith("measured").all()
    md = (tmp_path / "lean_core.md").read_text(encoding="utf-8")
    assert "| Tier | Peak pu no control |" in md
    assert "results/lean_core_runs.csv" in md
    assert "n/a: runs not committed" not in md


# ---------------------------------------------------------------------------
# 8. Runner cell list (no cell is run)
# ---------------------------------------------------------------------------


def test_runner_builds_six_paired_cells_without_running_any():
    runner = _load_script("lean_core_runs")
    cells = runner.build_cells(1, "hot_evening")
    assert len(cells) == 6
    assert [c.spec["name"] for c in cells] == [key for key in L.TIER_KEYS for _ in L.CONTROLLERS]
    assert all(c.group == "lean_core" for c in cells)
    assert [c.controller for c in cells] == list(L.CONTROLLERS) * len(L.TIER_KEYS)
    for cell in cells:
        assert cell.group == "lean_core"
        assert cell.spec["days"] == {"pick": "hottest_contiguous", "n": 1}
    pumps = cells[4].spec["overrides"]
    assert pumps["ev_yard.vehicles"] == 0
    assert all(pumps[key] == 0 for key in L.OPT_IN_SHARE_KEYS)
    assert cells[0].spec.get("overrides", {}) == {}


def _fake_run_cell(cell):
    """Shaped like dtg.experiments.sweep.run_cell's return value; no simulator is run."""
    nc = cell.controller == "no_control"
    metrics = {key: 1.0 for key in M.METRICS}
    metrics.update(
        peak_pu=0.95 if nc else 0.85,
        tod_energy_cost_inr=1000.0 if nc else 800.0,
        losses_kwh=10.0 if nc else 8.0,
        verified_flex_kwh=0.0 if nc else 12.0,
        renewable_aligned_kwh=5.0 if nc else 9.0,
        max_hot_spot_c=100.0 if nc else 90.0,
    )
    return {
        "opt_in_circuits_n": 54,
        "solver_fallback_greedy_steps": 0,
        "runtime_s": 0.1,
        "spec_sha256": "spec",
        "config_sha256": "config",
        "n_steps": 10,
        "metrics": metrics,
    }


def test_runner_write_path_and_report_round_trip(tmp_path, monkeypatch):
    runner = _load_script("lean_core_runs")
    report = _load_script("lean_core_report")
    monkeypatch.setattr(runner.sweep, "run_cell", _fake_run_cell)
    monkeypatch.setattr(runner.os, "nice", lambda increment: 0)
    for name in runner.THREAD_ENV:
        monkeypatch.setenv(name, "1")

    runs_dir = tmp_path / "runs"
    assert runner.main(["--out", str(runs_dir)]) == 0
    runs = pd.read_csv(runs_dir / "lean_core_runs.csv")
    assert len(runs) == 6
    assert set(runs["tier"]) == set(L.TIER_KEYS)
    assert list(runs["controller"]) == list(L.CONTROLLERS) * len(L.TIER_KEYS)
    manifest = json.loads((runs_dir / "lean_core_runs_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["cells"]) == 6

    report_dir = tmp_path / "report"
    report_dir.mkdir()
    shutil.copy(runs_dir / "lean_core_runs.csv", report_dir / "lean_core_runs.csv")
    _write_toy_participation_sweep(report_dir / "participation_sweep.csv")
    assert report.main(["--results-dir", str(report_dir), "--out", str(report_dir)]) == 0
    csv = pd.read_csv(report_dir / "lean_core.csv")
    for column in ("tod_saving_inr_yr", "loss_saving_inr_yr", "core_net_inr_yr", "break_even_flex_inr_kwh"):
        assert csv[column].notna().all(), column
    assert csv["benefits_status"].str.startswith("measured").all()
    assert csv.loc[csv["tier"] == "lean_core_yard", "in_home_hardware_capex_inr"].item() == 0
    assert "measured" in (report_dir / "lean_core.md").read_text(encoding="utf-8")
