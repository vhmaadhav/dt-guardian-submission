"""The historical MC pairing must survive reconstruction before any comparison is published."""

import hashlib
import json
import shutil

import pytest

from dtg.config import repo_root
from dtg.experiments import reserve_replay as replay
from dtg.experiments.reserve_study import evaluate

SOURCE = repo_root() / "results" / "mc"


def test_reconstructs_committed_draws_without_changing_fixed_scenario_inputs():
    worlds = replay.load_worlds(SOURCE)
    assert [w.sample for w in worlds] == list(range(40))
    assert worlds[-1].spec["seed"] == 1128906812
    first = worlds[0]
    assert first.spec["seed"] == 1429313847
    assert first.spec["overrides"]["bess.p_max_kw"] == 15
    assert first.spec["overrides"]["bess.soc_init"] == 0.539793214898626
    assert first.spec["overrides"]["loads.mc_load_multiplier"] == 0.8895857391707224
    assert first.spec["bess_kwh"] == 30
    assert first.spec["bess_topology"] == "lv_busbar"
    assert first.spec["forecaster"]["name"] == "persistence"


@pytest.mark.parametrize("fault", ["checksum", "draw", "seed", "duplicate", "manifest"])
def test_rejects_corrupt_or_mispaired_historical_inputs(tmp_path, fault):
    folder = tmp_path / "mc"
    shutil.copytree(SOURCE, folder)
    meta = folder / "manifest.json"
    manifest = json.loads(meta.read_text())
    if fault == "manifest":
        manifest["cells"][3]["spec_sha256"] = "0" * 64
    else:
        data = folder / ("draws.csv" if fault == "draw" else "samples.csv")
        lines = data.read_text().splitlines()
        if fault == "duplicate":
            lines[4] = lines[3]
        elif fault == "draw":
            lines[1] = lines[1].replace("0.539793214898626", "0.55")
        else:
            lines[4] = lines[4].replace("1429313847", "1429313848")
        data.write_text("\n".join(lines) + "\n")
        if fault != "checksum":
            manifest["outputs"][data.name] = hashlib.sha256(data.read_bytes()).hexdigest()
    meta.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        replay.load_worlds(folder)


def test_replays_first_world_and_preserves_historical_scores():
    world = replay.load_worlds(SOURCE)[0]
    actual = evaluate((world.spec, "reserve_only"))
    row = replay.compare(world, actual)
    assert row["historical_dt_guardian_eens_kwh"] == 66.69395232554064
    assert row["historical_battery_only_eens_kwh"] == 90.92848837794614
    assert row["minimum_eens_kwh"] == pytest.approx(66.69395232554064)
    assert row["reserve_only_eens_kwh"] == pytest.approx(row["minimum_eens_kwh"])
    assert row["dt_guardian_gap_kwh"] == row["reserve_only_gap_kwh"] == 0.0
    assert row["battery_only_gap_kwh"] == pytest.approx(24.2345360524055)
    for bad in (
        {"seed": 1},
        {"outage_min": 0},
        {"policy": "dt_guardian"},
        {"essential_eens_kwh": float("nan")},
        {"minimum_eens_kwh": 90.0, "essential_eens_kwh": 90.0},
        {"essential_eens_kwh": 80.0},
    ):
        with pytest.raises(ValueError):
            replay.compare(world, {**actual, **bad})


def test_replay_requires_a_clean_source(monkeypatch, tmp_path):
    monkeypatch.setattr(replay, "git_metadata", lambda: {"git_dirty": True})
    monkeypatch.setattr(replay, "load_worlds", lambda: pytest.fail("started on dirty source"))
    with pytest.raises(SystemExit) as exc:
        replay.main(["--out", str(tmp_path)])
    assert exc.value.code == 2
    assert not (tmp_path / "replay.csv").exists()
