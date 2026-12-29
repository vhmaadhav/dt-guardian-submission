"""Heat-resilience report generation on a tiny hand-built pair (no scenario runs)."""

from __future__ import annotations

import copy

import numpy as np
import pandas as pd
import pytest
import yaml

from dtg.config import repo_root
from dtg.experiments.heat_resilience import (
    STEP_H,
    build,
    render_csv,
    rows,
    summarise,
    validate_pair,
)
from dtg.schema import STEP, TZ
from dtg.simulator.events import Event
from dtg.simulator.heat_alert import parse_heat_alert
from dtg.simulator.run import RunResult

N = 96 * 2


def _index() -> pd.DatetimeIndex:
    return pd.date_range("2024-05-28", periods=N, freq=STEP, tz=TZ, name="timestamp")


def fake_run(
    *,
    name: str,
    alert_days: int = 0,
    level: str = "red",
    critical_served=8.0,
    critical_unserved=0.0,
    soc=0.8,
    headroom=200.0,
    applied=None,
    vulnerable_kwh=0.0,
    why_alert=0,
    include_heat_alert: bool = True,
) -> RunResult:
    """A two-day toy run with exactly the columns the report reads. Values are fixed test inputs."""
    index = _index()
    alert = np.zeros(N, dtype=bool)
    alert[: 96 * alert_days] = True
    applied_values = headroom if applied is None else applied
    data = {
        "heat_alert": alert,
        "critical_served_kw": np.full(N, float(critical_served)),
        "critical_unserved_kw": np.full(N, float(critical_unserved)),
        "bess_soc": np.full(N, float(soc)),
        "headroom_kva": np.full(N, float(headroom)),
        "headroom_kva_applied": np.full(N, float(applied_values)),
        "curtailed_kw": np.full(N, 1.0),
        "dt_kva": np.full(N, 120.0),
    }
    frame = pd.DataFrame(data, index=index)
    if not include_heat_alert:
        frame = frame.drop(columns=["heat_alert"])
    events = [
        Event(
            index[0],
            "ACTION",
            {
                "load_id": "HH-001-AC",
                "kind": "curtail",
                "kw": 1.0,
                "tier": "T2",
                "why": "HH-001-AC · T2 · heat alert: margin · -1.0 kVA",
                "realised_kw": 0.0,
            },
        )
        for _ in range(why_alert)
    ]
    meta = pd.DataFrame(
        [
            {"id": "HH-001-AC", "tier": "T2", "vulnerable": True},
            {"id": "HH-002-AC", "tier": "T2", "vulnerable": False},
        ]
    )
    circuits = pd.DataFrame(
        [
            {
                "load_id": "HH-001-AC",
                "tier": "T2",
                "curtailed_min": 30.0,
                "curtailed_kwh": vulnerable_kwh,
                "max_continuous_min": 15.0,
                "max_daily_min": 30.0,
            },
            {
                "load_id": "HH-002-AC",
                "tier": "T2",
                "curtailed_min": 60.0,
                "curtailed_kwh": 9.0,
                "max_continuous_min": 15.0,
                "max_daily_min": 60.0,
            },
        ]
    )
    manifest = {
        "scenario": {"name": name},
        "seed": 20261207,
        "config_sha256": "config-abc",
        "git_sha": "deadbeef",
        "git_dirty": False,
        "n_steps": N,
        "heat_alert": (
            {
                "configured": True,
                "dates": ["2024-05-28"],
                "levels": {"2024-05-28": level},
                "source": "manual — unit test",
                "file": None,
                "headroom_factor": 0.9,
                "bess_reserve_extra": 0.15,
                "cooling_centre_kw": 3.0,
            }
            if include_heat_alert and alert_days
            else None
        ),
    }
    return RunResult(
        timeseries=frame,
        events=events,
        manifest=manifest,
        summary={},
        out_path=None,
        load_tables={"loads_meta": meta, "curtailment_by_load": circuits},
    )


@pytest.fixture()
def pair() -> tuple[RunResult, RunResult]:
    alert = fake_run(
        name="heatwave_alert_2024",
        alert_days=1,
        critical_unserved=2.0,
        soc=0.55,
        headroom=200.0,
        applied=180.0,
        vulnerable_kwh=0.0,
        why_alert=7,
    )
    no_alert = fake_run(
        name="heatwave_alert_2024_noalert",
        alert_days=0,
        critical_unserved=0.0,
        soc=0.55,
        headroom=200.0,
        applied=200.0,
        vulnerable_kwh=4.0,
        why_alert=0,
    )
    return alert, no_alert


