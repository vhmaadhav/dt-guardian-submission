"""Check the priced scope, account boundaries and proposed read-only trial gate."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/review_economics.py"
SPEC = importlib.util.spec_from_file_location("review_economics", SCRIPT)
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def test_review_tables_reproduce_outside_checkout(tmp_path):
    subprocess.run([sys.executable, str(SCRIPT)], cwd=tmp_path, check=True)


def test_pumps_do_not_buy_the_mixed_configuration():
    outputs = audit.compute()
    low, point, high = outputs["affordability.csv"]
    assert point["pumps_inr"] == 16_000 + 4 * 6_000
    assert point["pumps_inr_yr"] == 4_000 + 12 * (99 + 750 + 1_000)
    assert round(point["pumps_inr_hh_month"], 2) == 6.93
    assert point["mixed_controls_inr"] == 40_000 + 20 * 19_000
    assert point["storage_inr"] == (30 * 13_000 + 15 * 7_800) * 1.125 + 10_000
    assert point["mixed_with_storage_inr"] == 1_000_375
    assert point["max_ac_kwh"] == pytest.approx(24.225)
    assert [r["replacements"] for r in [low, point, high]] == [0, 1, 1]
    gaps = outputs["funding.csv"][1]
    assert round(gaps["stress_no_transfer_gap_inr"], 2) == 25_697.51
    assert round(gaps["stress_pooled_gap_inr"], 2) == 7_263.18
    assert round(gaps["service_no_transfer_gap_inr_yr"], 2) == 2_781.55


def test_unmatched_inputs_fail():
    rows = audit.records("service_v1/pairs.csv")
    next(r for r in rows if r["solar"] == "actual" and r["controller"] == "D")["inputs_sha256"] = "bad"
    with pytest.raises(ValueError, match="Unmatched"):
        audit.service_deltas(rows, 6.50)


@pytest.mark.parametrize("bad_age", [None, -1, 16, 30])
def test_missing_future_or_late_meter_data_blocks_comparison(bad_age):
    failed = audit.meter_gate([bad_age] * 4032)
    assert failed["withheld"] == 4032
    assert not failed["coverage_pass"]
    assert not failed["writes_allowed"]
    assert not audit.meter_gate([15] * 3830 + [bad_age] * 202)["coverage_pass"]
    passed = audit.meter_gate([15] * 3831 + [bad_age] * 201)
    assert passed["coverage_pass"] and not passed["writes_allowed"]
    with pytest.raises(ValueError, match="gaps"):
        audit.meter_gate([15] * 3831)


def test_meter_gate_requires_a_new_read_after_a_supply_transition():
    statuses = [True] * 4032
    statuses[4] = False
    statuses[5] = None
    case = audit.meter_gate([15] * 4032, statuses)
    assert case["withheld"] == 2 and not case["writes_allowed"]
    with pytest.raises(ValueError, match="supply-state"):
        audit.meter_gate([15] * 4032, statuses[:-1])
