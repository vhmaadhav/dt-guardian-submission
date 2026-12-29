"""Regression for the stepwise runner: key columns and events match the pre-refactor run_scenario outputs.

The fixtures under ``tests/simulator/fixtures`` were written from ``run_scenario`` before it was split into
``ScenarioRun`` steps. Each comparison is exact text (``%.10g``, the runner's float format), so any change
in the plant, thermal, forecast, event or logging path shows up here. ``dt_guardian`` runs the MILP (about
30 s, so it is marked slow.
"""

from pathlib import Path

import pytest
from regression_artifacts import write_regression_candidate

from dtg.simulator.run import run_scenario

FIXTURES = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).resolve().parents[2]
KEY_COLUMNS = [
    "ambient_c",
    "pv_kw",
    "dt_p_kw",
    "dt_q_kvar",
    "dt_kva",
    "top_oil_c",
    "hot_spot_c",
    "loss_of_life_h",
    "bess_soc",
    "bess_p_kw",
    "critical_served_kw",
    "critical_unserved_kw",
    "curtailed_kw",
    "shifted_kw",
    "bau_kva",
    "bau_p_kw",
    "ev_kw",
    "flex_kw",
    "supply_available",
    "fc_p50_kva",
    "tod_price_inr_kwh",
]


@pytest.mark.parametrize(
    "fixture, scenario, headroom",
    [
        ("smoke_no_control", "scenarios/smoke.yaml", False),
        ("hot_evening_no_control", "scenarios/hot_evening.yaml", False),
        ("outage_6h_30kwh_busbar_battery_only", "scenarios/outage_6h_30kwh_busbar.yaml", True),
        pytest.param(
            "smoke_dt_guardian",
            "tests/simulator/fixtures/smoke_dt_guardian.yaml",
            True,
            marks=pytest.mark.slow,
        ),
    ],
)
def test_key_columns_match_pre_refactor_outputs(fixture, scenario, headroom):
    result = run_scenario(str(ROOT / scenario), write=False)
    columns = KEY_COLUMNS + (["headroom_kva"] if headroom else [])
    text = result.timeseries[columns].to_csv(float_format="%.10g")
    baseline = (FIXTURES / f"{fixture}_key.csv").read_text()
    if text != baseline:
        write_regression_candidate(f"runner_{fixture}_key", baseline, text)
    assert text == baseline


def test_smoke_no_control_events_match_pre_refactor_outputs(tmp_path):
    result = run_scenario(str(ROOT / "scenarios/smoke.yaml"), tmp_path)
    assert (result.out_path / "events.jsonl").read_text() == (
        FIXTURES / "smoke_no_control_events.jsonl"
    ).read_text()
