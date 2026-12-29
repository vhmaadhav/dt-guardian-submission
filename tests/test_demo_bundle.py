"""Tests for ``scenarios/demo_hot_day_replay.yaml`` and ``scripts/build_demo_bundle.py``."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from dtg.config import repo_root
from dtg.simulator.run import resolve


def _load_script():
    path = repo_root() / "scripts" / "build_demo_bundle.py"
    spec = importlib.util.spec_from_file_location("build_demo_bundle", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_demo_hot_day_replay_scenario_resolves_cleanly():
    scenario_path = repo_root() / "scenarios" / "demo_hot_day_replay.yaml"
    spec, cfg, overrides = resolve(scenario_path)
    assert spec["name"] == "demo_hot_day_replay"
    assert spec["controller"]["name"] == "dt_guardian"
    assert spec["bess_kwh"] == 30
    assert spec["bess_topology"] == "lv_busbar"
    assert spec["days"] == {"pick": "hottest_contiguous", "n": 1}
    assert overrides["bess.p_max_kw"] == 15
    assert float(cfg["bess"]["p_max_kw"]["value"]) == 15.0


def test_build_bundle_end_to_end_on_smoke_with_fixed_threshold(tmp_path: Path):
    mod = _load_script()
    out_dir = tmp_path / "bundle"
    written = mod.build_bundle(
        repo_root() / "scenarios" / "smoke.yaml",
        out_dir,
        controller="fixed_threshold",
        baseline="no_control",
    )

    assert written["dashboard"].is_file()
    html = written["dashboard"].read_text(encoding="utf-8")
    assert "DT Guardian" in html
    assert "SIMULATED" in html

    assert written["dt_constraint"].is_file()
    msg = json.loads(written["dt_constraint"].read_text(encoding="utf-8"))
    assert msg["message_type"] == "dt_constraint"
    assert msg["provenance"]["synthetic_loads"] is True
    assert msg["horizon"]["n_steps"] == 96

    assert written["timeline_json"].is_file()
    timeline = json.loads(written["timeline_json"].read_text(encoding="utf-8"))
    assert timeline["scenario"] == "smoke"
    assert timeline["controlled_controller"] == "fixed_threshold"
    assert timeline["baseline_controller"] == "no_control"
    assert timeline["synthetic"] is True
    assert timeline["date_range_ist"]["n_steps"] == 96
    assert set(timeline["kpis"]) == {"fixed_threshold", "no_control"}

    assert written["timeline_md"].is_file()
    md = written["timeline_md"].read_text(encoding="utf-8")
    assert "SYNTHETIC loads" in md
    assert "Side-by-side KPIs" in md
