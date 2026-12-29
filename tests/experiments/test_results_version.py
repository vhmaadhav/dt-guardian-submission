"""Release provenance is attached at fresh generation, never manufactured by rerendering old results."""

from dtg.experiments import headline as H
from dtg.experiments.version import RESULTS_VERSION


def test_new_grid_version_distinguishes_full_fast_and_tuned():
    assert H.grid_spec(fast=False)["results_version"] == RESULTS_VERSION
    assert H.grid_spec(fast=True)["results_version"] == RESULTS_VERSION + "-fast"
    assert H.grid_spec(fast=False, params="tuned")["results_version"] == RESULTS_VERSION + "-tuned"


def test_old_shards_do_not_acquire_a_release_label():
    assert H._params_fields({"params": "default"})["results_version"] is None
    grid = H.grid_spec(fast=False)
    assert H._params_fields(grid)["results_version"] == RESULTS_VERSION


def test_fresh_grid_passes_its_version_to_the_written_manifest(monkeypatch, tmp_path):
    monkeypatch.setattr(H, "run_grid", lambda *args: [])
    captured = {}
    monkeypatch.setattr(H, "write_outputs", lambda results, out, manifest: captured.update(manifest))
    H.run_and_write(H.grid_spec(fast=False), tmp_path, git=("a" * 40, False), allow_dirty=False, workers=1)
    assert captured["results_version"] == RESULTS_VERSION
    assert captured["git_dirty"] is False


def test_p0_cli_writes_distinct_release_and_keeps_rotation_forecaster(monkeypatch, tmp_path):
    import json

    monkeypatch.setenv("RESULTS_P0", "1")
    monkeypatch.delenv("RESULTS_FAST", raising=False)
    monkeypatch.setattr(H, "git_state", lambda root: ("a" * 40, False))
    captured = []

    def fake_run(cells, workers):
        captured.extend(cells)
        return []

    monkeypatch.setattr(H, "run_grid", fake_run)
    assert H.main(["--out", str(tmp_path)]) == 0
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["results_version"] == RESULTS_VERSION + "-p0"
    assert manifest["mode"] == "p0"
    assert len(captured) == 15 * 11
    for cell in captured:
        if cell.controller == "rotation":
            scenario = H.scenario_spec(cell.scenario, fast=False)[1]
            assert cell.spec["forecaster"] == scenario["forecaster"]
    assert any(c.controller == "stochastic_mpc" for c in captured)
    assert H.default_out(tmp_path, False, p0=True) == tmp_path / "results/p0"


def test_p0_shard_merge_preserves_release_without_simulating(monkeypatch, tmp_path):
    import json

    from experiments.test_headline import toy_result

    grid = H.grid_spec(
        fast=False, p0=True, scenarios=("repeated_curtail_5d",), controllers=("no_control", "rotation")
    )

    def fake_run(cells, workers):
        rows = []
        for cell in cells:
            row = toy_result(cell.scenario, cell.controller)
            row.update(
                spec_sha256=H.spec_sha256(cell.spec),
                seed=1,
                config_sha256="toy",
                n_steps=1,
                solver_status_counts={},
                optimiser_fallback_events_n=0,
                runtime_s=0,
            )
            rows.append(row)
        return rows

    monkeypatch.setattr(H, "run_grid", fake_run)
    dirs = [tmp_path / "s0", tmp_path / "s1"]
    for i, directory in enumerate(dirs):
        H.run_shard_and_write(grid, (i, 2), directory, git=("a" * 40, False), allow_dirty=False, workers=1)
    H.merge_shards(dirs, tmp_path / "merged")
    manifest = json.loads((tmp_path / "merged/manifest.json").read_text())
    assert manifest["results_version"] == RESULTS_VERSION + "-p0"
    assert manifest["mode"] == "p0"
    assert manifest["controllers"] == ["no_control", "rotation"]
    assert (
        H.grid_spec(fast=False, p0=True, params="tuned")["results_version"] == RESULTS_VERSION + "-tuned-p0"
    )
