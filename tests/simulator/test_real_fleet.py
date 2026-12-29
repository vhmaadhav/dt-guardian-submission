"""Tiny data-only fleet regressions; raw ingestion and simulations belong on Kaggle."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions
from dtg.schema import TZ
from dtg.simulator.real_fleet import build_profiles, load_profile, session_summary, write_profiles

FIXTURE = Path(__file__).parents[1] / "fixtures/real_fleet/half_hour_kwh.csv"


def small_profiles():
    return build_profiles(
        pd.read_csv(FIXTURE, index_col=0, parse_dates=True), households_per_dt=2, dts=3, seed=7
    )


def test_cohorts_are_disjoint_seeded_complete_and_energy_conserving():
    profiles, manifest = small_profiles()
    ids = [x for group in manifest["cohorts"].values() for x in group]
    assert len(ids) == len(set(ids)) == 6
    assert "bad" not in ids
    assert manifest["rejected_households"] == 1
    pd.testing.assert_frame_equal(profiles, small_profiles()[0])
    source = pd.read_csv(FIXTURE, index_col=0, parse_dates=True).drop(columns="bad")
    assert profiles.sum().sum() * 0.25 == source.sum().sum()
    np.testing.assert_array_equal(profiles.to_numpy()[::2], profiles.to_numpy()[1::2])
    assert manifest["rescaling"] is False


def test_insufficient_complete_households_are_rejected_without_reuse():
    data = pd.read_csv(FIXTURE, index_col=0, parse_dates=True)
    with pytest.raises(ValueError, match="disjoint"):
        build_profiles(data, households_per_dt=3, dts=3)
    data.loc[data.index[0], "h0"] = -1
    with pytest.raises(ValueError, match="only 5"):
        build_profiles(data, households_per_dt=2, dts=3)


def test_hash_clock_mapping_and_missing_coverage_are_enforced(tmp_path, monkeypatch):
    path = tmp_path / "profiles.csv.gz"
    profiles, manifest = small_profiles()
    write_profiles(profiles, manifest, path)
    monkeypatch.setenv("DTG_FLEET_PROFILES", str(path))
    cfg = load_assumptions()
    cfg["loads"]["real_fleet_member"] = {"value": "dt0"}
    index = pd.date_range("2025-05-15", periods=8, freq="15min", tz=TZ)
    selected, info = load_profile(index, cfg)
    assert selected.index.equals(index)
    assert info["households_per_dt"] == 2 and info["member"] == "dt0"
    with pytest.raises(ValueError, match="cover"):
        load_profile(index + pd.Timedelta(days=1), cfg)
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(ValueError, match="hash"):
        load_profile(index, cfg)


def test_overlapping_cohort_manifest_is_refused(tmp_path, monkeypatch):
    profiles, manifest = small_profiles()
    manifest["cohorts"]["dt1"][0] = manifest["cohorts"]["dt0"][0]
    path = tmp_path / "profiles.csv.gz"
    write_profiles(profiles, manifest, path)
    monkeypatch.setenv("DTG_FLEET_PROFILES", str(path))
    with pytest.raises(ValueError, match="disjoint"):
        load_profile(pd.date_range("2025-05-15", periods=1, tz=TZ), load_assumptions())


def test_session_summary_discloses_invalid_and_physically_inconsistent_rows():
    frame = pd.DataFrame(
        {
            "session_start": ["2024-01-01T01:00Z"] * 3,
            "session_end": ["2024-01-01T03:00Z", "2024-01-01T00:00Z", "2024-01-01T02:00Z"],
            "energy_kwh": [2, 1, 5],
            "peak_power_kw": [2, 1, 1],
        }
    )
    result = session_summary(frame)
    assert result["valid_sessions"] == 2 and result["rejected_sessions"] == 1
    assert result["energy_above_peak_times_dwell_count"] == 1
    assert result["energy_kwh"]["0.5"] == 3.5


def test_opt_in_load_wiring_preserves_overlays_and_synthetic_default(tmp_path, monkeypatch):
    from copy import deepcopy

    from dtg.simulator.loads import generate_loads
    from dtg.simulator.run import resolve

    profiles, manifest = small_profiles()
    path = tmp_path / "profiles.csv.gz"
    write_profiles(profiles, manifest, path)
    monkeypatch.setenv("DTG_FLEET_PROFILES", str(path))
    index = pd.date_range("2025-05-15", periods=8, freq="15min", tz=TZ)
    ambient = pd.Series(35.0, index=index)
    cfg = load_assumptions()
    original = generate_loads(index, ambient, cfg, 7)
    explicit = deepcopy(cfg)
    explicit["loads"]["base_source"]["value"] = "synthetic"
    pd.testing.assert_frame_equal(original.p_kw, generate_loads(index, ambient, explicit, 7).p_kw)
    _, real_cfg, _ = resolve({"loads": {"base_source": "real_fleet", "real_fleet_member": "dt0"}})
    actual = generate_loads(index, ambient, real_cfg, 7)
    overlay = [
        c
        for c in original.p_kw
        if c.endswith("-AC") or c.startswith(("EV-", "PUMP-")) or c in ("CLINIC", "TELECOM", "LIGHTING")
    ]
    pd.testing.assert_frame_equal(original.p_kw[overlay], actual.p_kw[overlay])
    assert not actual.meta.load_class.eq("shop").any()
    real_ids = actual.meta.loc[actual.meta.load_class.eq("real_fleet_base"), "id"]
    assert len(real_ids) == 3
    np.testing.assert_allclose(actual.p_kw[real_ids].sum(axis=1), profiles.filter(like="dt0_").sum(axis=1))
    assert not actual.meta.loc[actual.meta.load_class.eq("real_fleet_base"), "consent"].any()
    assert actual.provenance["label"] == "London load shape × Lucknow climate"
    assert original.provenance == {}


def test_fleet_grid_is_opt_in_and_separately_versioned(monkeypatch):
    from dtg.experiments import headline as H

    monkeypatch.delenv("RESULTS_FLEET", raising=False)
    default = H.grid_spec(fast=False)
    assert not any(name.startswith("fleet_") for name in default["scenarios"])
    assert default["results_version"] == "results-v2"
    monkeypatch.setenv("RESULTS_FLEET", "1")
    grid = H.grid_spec(fast=False, headline_forecaster="scenario")
    assert len(grid["scenarios"]) == 6
    assert grid["results_version"] == "results-v2-fleet"
    assert len(H.grid_cells(grid)) == 6 * len(H.CONTROLLERS)
    assert all(cell.spec["loads"]["base_source"] == "real_fleet" for cell in H.grid_cells(grid))
    with pytest.raises(ValueError, match="RESULTS_FAST"):
        H.grid_spec(fast=True)


def test_arrow_reader_uses_half_hour_values_and_rejects_other_frequencies(tmp_path):
    import datetime as dt

    from dtg.simulator.real_fleet import read_arrow_households

    pa = pytest.importorskip("pyarrow", reason="optional fleet extra; full lane environment includes it")
    path = tmp_path / "tiny.arrow"

    def write(freq):
        table = pa.table(
            {
                "item_id": ["tiny-household"],
                "start": [dt.datetime(2013, 5, 15)],
                "freq": [freq],
                "target": [[0.5, 1.0, 1.5, 2.0]],
            }
        )
        with pa.OSFile(str(path), "wb") as out, pa.ipc.new_stream(out, table.schema) as writer:
            writer.write_table(table)

    write("30T")
    frame = read_arrow_households([path], "2013-05-15", "2013-05-15 02:00")
    np.testing.assert_array_equal(frame["tiny-household"], [0.5, 1.0, 1.5, 2.0])
    with pytest.raises(ValueError, match="duplicate household"):
        read_arrow_households([path, path], "2013-05-15", "2013-05-15 02:00")
    write("h")
    with pytest.raises(ValueError, match="half-hour"):
        read_arrow_households([path], "2013-05-15", "2013-05-15 02:00")


def test_preparation_writes_audited_profiles_and_shape_table_from_tiny_inputs(tmp_path, monkeypatch):
    import datetime as dt
    import importlib.util
    from types import SimpleNamespace

    from dtg.simulator.real_fleet import sha256

    pa = pytest.importorskip("pyarrow", reason="optional fleet extra")
    spec = importlib.util.spec_from_file_location(
        "fleet_prepare", Path(__file__).parents[2] / "scripts/prepare_real_fleet.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    arrow = tmp_path / "tiny.arrow"
    table = pa.table(
        {
            "item_id": [f"fixture-{i}" for i in range(1020)],
            "start": [dt.datetime(2013, 5, 29)] * 1020,
            "freq": ["30min"] * 1020,
            "target": [[0.25] * 4] * 1020,
        }
    )
    with pa.OSFile(str(arrow), "wb") as out, pa.ipc.new_stream(out, table.schema) as writer:
        writer.write_table(table)
    sessions = tmp_path / "sessions.csv"
    pd.DataFrame(
        {
            "session_start": ["2024-01-01T00:00Z"],
            "session_end": ["2024-01-01T02:00Z"],
            "energy_kwh": [1.0],
            "peak_power_kw": [1.0],
        }
    ).to_csv(sessions, index=False)
    requests = SimpleNamespace(
        arrival=pd.Series(pd.to_datetime(["2025-05-01T00:00Z"])),
        departure=pd.Series(pd.to_datetime(["2025-05-01T02:00Z"])),
        energy_kwh=pd.Series([1.0]),
        charger_kw=pd.Series([1.0]),
    )
    monkeypatch.setattr(module, "_ev_block", lambda *a: (None, requests, None))
    assets = [
        {
            "repo": "synthetic-fixture",
            "revision": "test",
            "path": p.name,
            "sha256": sha256(p),
            "bytes": p.stat().st_size,
            "local_path": str(p),
            "role": role,
        }
        for p, role in [(arrow, "households"), (sessions, "ev_sessions")]
    ]
    sources = {
        "assets": assets,
        "lcl_original_licence": "synthetic test fixture",
        "lcl_primary_source": "synthetic test fixture",
    }
    out = tmp_path / "prepared"
    manifest = module.prepare(sources, out, start="2013-05-29", end="2013-05-29 02:00")
    assert manifest["households_per_dt"] == 340 and len(manifest["cohorts"]) == 3
    profiles = pd.read_csv(out / "profiles.csv.gz", index_col=0)
    assert len(profiles) == 8
    np.testing.assert_allclose(profiles.sum(axis=1), 3 * 340 * 0.5)
    assert (out / "ev_shape.md").exists() and (out / "ev_shape.json").exists()
    recorded = __import__("json").loads((out / "profiles.csv.gz.manifest.json").read_text())
    assert recorded["profile_sha256"] == sha256(out / "profiles.csv.gz")
