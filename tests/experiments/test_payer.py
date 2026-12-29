"""Payer checks for the synthetic water-service and storage studies."""

import pandas as pd
import pytest

from dtg.config import load_assumptions
from dtg.experiments import payer


def test_proxy_sensitivity():
    assert [round(payer.annual_gap(26188, 490.493023, 18434.325, f) / 3376.25, 2) for f in (0, 0.5, 1)] == [
        7.61,
        4.88,
        2.15,
    ]
    assert [round(r["gap_inr_yr"]) for r in payer.archived()] == [25698, 16480, 7263]
    with pytest.raises(ValueError):
        payer.annual_gap(1, 1, 1, 1.1)


@pytest.fixture
def pairs():
    return pd.DataFrame(
        [
            dict(
                week=week,
                profile=profile,
                allowance="loose",
                controller=arm,
                solar="actual",
                inputs_sha256="a" * 64,
                windows=56,
                misses=miss,
                losses_kwh=loss,
                tod_energy_cost_inr=cost + 1000,
                pump_cost_inr=cost,
                status="ok",
            )
            for week in ("one", "two")
            for profile in ("short", "long")
            for arm, miss, loss, cost in [("B", 10, 20, 110), ("C", 3, 11, 100), ("E", 2, 10, 95)]
        ]
    )


def test_installed_and_missing_costs():
    costs = payer.cost_lines(load_assumptions())
    assert {r["arm"] for r in costs} == set("BCDE")
    for arm in "BCDE":
        line = next(r for r in costs if r["arm"] == arm and r["item"] == "starters")
        assert line["annual_central"] == 2400
        assert line["annual_low"] < line["annual_central"] < line["annual_high"]
        assert any(r["status"] == "missing" and r["annual_high"] is None for r in costs if r["arm"] == arm)


def test_paired_split_and_offseason(pairs):
    rows = payer.service_rows(pairs, "C", "E")
    assert len(rows) == 3 * 3 * 3
    r = next(r for r in rows if r["offseason"] == 0 and r["share"] == 0.5 and r["case"] == "central")
    assert r["days"] == 14
    assert r["additional_windows"] == 2  # scenarios are alternatives for one site
    assert r["pump_retained_inr"] == r["transferred_inr"] == 5
    assert r["loss_credit_inr"] == 13
    assert r["funder_gap_inr"] == r["incremental_cost_inr"] - 13 - 5
    assert r["funder_gap_inr"] + r["pump_gap_inr"] == r["incremental_cost_inr"] - 13 - 10
    assert r["subsidy_inr_per_hh_month"] == max(0, r["funder_gap_inr"]) / (315 * 12)
    assert r["partial_gap_inr_per_gain"] == r["funder_gap_inr"] / 2
    assert r["unpriced_increment"]
    assert r["full_gap_inr"] is None
    full = next(r for r in rows if r["offseason"] == 1 and r["share"] == 1)
    assert full["transferred_inr"] == pytest.approx(10 * 365 / 14)
    assert full["additional_windows"] == pytest.approx(2 * 365 / 14)


@pytest.mark.parametrize("miss", [3, 4])
def test_no_extra_service_no_ratio(pairs, miss):
    pairs.loc[pairs.controller == "E", "misses"] = miss
    assert all(r["partial_gap_inr_per_gain"] is None for r in payer.service_rows(pairs, "C", "E"))


@pytest.mark.parametrize(
    "column,bad",
    [
        ("windows", 57),
        ("losses_kwh", float("nan")),
        ("misses", -1),
        ("status", "failed"),
        ("inputs_sha256", "b" * 64),
    ],
)
def test_refuse_bad_pairs(pairs, column, bad):
    pairs.loc[1, column] = bad
    with pytest.raises(ValueError):
        payer.service_rows(pairs, "C", "E")


def test_refuse_partial_grid(pairs):
    with pytest.raises(ValueError):
        payer.service_rows(pairs.iloc[:-1], "C", "E")
    with pytest.raises(ValueError):
        payer.service_rows(pairs.iloc[:-3], "C", "E")


def test_procurement_basis():
    low, central, high = payer.storage_costs(load_assumptions())
    assert low["capex_inr"] < central["capex_inr"] == 580375 < high["capex_inr"]
    assert central["deliverable_kwh"] == pytest.approx(24.225)
    assert central["pv_cost_inr"] == pytest.approx(
        580375 + central["pv_om_inr"] + central["pv_replacement_inr"]
    )


@pytest.mark.slow
def test_storage_replay():
    rows = {r["policy"]: r for r in payer.storage_replay()}
    assert set(rows) == {"none", "passive", "battery_only", "reserve_only", "reserve_tariff", "reserve_flex"}
    assert len({r["world_sha256"] for r in rows.values()}) == 1
    assert {r["outage_min"] for r in rows.values()} == {1080}
    assert rows["none"]["nameplate_kwh"] == 0
    assert rows["none"]["essential_eens_kwh"] > rows["reserve_only"]["essential_eens_kwh"]
    assert rows["passive"]["restore_grid_kwh"] > 0
    assert rows["passive"]["avoided_vs_no_bess_kwh"] is None
    assert rows["reserve_only"]["restore_grid_kwh"] == pytest.approx(0)
    assert rows["reserve_only"]["avoided_vs_max_recharge_kwh"] == 0


def test_cli_reports_secondary_rival_and_preserves_artifacts(pairs, tmp_path):
    import subprocess
    import sys

    from dtg.config import repo_root

    pair_path = tmp_path / "pairs.csv"
    pairs.to_csv(pair_path, index=False)
    out = tmp_path / "payer"
    cmd = [
        sys.executable,
        str(repo_root() / "scripts/payer_report.py"),
        "--pairs",
        str(pair_path),
        "--rival",
        "C",
        "--candidate",
        "E",
        "--out",
        str(out),
    ]
    subprocess.run(cmd, check=True)
    data = pd.read_csv(out / "service.csv")
    assert set(data.rival) == {"B", "C"}
    assert set(data[data.primary].rival) == {"C"}
    assert "unpriced" in (out / "summary.md").read_text()
    assert subprocess.run(cmd, check=False).returncode != 0


def test_missing_pump_bill_never_credits_aggregate_imports(pairs):
    with pytest.raises(ValueError, match="pump_cost_inr"):
        payer.service_rows(pairs.drop(columns="pump_cost_inr"), "C", "E")


def test_signed_bill_and_additional_service_cost(pairs):
    pairs.loc[pairs.controller == "E", "pump_cost_inr"] = 120
    r = next(
        r
        for r in payer.service_rows(pairs, "C", "E")
        if r["share"] == 0.5 and r["offseason"] == 0 and r["case"] == "central"
    )
    assert r["pump_gap_inr"] == 20
    assert r["funder_gap_inr"] == 2788 - 13 + 20
    assert r["partial_cost_inr_per_gain"] == 2788 / 2
