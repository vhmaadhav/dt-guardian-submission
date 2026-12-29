"""Validation policy checks using tiny frames and simulated runtimes; no MILP runs."""

import gzip
import hashlib
import json
from types import SimpleNamespace

import pandas as pd
import pytest
from regression_artifacts import write_regression_candidate
from simulator import test_base_regression as base_checks
from simulator import test_run as runtime_checks


def test_candidate_is_exported_with_diff_and_provenance_without_accepting_it(tmp_path, monkeypatch):
    monkeypatch.setenv("DTG_REGRESSION_CANDIDATES_DIR", str(tmp_path))
    old = "timestamp,power\na,1\n"
    new = "timestamp,power\na,2\n"
    write_regression_candidate("example", old, new)
    assert gzip.decompress((tmp_path / "example.csv.gz").read_bytes()).decode() == new
    assert "-a,1\n+a,2" in (tmp_path / "example.diff").read_text()
    metadata = json.loads((tmp_path / "example.json").read_text())
    assert metadata["accepted"] is False
    assert metadata["baseline_sha256"] == hashlib.sha256(old.encode()).hexdigest()
    assert metadata["candidate_sha256"] == hashlib.sha256(new.encode()).hexdigest()
    assert len(metadata["git_sha"]) == 40


def test_export_does_nothing_unless_requested(tmp_path, monkeypatch):
    monkeypatch.delenv("DTG_REGRESSION_CANDIDATES_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    write_regression_candidate("example", "a", "b")
    assert list(tmp_path.iterdir()) == []


def test_fixture_mismatch_still_fails_and_keeps_committed_pin(tmp_path, monkeypatch):
    pins = tmp_path / "pins"
    pins.mkdir()
    pin = pins / "example.csv.gz"
    pd.DataFrame({"power": [1.0]}, index=["a"]).to_csv(pin)
    before = pin.read_bytes()
    monkeypatch.setattr(base_checks, "FIXTURES", pins)
    monkeypatch.setattr(
        base_checks,
        "run_scenario",
        lambda *a, **k: SimpleNamespace(timeseries=pd.DataFrame({"power": [2.0]}, index=["a"])),
    )
    artifacts = tmp_path / "artifacts"
    monkeypatch.setenv("DTG_REGRESSION_CANDIDATES_DIR", str(artifacts))
    with pytest.raises(AssertionError):
        base_checks._assert_identical("example", {})
    assert pin.read_bytes() == before
    assert (artifacts / "base_example.csv.gz").exists()


@pytest.mark.parametrize(
    "runtime,budget,passes",
    [
        (26.53, None, True),
        (26.53, "10", False),
        (26.53, "30", True),
        (0, None, False),
        (float("nan"), None, False),
        (1, "-1", False),
    ],
)
def test_runtime_gate_uses_only_an_explicit_machine_budget(runtime, budget, passes, monkeypatch):
    monkeypatch.delenv("DTG_HEATWAVE_MAX_RUNTIME_S", raising=False)
    if budget is not None:
        monkeypatch.setenv("DTG_HEATWAVE_MAX_RUNTIME_S", budget)
    monkeypatch.setattr(
        runtime_checks,
        "run_scenario",
        lambda *a, **k: SimpleNamespace(timeseries=range(13 * 96), manifest={"runtime_s": runtime}),
    )
    recorded = {}
    if passes:
        runtime_checks.test_heatwave_runtime(lambda key, value: recorded.update({key: value}))
        assert recorded["heatwave_runtime_s"] == runtime
    else:
        with pytest.raises(AssertionError):
            runtime_checks.test_heatwave_runtime(lambda *a: None)


def test_worker_count_mismatch_exports_complete_evidence_and_still_fails(tmp_path, monkeypatch):
    from experiments import test_headline as checks

    one = [
        {
            "scenario": "invented",
            "controller": "example",
            "solver_status_counts": {"optimal": 2},
            "metrics": {"jain": float("nan")},
        }
    ]
    three = [
        {
            "scenario": "invented",
            "controller": "example",
            "solver_status_counts": {"fallback_greedy": 2},
            "metrics": {"jain": float("nan")},
        }
    ]
    runs = iter([one, three])
    csvs = iter(
        [
            "scenario,controller,metric\ninvented,example,1\n",
            "scenario,controller,metric\ninvented,example,2\n",
        ]
    )
    monkeypatch.setenv("DTG_REGRESSION_CANDIDATES_DIR", str(tmp_path))
    monkeypatch.setattr(checks.H, "build_cells", lambda **_: [])
    monkeypatch.setattr(checks.H, "run_grid", lambda *_: next(runs))
    monkeypatch.setattr(checks.H, "headline_csv", lambda _: next(csvs))
    with pytest.raises(AssertionError):
        checks.test_fast_grid_bytes_do_not_depend_on_worker_count(tmp_path / "original-test")
    out = tmp_path / "grid-worker-count"
    meta = json.loads((out / "review.json").read_text())
    assert meta["accepted"] is False
    assert meta["changes"] == [
        {
            "scenario": "invented",
            "controller": "example",
            "column": "metric",
            "workers1": "1",
            "workers3": "2",
        }
    ]
    assert meta["results"]["workers1"][0]["solver_status_counts"] == {"optimal": 2}
    assert meta["results"]["workers3"][0]["solver_status_counts"] == {"fallback_greedy": 2}
    assert meta["results"]["workers1"][0]["metrics"]["jain"] is None
    assert gzip.decompress((out / "workers1.csv.gz").read_bytes()).decode().endswith(",1\n")
    assert gzip.decompress((out / "workers3.csv.gz").read_bytes()).decode().endswith(",2\n")


def test_worker_export_is_opt_in(tmp_path, monkeypatch):
    from regression_artifacts import write_grid_worker_comparison

    monkeypatch.delenv("DTG_REGRESSION_CANDIDATES_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    write_grid_worker_comparison([], [], "", "")
    assert list(tmp_path.iterdir()) == []


def test_grid_trace_retains_full_step_and_event_evidence_without_changing_inputs(tmp_path, monkeypatch):
    from dtg.experiments import headline as H
    from dtg.simulator.events import Event

    monkeypatch.setenv("DTG_GRID_TRACE_DIR", str(tmp_path))
    cell = H.Cell("invented", "example", {"seed": 1})
    frame = pd.DataFrame(
        {"solver_status": ["fallback_greedy"], "power": [1.25]},
        index=pd.date_range("2024-01-01", periods=1, tz="Asia/Kolkata"),
    )
    before = frame.copy(deep=True)
    events = [Event(frame.index[0], "OPTIMISER_FALLBACK", {"reason": "invented test timeout"})]
    result = SimpleNamespace(timeseries=frame, events=events, manifest={"synthetic": True})
    H._write_grid_trace(cell, result, {"scenario": "invented", "controller": "example"})
    folders = list(tmp_path.iterdir())
    assert len(folders) == 1
    assert "fallback_greedy" in gzip.decompress((folders[0] / "timeseries.csv.gz").read_bytes()).decode()
    assert "invented test timeout" in gzip.decompress((folders[0] / "events.jsonl.gz").read_bytes()).decode()
    assert json.loads((folders[0] / "cell.json").read_text())["manifest"] == {"synthetic": True}
    pd.testing.assert_frame_equal(frame, before)
    assert result.events == events


def test_grid_trace_environment_is_restored_after_exception(tmp_path, monkeypatch):
    import os

    from regression_artifacts import grid_worker_trace

    monkeypatch.setenv("DTG_REGRESSION_CANDIDATES_DIR", str(tmp_path))
    monkeypatch.setenv("DTG_GRID_TRACE_DIR", "prior-value")
    with pytest.raises(RuntimeError), grid_worker_trace("workers1"):
        assert os.environ["DTG_GRID_TRACE_DIR"] == str(tmp_path / "grid-worker-count/workers1")
        raise RuntimeError("invented failure")
    assert os.environ["DTG_GRID_TRACE_DIR"] == "prior-value"
