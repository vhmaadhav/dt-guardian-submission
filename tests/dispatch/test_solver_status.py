"""Honest solver status labels and the ``dispatch.verify_iterations`` guard (audit 2026-11-06, 3 and 19).

``Plan.solver_status`` must distinguish a genuinely optimal solve from a solve whose post-solve thermal
verification failed, a rule-based decision, a cached plan, and a step with no supply. The
``solver_status_counts`` block in every result manifest is a direct value-count of this column, so an
overstated label is an overstated manifest.

The verification loop also defines ``checked``; it must run at least once or ``plan()`` raises an
``UnboundLocalError`` that no handler catches. The constructor now rejects a non-positive
``dispatch.verify_iterations``.

All cases here are hand-built controller calls on the crafted world: fast, serial, no network.
"""

from __future__ import annotations

import copy
from typing import get_args

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, crafted

from dtg.config import load_assumptions
from dtg.dispatch import optimizer
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.types import Observation, Signals, SolverStatus
from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP
from dtg.thermal.headroom import ProfileCheck
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state

CFG = load_assumptions()
PARAMS = ThermalParams.from_config(CFG)
CRITERION = ThermalCriterion.from_config(CFG)


def _controller(cfg=None, **options) -> tuple[DTGuardian, object]:
    loads, plant = crafted()
    controller = DTGuardian(
        cfg or CFG,
        plant,
        loads,
        PARAMS,
        CRITERION,
        pd.Series(30.0, index=INDEX),
        **options,
    )
    return controller, loads


def _call(controller, loads, *, t=None, supply=True):
    """One ``plan()`` call against a fixed, non-binding headroom and a flat forecast."""
    kva = loads.totals().dt_kva.to_numpy()
    forecast = QuantileForecast(INDEX, {q: kva.copy() for q in (0.1, 0.5, 0.9)})
    moment = INDEX[0] if t is None else t
    state = steady_state(25.0, 30.0, PARAMS)
    obs = Observation(moment, float(kva[0]), 30.0, state, None, {f.id: True for f in loads.flex_loads})
    signals = Signals(np.full(96, 7.0), np.full(96, supply, dtype=bool), np.zeros(96))
    flex = {f.id: f for f in loads.flex_loads}
    return controller.plan(obs, forecast, np.full(96, 300.0), flex, signals)


def _failing_check(kva):
    """A ``ProfileCheck`` that always reports a hot-spot violation, for every planned profile."""
    return ProfileCheck(
        ok=False,
        first_violation_step=0,
        violations=["HOT_SPOT"],
        max_hot_spot_c=1e3,
        max_top_oil_c=1e3,
        max_current_pu=1e3,
        mean_ageing=0.0,
        window_mean_ageing=0.0,
        trajectory=pd.DataFrame({"hot_spot_c": np.full(len(kva), 1e3), "top_oil_c": np.full(len(kva), 1e3)}),
    )


# ------------------------------------------------------- finding 3: distinct, honest status labels


def test_verified_solve_reports_optimal():
    controller, loads = _controller()
    plan = _call(controller, loads)
    assert controller.last_diagnostics["thermal_ok"] is True
    assert plan.solver_status == "optimal"


def test_failed_verification_reports_thermal_unverified_not_optimal(monkeypatch):
    """A completed solve whose thermal check never passes must not be labelled optimal."""
    controller, loads = _controller()
    monkeypatch.setattr(optimizer, "check_profile", lambda *a, **k: _failing_check(a[1]))

    plan = _call(controller, loads)

    assert plan.solver_status == "thermal_unverified"
    assert plan.solver_status != "optimal"
    # Escalation behaviour is unchanged: finding 3 only made the label honest.
    assert "INSUFFICIENT_FLEX" in {e.code for e in plan.escalations}
    # The full tighten budget was spent before giving up.
    assert controller.last_diagnostics["verify_solves"] == controller.verify_iterations


