"""Measure the same end-to-end decision path in both cases, separate computation from wall time."""

import pytest

from dtg.experiments.reserve_timing import measure


def test_demo_local_policy_records_each_step_including_the_blackout():
    row = measure("reserve_flex")
    assert row["steps"] == 96
    assert row["status"] == {"rule_based": 80, "no_supply": 16}
    assert row["critical_unserved_kwh"] == pytest.approx(7.75, abs=0.01)
    assert row["cpu_ms"]["median"] > 0
    for kind in ("cpu_ms", "wall_ms"):
        assert row[kind]["median"] <= row[kind]["p95"] <= row[kind]["max"]
    assert row["ev_eligible_sessions"] == 0
