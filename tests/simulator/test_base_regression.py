"""Existing behaviour is byte-identical when PV is low (#96).

The fixtures in ``tests/fixtures/base_outputs`` are the timeseries of the four cases below, written with
``run_scenario(spec, write=False).timeseries.to_csv(path, float_format="%.10g")``, gzipped. Every column
that existed when they were written must still match exactly, formatted to the same ten significant digits.
New columns (``v_proxy_*``, ``reverse_flow_kw``, ``binding_constraint``) are not compared.

Pin history: the original fixtures were generated at b89e21f and committed with #96, before
household calibration. The no_control pair was re-pinned at d161f55 after that calibration merge.
The dt_guardian pair was re-pinned from clean f486a81 Kaggle diagnostic candidates after source,
column and hash review.
This accepts the integrated load/dispatch behaviour; no physical defaults or assertions changed.

The dt_guardian cases run the optimiser for one day each, so they are marked ``slow``.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pandas as pd
import pytest
import yaml
from regression_artifacts import write_regression_candidate

from dtg.simulator.run import run_scenario

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "base_outputs"
_SMOKE = yaml.safe_load((ROOT / "scenarios" / "smoke.yaml").read_text())
_HOT = yaml.safe_load((ROOT / "scenarios" / "hot_evening.yaml").read_text())
_HOT_ONE_DAY = {**copy.deepcopy(_HOT), "days": {"pick": "hottest_contiguous", "n": 1}}


def _spec(base: dict, controller: str) -> dict:
    spec = copy.deepcopy(base)
    spec["controller"] = {"name": controller, "params": {}}
    return spec


def _assert_identical(name: str, spec: dict) -> None:
    base = pd.read_csv(FIXTURES / f"{name}.csv.gz", index_col=0)
    new = run_scenario(spec, write=False).timeseries
    assert list(new.index.astype(str)) == list(base.index.astype(str))
    absent = [c for c in base.columns if c not in new.columns]
    assert not absent, f"pre-existing columns removed: {absent}"
    old_text = base.to_csv(float_format="%.10g")
    new_text = new[list(base.columns)].to_csv(float_format="%.10g")
    if new_text != old_text:
        write_regression_candidate(f"base_{name}", old_text, new_text)
    assert new_text == old_text


def test_no_control_smoke_is_byte_identical_to_base():
    _assert_identical("smoke_no_control", _spec(_SMOKE, "no_control"))


def test_no_control_hot_evening_one_day_is_byte_identical_to_base():
    _assert_identical("hot_evening_1day_no_control", _spec(_HOT_ONE_DAY, "no_control"))


@pytest.mark.slow
def test_dt_guardian_smoke_is_byte_identical_to_base():
    _assert_identical("smoke_dt_guardian", _spec(_SMOKE, "dt_guardian"))


@pytest.mark.slow
def test_dt_guardian_hot_evening_one_day_is_byte_identical_to_base():
    _assert_identical("hot_evening_1day_dt_guardian", _spec(_HOT_ONE_DAY, "dt_guardian"))
