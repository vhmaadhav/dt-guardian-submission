"""Tests for synthetic renewable-intermittency scenarios and causal evaluation script."""

from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

from dtg.config import load_assumptions, repo_root, value
from dtg.simulator.outages import DISABLE_KINDS, OVERRIDE_KEYS
from dtg.simulator.run import ScenarioRun, resolve

ROOT = repo_root()
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import eval_intermittency  # noqa: E402

SCENARIO_NAMES = ("re_cloud_ramp", "re_monsoon_low_solar")
SCENARIO_PATHS = [ROOT / "scenarios" / f"{name}.yaml" for name in SCENARIO_NAMES]


@pytest.mark.parametrize("path", SCENARIO_PATHS, ids=SCENARIO_NAMES)
def test_scenario_resolves_with_supported_keys_only(path: Path) -> None:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert "SYNTHETIC" in raw["description"]
    assert raw["days"]["n"] == 1

    spec, cfg, overrides = resolve(path)
    # Every override key must resolve to an existing leaf in config/assumptions.yaml.
    base_cfg = load_assumptions()
    for key in overrides:
        value(base_cfg, key)
    assert set(spec.get("events", {}).get("overrides", {})) <= OVERRIDE_KEYS
    disable = set(spec.get("events", {}).get("overrides", {}).get("disable", []))
    assert disable <= DISABLE_KINDS
    assert spec["bess_kwh"] == 30
    assert value(cfg, "bess.energy_kwh") == 30


@pytest.mark.parametrize("path", SCENARIO_PATHS, ids=SCENARIO_NAMES)
@pytest.mark.parametrize("controller", ("no_control", "reserve_only", "reserve_flex"))
def test_fast_causal_intermittency_runs_and_invariants(path: Path, controller: str) -> None:
    row = eval_intermittency.run_cell(path, controller, hide_future_outages=True)
    assert row["synthetic"] is True
    assert row["hide_future_outages"] is True
    assert row["n_steps"] == 96
    assert row["outage_min"] > 0
    assert math.isfinite(row["losses_kwh"]) and row["losses_kwh"] >= 0.0
    assert row["losses_reason"] == "available"
    assert math.isfinite(row["peak_pu"]) and row["peak_pu"] >= 0.0
    assert math.isfinite(row["max_hot_spot_c"])
    assert math.isfinite(row["essential_eens_kwh"]) and row["essential_eens_kwh"] >= 0.0
    assert 0.0 <= row["critical_bus_availability_pct"] <= 100.0
    assert row["pv_self_consumption_kwh"] >= 0.0
    assert row["renewable_aligned_kwh"] >= row["pv_self_consumption_kwh"] - 1e-9

    # SoC stays inside configured physical bounds.
    _, cfg, _ = resolve(path)
    soc_min = float(value(cfg, "bess.soc_min"))
    soc_max = float(value(cfg, "bess.soc_max"))
    assert soc_min - 1e-9 <= row["final_bess_soc"] <= soc_max + 1e-9


def test_scenario_run_hides_future_outages_for_non_oracle() -> None:
    path = ROOT / "scenarios" / "re_cloud_ramp.yaml"
    run = ScenarioRun(path, hide_future_outages=True)
    ctx = run.begin_step(0)
    # At 00:00 supply is True, and the 17:30-21:30 outage lies inside the 24 h horizon.
    assert ctx.supply is True
    assert not bool(run.schedule.supply_available(ctx.forecast.index).all())
    assert bool(ctx.signals.supply_available[1:].all())


def test_writer_emits_valid_csv_md_and_manifest_hashes(tmp_path: Path) -> None:
    rows = [
        eval_intermittency.run_cell(
            ROOT / "scenarios" / "re_cloud_ramp.yaml", "no_control", hide_future_outages=True
        ),
        eval_intermittency.run_cell(
            ROOT / "scenarios" / "re_monsoon_low_solar.yaml", "reserve_only", hide_future_outages=True
        ),
    ]
    meta = eval_intermittency.write_bundle(tmp_path, rows, SCENARIO_NAMES)

    csv_path = tmp_path / "intermittency.csv"
    md_path = tmp_path / "intermittency.md"
    manifest_path = tmp_path / "manifest.json"
    assert csv_path.exists() and md_path.exists() and manifest_path.exists()

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["synthetic"] is True
    assert manifest["hide_future_outages"] is True
    assert manifest["csv_sha256"] == meta["csv_sha256"]
    assert hashlib.sha256(csv_path.read_bytes()).hexdigest() == manifest["csv_sha256"]
    assert hashlib.sha256(md_path.read_bytes()).hexdigest() == manifest["sha256"]["intermittency.md"]

    md_text = md_path.read_text(encoding="utf-8")
    assert "SYNTHETIC" in md_text
    assert "hide_future_outages=True" in md_text

    df = pd.read_csv(csv_path)
    assert len(df) == 2
    assert set(eval_intermittency.CSV_COLUMNS) <= set(df.columns)
    assert bool(df["synthetic"].all())
    assert bool(df["hide_future_outages"].all())