def test_summarise_exact_values(pair):
    alert, no_alert = pair
    a, b = summarise(alert), summarise(no_alert)
    assert a["heat_alert_steps"] == 96
    assert a["heat_alert_hours"] == pytest.approx(24.0)
    assert a["critical_unserved_kwh"] == pytest.approx(2.0 * N * STEP_H)
    assert a["critical_bus_availability_pct"] == pytest.approx(100 * 8.0 / 10.0)
    assert a["critical_protected_alert_h"] == 0.0  # unserved > 0 on every alert step
    assert a["vulnerable_cooling_circuits_n"] == 1.0
    assert a["vulnerable_cooling_curtailed_kwh"] == 0.0
    assert a["bess_soc_floor"] == pytest.approx(0.55)
    assert a["bess_soc_floor_alert"] == pytest.approx(0.55)
    assert a["headroom_factor_used"] == pytest.approx(0.9)
    assert a["why_records_heat_alert_n"] == 7.0
    assert b["heat_alert_steps"] == 0
    assert b["critical_protected_alert_h"] == 0.0
    assert b["vulnerable_cooling_curtailed_kwh"] == 4.0
    assert np.isnan(b["headroom_factor_used"])  # no alert steps, no ratio, not a fake 1.0


def test_missing_heat_alert_column_is_an_explicit_error():
    run = fake_run(name="old", include_heat_alert=False)
    with pytest.raises(ValueError, match="heat_alert"):
        summarise(run)


def test_rows_and_csv_are_alert_minus_no_alert(pair):
    alert, no_alert = pair
    table = rows(alert, no_alert)
    by_key = {row["metric"]: row for row in table}
    assert by_key["critical_unserved_kwh"]["delta"] == pytest.approx(2.0 * N * STEP_H)
    assert by_key["vulnerable_cooling_curtailed_kwh"]["delta"] == pytest.approx(-4.0)
    assert by_key["why_records_heat_alert_n"]["delta"] == pytest.approx(7.0)
    csv_text = render_csv(table)
    assert csv_text.splitlines()[0] == "metric,label,unit,alert,no_alert,delta"
    assert csv_text == render_csv(rows(alert, no_alert))  # deterministic
    assert csv_text.count("\n") == len(table) + 1


def test_build_returns_markdown_csv_and_manifest(pair):
    alert, no_alert = pair
    markdown, csv_text, manifest = build(alert, no_alert)
    assert "SYNTHETIC" in markdown
    assert "No mortality" in markdown or "no mortality" in markdown
    assert "2024-05-28" in markdown
    assert "manual — unit test" in markdown
    assert manifest["synthetic"] is True
    assert manifest["no_mortality_claim"] is True
    assert manifest["pair"] == {"alert": "heatwave_alert_2024", "no_alert": "heatwave_alert_2024_noalert"}
    assert set(manifest["outputs"]) == {"heat_resilience.md", "heat_resilience.csv"}
    assert len(manifest["outputs"]["heat_resilience.md"]) == 64
    assert csv_text and markdown.endswith("\n")


def test_alert_run_without_manifest_block_is_rejected():
    run = fake_run(name="alert", alert_days=0)
    other = fake_run(name="twin", alert_days=0)
    with pytest.raises(ValueError, match="heat_alert manifest"):
        build(run, other)


def _scenario(name: str) -> dict:
    return yaml.safe_load((repo_root() / "scenarios" / f"{name}.yaml").read_text(encoding="utf-8"))


def test_committed_pair_is_a_valid_twin():
    alert = _scenario("heatwave_alert_2024")
    twin = _scenario("heatwave_alert_2024_noalert")
    validate_pair(alert, twin)
    changed = copy.deepcopy(twin)
    changed["seed"] = 1
    with pytest.raises(ValueError, match="differs outside"):
        validate_pair(alert, changed)


def test_committed_scenarios_parse_the_heat_alert_input():
    alert = parse_heat_alert(_scenario("heatwave_alert_2024"))
    assert alert is not None
    assert [day.isoformat() for day in alert.dates] == [
        "2024-05-28",
        "2024-05-29",
        "2024-05-30",
        "2024-05-31",
    ]
    assert set(alert.levels.values()) == {"red"}
    assert parse_heat_alert(_scenario("heatwave_alert_2024_noalert")) is None
