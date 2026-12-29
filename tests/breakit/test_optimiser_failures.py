"""Break-it: optimiser failure paths must fall back safely and say so (#59).

Documented behaviour (``docs/technical-contract.md``, "Fail-safe behaviour"):
    "Optimiser fail/timeout (5 s): greedy priority heuristic; if that fails, hold last safe plan
    and apply fixed conservative cap of 0.9 pu to direct loads. All fallbacks are logged."
``docs/safety.md``:
    "On timeout, unavailable/infeasible solver, the greedy fallback defers EVs with most deadline
    slack, shifts pumps with remaining window, then curtails the least-burden eligible AC within
    limits. ... Both fallback levels log OPTIMISER_FALLBACK."
    "Missing energy is explicit high-penalty slack and is escalated, never silently called met."
"""

import pytest


@pytest.mark.slow
def test_injected_optimiser_timeout_logs_fallback_for_every_step(breakit):
    """The runner injects a timeout at every planning step for one design day."""
    result = breakit("optimiser_timeout")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.mode == "fallback_greedy"
    assert observation.metrics["fallback_steps"] == observation.metrics["n_steps"]
    assert observation.metrics["optimiser_fallback_events"] > 0
    assert observation.metrics["action_events"] > 0
    assert observation.metrics["actions_with_t0_t1"] == 0


def test_solver_timeout_returns_a_valid_fallback_plan(breakit):
    """A 1 microsecond HiGHS budget cannot solve, so the documented greedy path must answer."""
    result = breakit("solver_timeout")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.mode == "fallback_greedy"
    assert "OPTIMISER_FALLBACK" in observation.metrics["escalation_codes"]
    assert observation.metrics["valid_actions"] is True
    assert observation.metrics["n_load_actions"] > 0
    assert observation.metrics["t0_actions"] == 0
    assert observation.metrics["t1_actions"] == 0


def test_infeasible_requirement_is_an_explicit_deficit(breakit):
    """A 100 kWh EV request against a 6 kWh usable battery is impossible, not silently reduced."""
    result = breakit("infeasible_requirements")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.mode == "escalate"
    assert "INSUFFICIENT_FLEX" in observation.metrics["escalation_codes"]
    assert observation.metrics["deficit"] is True
    assert observation.metrics["valid_actions"] is True


def test_second_level_fallback_holds_last_plan_and_caps_direct_loads(breakit):
    """When the greedy heuristic itself fails, the plan degrades to the 0.9 pu direct-load hold."""
    result = breakit("second_level_fallback")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.mode == "hold_last"
    assert "OPTIMISER_FALLBACK" in observation.metrics["escalation_codes"]
    assert observation.metrics["valid_actions"] is True
    cap = observation.metrics["fallback_cap_pu"] * observation.metrics["rated_kva"]
    assert observation.metrics["direct_cap_kw"] <= cap + 1e-6
    assert observation.metrics["t0_actions"] == 0
