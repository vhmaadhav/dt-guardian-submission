"""The reserve report must separate historical inputs, paired designs and unserved energy."""

import hashlib
import json
import shutil

import pytest

from dtg.config import repo_root
from dtg.experiments.reserve_report import render, verify_replay
from dtg.experiments.reserve_study import verify

RESULTS = repo_root() / "results" / "reserve"


def test_evidence_is_complete_and_report_has_no_untracked_numbers():
    assert verify(RESULTS) == 224
    assert len(verify_replay(RESULTS)) == 40
    assert render(RESULTS) == (RESULTS / "summary.md").read_text()


@pytest.mark.parametrize("filename", ["samples.csv", "paired.csv", "worlds.json", "replay.csv"])
def test_changed_files_are_rejected_even_when_headers_and_dimensions_match(tmp_path, filename):
    shutil.copytree(RESULTS, tmp_path / "copy")
    folder = tmp_path / "copy"
    path = folder / filename
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="checksum"):
        render(folder)


def test_replay_rejects_impossible_gap_even_with_updated_hash(tmp_path):
    folder = tmp_path / "copy"
    shutil.copytree(RESULTS, folder)
    path = folder / "replay.csv"
    lines = path.read_text().splitlines()
    values = lines[1].split(",")
    values[lines[0].split(",").index("dt_guardian_gap_kwh")] = "-5.0"
    lines[1] = ",".join(values)
    path.write_text("\n".join(lines) + "\n")
    manifest = folder / "replay_manifest.json"
    meta = json.loads(manifest.read_text())
    meta["sha256"]["replay.csv"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="replay"):
        verify_replay(folder)


def test_thermal_bound_rejects_assumptions_that_break_the_proof():
    from dataclasses import replace

    from dtg.experiments.reserve_report import direct_load_floor
    from dtg.experiments.reserve_study import worlds
    from dtg.simulator.run import ScenarioRun

    spec = next(s for s in worlds() if s["name"] == "legacy_dt")
    run = ScenarioRun(spec)
    assert direct_load_floor(run) == pytest.approx(113.94315, abs=0.001)
    run.params = replace(run.params, k21=2)
    with pytest.raises(ValueError, match="bound"):
        direct_load_floor(run)
    with pytest.raises(ValueError, match="bound"):
        direct_load_floor(ScenarioRun({**spec, "bess_kwh": 30}))
