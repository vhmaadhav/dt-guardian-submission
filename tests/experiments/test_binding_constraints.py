"""Tests for :mod:`dtg.experiments.binding_constraints` and its CLI."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from dtg.config import repo_root
from dtg.experiments import binding_constraints as BC
from dtg.experiments.version import RESULTS_VERSION


def _sample_headline(tmp_path: Path) -> Path:
    rows = [
        {
            "scenario": "hot_evening",
            "controller": "no_control",
            "binding_constraint_share_thermal": 0.25,
            "binding_constraint_share_ageing": 0.05,
            "binding_constraint_share_reverse_flow": 0.0,
            "binding_constraint_share_voltage_high": 0.0,
            "binding_constraint_share_voltage_low": 0.10,
            "binding_constraint_share_none": 0.60,
        },
        {
            "scenario": "hot_evening",
            "controller": "dt_guardian",
            "binding_constraint_share_thermal": 0.05,
            "binding_constraint_share_ageing": 0.10,
            "binding_constraint_share_reverse_flow": 0.0,
            "binding_constraint_share_voltage_high": 0.0,
            "binding_constraint_share_voltage_low": 0.05,
            "binding_constraint_share_none": 0.80,
        },
        {
            "scenario": "high_pv_100pct",
            "controller": "no_control",
            "binding_constraint_share_thermal": 0.0,
            "binding_constraint_share_ageing": 0.0,
            "binding_constraint_share_reverse_flow": 0.20,
            "binding_constraint_share_voltage_high": 0.30,
            "binding_constraint_share_voltage_low": 0.0,
            "binding_constraint_share_none": 0.50,
        },
        {
            "scenario": "high_pv_100pct",
            "controller": "dt_guardian",
            "binding_constraint_share_thermal": 0.0,
            "binding_constraint_share_ageing": 0.0,
            "binding_constraint_share_reverse_flow": 0.0,
            "binding_constraint_share_voltage_high": 0.0,
            "binding_constraint_share_voltage_low": 0.0,
            "binding_constraint_share_none": 1.0,
        },
    ]
    path = tmp_path / "headline.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def test_summarize_computes_dominant_active_and_all_nan(tmp_path):
    csv_path = _sample_headline(tmp_path)
    frame = pd.read_csv(csv_path)
    frame.loc[len(frame)] = {
        "scenario": "missing_network",
        "controller": "no_control",
        **dict.fromkeys(BC.SHARE_COLUMNS, math.nan),
    }

    per_cell, by_ctrl = BC.summarize(frame)
    assert list(per_cell["dominant_constraint"]) == [
        "thermal",
        "ageing",
        "voltage_high",
        "none",
        "unavailable",
    ]
    assert per_cell.loc[0, "active_constraint_share"] == pytest.approx(0.40)
    assert per_cell.loc[3, "active_constraint_share"] == pytest.approx(0.0)
    assert math.isnan(per_cell.loc[4, "active_constraint_share"])

    ctrl_map = by_ctrl.set_index("controller")
    assert ctrl_map.loc["no_control", "scenarios_n"] == 3
    assert ctrl_map.loc["dt_guardian", "scenarios_n"] == 2
    assert ctrl_map.loc["dt_guardian", "dominant_constraint"] == "ageing"


def test_summarize_rejects_missing_columns():
    bad = pd.DataFrame([{"scenario": "smoke", "controller": "no_control"}])
    with pytest.raises(ValueError, match="missing required columns"):
        BC.summarize(bad)


def test_build_and_write_outputs_are_deterministic_and_propagate_version(tmp_path):
    csv_path = _sample_headline(tmp_path)
    manifest_v2 = tmp_path / "manifest.json"
    manifest_v2.write_text(json.dumps({"results_version": RESULTS_VERSION}), encoding="utf-8")

    out_a = tmp_path / "out_a"
    out_b = tmp_path / "out_b"
    written_a = BC.write_outputs(csv_path, out_a, manifest_path=manifest_v2)
    written_b = BC.write_outputs(csv_path, out_b, manifest_path=manifest_v2)

    assert written_a["csv"].read_text(encoding="utf-8") == written_b["csv"].read_text(encoding="utf-8")
    assert written_a["md"].read_text(encoding="utf-8") == written_b["md"].read_text(encoding="utf-8")
    assert written_a["png"].stat().st_size > 1000

    manifest = json.loads(written_a["manifest"].read_text(encoding="utf-8"))
    assert manifest["results_version"] == RESULTS_VERSION
    assert set(manifest["outputs"]) == {
        "binding_constraints.csv",
        "binding_constraints.md",
        "binding_constraints.png",
    }
    md_text = written_a["md"].read_text(encoding="utf-8")
    assert "SYNTHETIC" in md_text
    assert "lumped LV feeder proxy" in md_text

    # Stale or missing source manifest omits results_version.
    stale_manifest = tmp_path / "stale.json"
    stale_manifest.write_text(json.dumps({"results_version": "results-v1"}), encoding="utf-8")
    _, _, manifest_stale, _ = BC.build(csv_path, manifest_path=stale_manifest)
    assert "results_version" not in manifest_stale
    _, _, manifest_none, _ = BC.build(csv_path, manifest_path=tmp_path / "absent.json")
    assert "results_version" not in manifest_none


def test_cli_generates_binding_constraints_bundle(tmp_path):
    csv_path = _sample_headline(tmp_path)
    out_dir = tmp_path / "cli_out"
    proc = subprocess.run(
        [
            sys.executable,
            str(repo_root() / "scripts" / "binding_constraints_report.py"),
            "--headline",
            str(csv_path),
            "--manifest",
            str(tmp_path / "missing.json"),
            "--out",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "binding_constraints.csv" in proc.stdout
    for name in (
        "binding_constraints.csv",
        "binding_constraints.md",
        "binding_constraints.png",
        "binding_constraints_manifest.json",
    ):
        assert (out_dir / name).is_file()


def test_build_uses_actual_repo_git_provenance_and_propagates_dirty(tmp_path, monkeypatch):
    csv_path = _sample_headline(tmp_path)
    src_manifest = tmp_path / "manifest.json"
    src_manifest.write_text(
        json.dumps({"results_version": RESULTS_VERSION, "git_sha": "0" * 40, "git_dirty": False}),
        encoding="utf-8",
    )

    monkeypatch.setattr(BC, "_git_state", lambda: ("f" * 40, True))
    _, _, manifest_dirty_repo, _ = BC.build(csv_path, manifest_path=src_manifest)
    assert manifest_dirty_repo["git_sha"] == "f" * 40
    assert manifest_dirty_repo["git_dirty"] is True
    assert manifest_dirty_repo["source_manifest_git_sha"] == "0" * 40

    src_manifest.write_text(
        json.dumps({"results_version": RESULTS_VERSION, "git_sha": "0" * 40, "git_dirty": True}),
        encoding="utf-8",
    )
    monkeypatch.setattr(BC, "_git_state", lambda: ("a" * 40, False))
    _, _, manifest_dirty_src, _ = BC.build(csv_path, manifest_path=src_manifest)
    assert manifest_dirty_src["git_sha"] == "a" * 40
    assert manifest_dirty_src["git_dirty"] is True
