"""Record integrity and failure cases for the history-free reserve verifier."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/review_reserve.py"
SPEC = importlib.util.spec_from_file_location("review_reserve", SCRIPT)
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def test_verify_without_site_packages_or_working_directory(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", "-S", str(SCRIPT)], cwd=tmp_path, capture_output=True, text=True, check=True
    )
    assert "108 paired estimates and intervals, 40 matched historical draws" in result.stdout
    assert "reserve_flex 47.80 0.00 1.59 229.84 52041.94" in result.stdout


def test_input_hash_mismatch_rejected():
    rows, specs = audit.check_archive()
    rows[-1]["inputs_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="unmatched inputs"):
        audit.check_worlds(rows, specs)


def test_paired_interval_tampering_rejected():
    rows, _ = audit.check_archive()
    data = audit.records(audit.SOURCE / "paired.csv")
    draws = audit.bootstrap_weights((audit.OUT / "resamples.txt").read_bytes())
    data[0]["ci_high"] = "0.01"
    with pytest.raises(ValueError, match="ci_high"):
        audit.check_pairs(rows, data, draws)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [("supply", False, "outage"), ("charge_kw", 0, "recharge"), ("meter_kva", 50, "lagged meter")],
)
def test_restoration_requires_real_input_and_energy_balance(field, value, message):
    rows, specs = audit.check_archive()
    trace = audit.load(audit.OUT / "trace.json")
    trace["policies"]["reserve_only"][254][field] = value
    with pytest.raises(ValueError, match=message):
        audit.check_trace(trace, rows, specs)


def test_distinguish_pump_decision_and_restoration():
    trace = audit.load(audit.OUT / "trace.json")
    for policy, steps in trace["policies"].items():
        assert sum(steps[40]["pump_kw"]) == pytest.approx(14.8 if policy == audit.FLEX else 0)
        assert steps[254]["pump_kw"] == [0] * 4
        assert steps[254]["meter_kva"] == 0
        assert steps[254]["charge_kw"] == 15
        assert steps[254]["alerts"] == []
        assert sum(s["shortfall_kwh"] for s in steps[255:264]) == pytest.approx(10.28147262)
    assert trace["failure"]["world"] == "clustered_04"
    assert trace["failure"]["count"] == 7
    assert "INSUFFICIENT_FLEX" in trace["failure"]["step"]["alerts"][0]