def test_failed_verification_does_not_refresh_last_safe(monkeypatch):
    """The last-safe snapshot is only refreshed by a verified plan, exactly as before."""
    controller, loads = _controller()
    first = _call(controller, loads)
    assert first.solver_status == "optimal"
    assert controller.last_safe, "precondition: a verified plan seeds last_safe"
    verified = list(controller.last_safe)

    monkeypatch.setattr(optimizer, "check_profile", lambda *a, **k: _failing_check(a[1]))
    plan = _call(controller, loads, t=INDEX[1])

    assert plan.solver_status == "thermal_unverified"
    assert controller.last_safe == verified


def test_outage_step_reports_no_supply():
    controller, loads = _controller()
    plan = _call(controller, loads, supply=False)
    assert plan.solver_status == "no_supply"
    assert not plan.actions


def test_cached_hold_reports_cached():
    cfg = copy.deepcopy(CFG)
    cfg["dispatch"]["replan_every_steps"]["value"] = 4
    controller, loads = _controller(cfg)
    first = _call(controller, loads)
    assert first.solver_status == "optimal"
    held = _call(controller, loads, t=INDEX[0] + STEP)
    assert held.solver_status == "cached"
    assert held.solve_time_s == 0.0


def test_status_vocabulary_keeps_optimal_for_verified_solves_only():
    """Every advertised label is distinct and the failure/absence labels are enumerated."""
    labels = set(get_args(SolverStatus))
    assert labels == {
        "optimal",
        "rule_based",
        "thermal_unverified",
        "cached",
        "no_supply",
        "fallback_greedy",
        "hold_last",
    }


def test_status_is_countable_the_way_manifests_count_it():
    """``solver_status_counts`` is a value-count of this column; each label must be its own bucket."""
    controller, loads = _controller()
    statuses = [
        _call(controller, loads).solver_status,
        _call(controller, loads, supply=False).solver_status,
    ]
    assert pd.Series(statuses).value_counts().to_dict() == {"optimal": 1, "no_supply": 1}


# --------------------------------------------- finding 19: verify_iterations must be at least 1


@pytest.mark.parametrize("bad", [0, -1, -3])
def test_zero_or_negative_verify_iterations_is_rejected_at_construction(bad):
    cfg = copy.deepcopy(CFG)
    cfg["dispatch"]["verify_iterations"]["value"] = bad
    with pytest.raises(ValueError, match="dispatch.verify_iterations"):
        _controller(cfg)


def test_verify_iterations_error_names_the_config_key_and_the_floor():
    cfg = copy.deepcopy(CFG)
    cfg["dispatch"]["verify_iterations"]["value"] = 0
    with pytest.raises(ValueError) as excinfo:
        _controller(cfg)
    message = str(excinfo.value)
    assert "dispatch.verify_iterations" in message
    assert "at least 1" in message


def test_verify_iterations_guard_fires_before_any_plan_call():
    """The check is at construction, so a bad config never reaches the unguarded loop."""
    cfg = copy.deepcopy(CFG)
    cfg["dispatch"]["verify_iterations"]["value"] = 0
    loads, plant = crafted()
    with pytest.raises(ValueError, match="dispatch.verify_iterations"):
        DTGuardian(cfg, plant, loads, PARAMS, CRITERION, pd.Series(30.0, index=INDEX))


def test_loop_reads_the_validated_attribute_rather_than_the_raw_config():
    """The loop bound comes from the attribute the constructor validated."""
    controller, loads = _controller()
    assert controller.verify_iterations == int(CFG["dispatch"]["verify_iterations"]["value"])
    plan = _call(controller, loads)
    assert controller.last_diagnostics["verify_solves"] >= 1
    assert plan.solver_status == "optimal"


def test_a_single_verification_iteration_is_accepted():
    cfg = copy.deepcopy(CFG)
    cfg["dispatch"]["verify_iterations"]["value"] = 1
    controller, loads = _controller(cfg)
    plan = _call(controller, loads)
    assert controller.last_diagnostics["verify_solves"] == 1
    assert plan.solver_status == "optimal"
