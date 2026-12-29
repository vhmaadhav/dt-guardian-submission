"""Tests for the calibrated Approaching-band scenario (scenarios/approaching_0p85.yaml)."""

from __future__ import annotations

import copy
from pathlib import Path

import pandas as pd
import pytest
import yaml

from dtg.config import repo_root
from dtg.experiments import economics as E
from dtg.experiments import metrics as M
from dtg.schema import validate_timeseries
from dtg.simulator.run import resolve, run_scenario

SCENARIO_REL = Path("scenarios/approaching_0p85.yaml")


def test_approaching_scenario_resolves_cleanly():
    scenario_path = repo_root() / SCENARIO_REL
    spec, cfg, overrides = resolve(scenario_path)
    calib = yaml.safe_load((repo_root() / "config" / "calibration_record.yaml").read_text(encoding="utf-8"))
    measured_scale = float(calib["household_model"]["measured_level_alternative"]["household_scale"])

    assert spec["name"] == "approaching_0p85"
    assert spec["variant"] == "DT-REF"
    assert spec["controller"]["name"] == "no_control"
    assert spec["days"] == {"pick": "hottest_contiguous", "n": 1}
    assert "SYNTHETIC" in spec["description"]
    assert overrides["neighbourhood.household_scale"] == pytest.approx(measured_scale)
    assert float(cfg["neighbourhood"]["household_scale"]["value"]) == pytest.approx(measured_scale)


def test_approaching_scenario_no_control_classifies_in_band():
    scenario_path = repo_root() / SCENARIO_REL
    nc = run_scenario(scenario_path, write=False)
    assert len(nc.timeseries) == 96
    validate_timeseries(nc.timeseries)
    assert nc.summary["synthetic_loads"] is True

    nc_peak_pu = float(nc.summary["peak_pu"])
    assert E.WATCHLIST_PU <= nc_peak_pu <= E.AUGMENTATION_PU
    assert E.classify_segment(nc_peak_pu) == "approaching"


@pytest.mark.slow
def test_approaching_scenario_dt_guardian_reduces_peak_and_pairs_with_economics():
    scenario_path = repo_root() / SCENARIO_REL
    nc = run_scenario(scenario_path, write=False)
    nc_peak_pu = float(nc.summary["peak_pu"])

    spec, _, _ = resolve(scenario_path)
    dg_spec = copy.deepcopy(spec)
    dg_spec["controller"] = {"name": "dt_guardian", "params": {}}
    dg = run_scenario(dg_spec, write=False)
    assert len(dg.timeseries) == 96
    validate_timeseries(dg.timeseries)
    assert float(dg.summary["peak_pu"]) < nc_peak_pu
    assert float(dg.summary["peak_kva"]) < float(nc.summary["peak_kva"])

    nc_metrics = M.compute(nc)
    dg_metrics = M.compute(dg)
    frame = pd.DataFrame(
        [
            {
                "scenario": "approaching_0p85",
                "label": "approaching_0p85",
                "controller": "no_control",
                "n_steps": len(nc.timeseries),
                **nc_metrics,
            },
            {
                "scenario": "approaching_0p85",
                "label": "approaching_0p85",
                "controller": "dt_guardian",
                "n_steps": len(dg.timeseries),
                **dg_metrics,
            },
        ]
    )
    pairs = E.pairs_from_frame(frame, source=str(SCENARIO_REL), key_columns=("scenario",))
    assert len(pairs) == 1
    assert pairs[0].segment == "approaching"
    assert pairs[0].baseline_peak_pu == pytest.approx(nc_peak_pu)
