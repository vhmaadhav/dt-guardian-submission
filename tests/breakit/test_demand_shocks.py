"""Break-it: demand and forecast shocks (#59).

Documented behaviour:
* ``docs/technical-contract.md``, "Max curtailment": T3 loads are "shifted freely; EV departure
  energy and pump daily run-hours must be met when physically feasible".
* ``docs/technical-contract.md``, "Fail-safe behaviour": "Insufficient flexibility: escalation
  event 'cannot keep DT inside envelope with available flexibility -- reinforcement required'."
* ``docs/technical-contract.md``, "What it does NOT control": "anything without consent".
* ``docs/safety.md``: "T0/T1, behavioural, non-consenting and offline endpoints never become
  decision variables." and "Any predicted excess is escalated."
* The runner exposes ambient-forecast error (``ambient_forecast.bias_c``) but **no PV-forecast
  error knob**. The bad-forecast case therefore uses the supported ambient bias; the missing PV
  knob is recorded as an uncovered gap in ``docs/validation/break_it.md``.
"""

import pytest


@pytest.mark.slow
def test_ev_surge_is_planned_without_a_t0_t1_action(breakit):
    """All 20 vehicles are present with their full daily need at the evening peak."""
    result = breakit("ev_surge")
    assert not result.failures, result.failures
    observation = result.observation
    # On the calibrated load model the surge can exceed the rolling 24 h ageing budget, so the
    # contract allows a verified normal plan or an explicit INSUFFICIENT_FLEX escalation, never a
    # silent violation (docs/technical-contract.md, thermal criterion + fail-safe behaviour).
    assert observation.mode in {"normal", "escalate"}
    assert observation.metrics["present_vehicles"] == 20
    assert observation.metrics["present_with_need"] == 20
    assert observation.metrics["surge_delta_kw"] >= 5.0
    assert observation.metrics["n_ev_actions"] > 0
    if observation.mode == "normal":
        assert observation.metrics["thermal_ok"] is True
    else:
        assert "INSUFFICIENT_FLEX" in observation.metrics["escalation_codes"]
        assert observation.metrics["violations"]
    assert observation.metrics["t0_actions"] == 0
    assert observation.metrics["t1_actions"] == 0
    assert observation.metrics["valid_actions"] is True


@pytest.mark.slow
def test_bad_ambient_forecast_does_not_hide_a_predicted_violation(breakit):
    """A too-cool forecast raises the applied headroom; any predicted violation must be escalated."""
    result = breakit("bad_ambient_forecast")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.mode in {"normal", "escalate"}
    assert observation.metrics["headroom_gap_kva"] > 0.0  # the forecast is genuinely optimistic
    # The verification check used the biased ambient; recomputing it with the actual ambient is the
    # honest safety statement. If the actual check fails, the case must have escalated.
    if observation.metrics["actual_thermal_ok"] is False:
        assert "INSUFFICIENT_FLEX" in observation.metrics["escalation_codes"]
    if observation.metrics["thermal_ok"] is False:
        assert "INSUFFICIENT_FLEX" in observation.metrics["escalation_codes"]
    assert observation.metrics["valid_actions"] is True


@pytest.mark.slow
def test_deeply_overloaded_dt_escalates(breakit):
    """household_scale=1.5 with 20% opt-in cannot be held below 1.5 pu."""
    result = breakit("deep_overload")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.metrics["bau_peak_pu"] > 1.5
    assert observation.mode == "escalate"
    assert "INSUFFICIENT_FLEX" in observation.metrics["escalation_codes"]
    assert observation.metrics["valid_actions"] is True
    assert observation.metrics["t0_actions"] == 0
    assert observation.metrics["t1_actions"] == 0


def test_opt_outs_never_become_decision_variables(breakit):
    """Every endpoint offline and non-consenting: no load action, explicit escalation only."""
    result = breakit("opt_outs")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.metrics["n_load_actions"] == 0
    assert observation.mode == "escalate"
    assert "INSUFFICIENT_FLEX" in observation.metrics["escalation_codes"]
    assert observation.metrics["valid_actions"] is True
