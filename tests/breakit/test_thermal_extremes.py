"""Break-it: 40-48 degC design days must not turn into silent thermal overloads (#59).

Documented behaviour (``docs/technical-contract.md``, "Thermal operating criterion"):
    "Normal cyclic loading: hot-spot <= 120 degC, top-oil <= 105 degC, current <= 1.5 pu."
    "Long-time emergency (only to protect T0/T1; logged and escalated): hot-spot <= 140 degC..."
``docs/safety.md`` adds:
    "Remaining violations are accepted only with an explicit INSUFFICIENT_FLEX escalation; the
    controller cannot guarantee thermal safety when uncontrollable demand exceeds capacity."
The headroom is asset-capped (``current_max_pu * rating``); it is never assumed infinite.
"""

import pytest


@pytest.mark.parametrize("case", ["thermal_40c", "thermal_44c"])
def test_40c_and_44c_design_days_stay_inside_the_normal_criterion(breakit, case):
    """40-44 degC design days are inside the normal envelope, so the plan must verify as safe."""
    result = breakit(case)
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.mode == "normal"  # explicit expected mode
    assert observation.metrics["thermal_ok"] is True
    assert observation.metrics["max_forecast_hot_spot_c"] <= 120.0
    assert observation.metrics["max_forecast_top_oil_c"] <= 105.0
    assert observation.metrics["max_planned_kva"] <= observation.metrics["headroom_cap_kva"] + 0.5
    assert observation.metrics["valid_actions"] is True
    assert observation.metrics["t0_actions"] == 0
    assert observation.metrics["max_headroom_kva"] <= observation.metrics["headroom_cap_kva"] + 0.5


@pytest.mark.slow
def test_48c_scaled_escalates_instead_of_silently_violating(breakit):
    """48 degC with household_scale=1.1 is physically beyond the normal criterion.

    The documented answer is a plan that stays inside the criterion or an explicit
    INSUFFICIENT_FLEX escalation -- never a plan that quietly reports success while the twin
    runs at 165 degC.
    """
    result = breakit("thermal_48c_scaled")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.mode in {"normal", "escalate"}
    assert observation.metrics["baseline_max_hot_spot_c"] > 120.0  # the stress is real
    if observation.mode == "normal":
        assert observation.metrics["thermal_ok"] is True
        assert observation.metrics["max_forecast_hot_spot_c"] <= 120.0
    else:
        assert observation.metrics["thermal_ok"] is False
        assert "INSUFFICIENT_FLEX" in observation.metrics["escalation_codes"]
    assert observation.metrics["valid_actions"] is True
    assert observation.metrics["t0_actions"] == 0
    assert observation.metrics["t1_actions"] == 0


def test_no_case_assumes_infinite_headroom(breakit):
    """Every controller case's headroom is capped by the configured current limit."""
    for name in ("thermal_40c", "thermal_44c"):
        observation = breakit(name).observation
        cap = observation.metrics["headroom_cap_kva"]
        assert cap == pytest.approx(1.5 * 200.0)  # 1.5 pu of the 200 kVA asset
        assert 0.0 <= observation.metrics["max_headroom_kva"] <= cap + 0.5
