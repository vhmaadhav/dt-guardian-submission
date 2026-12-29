"""Checks on the dependency-free verifier used in the source snapshot."""

import importlib.util
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("verify_service", ROOT / "scripts/verify_service.py")
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


def test_offline_verifier_reproduces_the_primary_decision():
    report = verify.report()
    assert not report["meter_test_passed"]
    assert report["weather_based_solar"]["C"]["missed"] == 69
    assert report["weather_based_solar"]["D"]["below_reserve"] == 61
    assert report["utility_gap_inr"] == 2781.55


def test_offline_verifier_rejects_changed_records(tmp_path):
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "config/service_lock.json", tmp_path / "config")
    study = tmp_path / "results/service_v1"
    shutil.copytree(verify.STUDY, study)
    with (study / "pairs.csv").open("a") as out:
        out.write("extra row\n")
    with pytest.raises(ValueError, match=r"Changed study output: pairs\.csv"):
        verify.report(study)
