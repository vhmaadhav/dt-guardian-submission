"""Direct unit tests for the local fail-safe chain (#15, ``src/dtg/dispatch/failsafe.py``).

Audit finding 15: ``greedy`` and ``fallback`` are safety critical but had no direct tests. ``greedy``
was only reached through a monkeypatch in ``test_guardian.py`` and the slow break-it suite, and the
``hold_last`` cap had no isolation test at all.

The behaviours pinned here are the ones the code actually implements and that
``docs/safety.md`` documents:

* greedy order: EVs by most deadline slack, then pumps with remaining window, then the
  least-burden eligible opt-in circuit;
* only consenting, online T2/T3 endpoints are decision variables, so T0 is never touched;
* a greedy failure holds the last safe plan with an aggregate 0.9 pu cap on direct loads;
* both fallback levels log ``OPTIMISER_FALLBACK`` and the ``Plan`` carries the documented status.

Everything runs on the hand-built ``crafted_world`` loads and a fixed forecast, so no solver is
involved and the file is fast.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import time

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, _ts, crafted

import dtg.dispatch.failsafe as failsafe
from dtg.config import load_assumptions, value
from dtg.dispatch.assets import ControlLevel, FlexLoad, Tier, eligible_assets
from dtg.dispatch.failsafe import fallback, greedy
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.types import ActionKind, Observation, Signals, check_actions
from dtg.forecasting.base import QuantileForecast
from dtg.schema import STEP
from dtg.simulator.loads import LoadSet
from dtg.simulator.plant import Plant
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state

HORIZON = 96
RATED_KVA = 200.0


@pytest.fixture
def cfg():
    return copy.deepcopy(load_assumptions())


def _build(cfg, loadset=None, plant=None):
    loadset = loadset if loadset is not None else crafted()[0]
    plant = plant if plant is not None else Plant(loadset, None)
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg)
    controller = DTGuardian(cfg, plant, loadset, params, criterion, pd.Series(38.0, index=INDEX))
    return controller, {f.id: f for f in loadset.flex_loads}


def _context(controller, t, flex, p90, headroom):
    """Observation, forecast and signals for one planning step, all flat over the horizon."""
    index = pd.date_range(t, periods=HORIZON, freq=STEP, tz=INDEX.tz)
    forecast = QuantileForecast(index, {q: np.full(HORIZON, p90) for q in (0.1, 0.5, 0.9)})
    obs = Observation(
        t=t,
        dt_kva=p90,
        ambient_c=38.0,
        thermal=steady_state(180.0, 38.0, controller.params),
        bess_soc=None,
        endpoint_online={key: True for key in flex},
    )
    signals = Signals(
        tod_price=np.full(HORIZON, 7.0),
        supply_available=np.ones(HORIZON, dtype=bool),
        pv_fc_kw=np.zeros(HORIZON),
    )
    return obs, forecast, np.full(HORIZON, float(headroom)), signals


def _run_greedy(controller, flex, t, p90=17.47, headroom=-1.0):
    obs, forecast, cap, signals = _context(controller, t, flex, p90, headroom)
    return greedy(controller, obs, forecast, cap, flex, signals)


def _kinds(actions):
    return [(a.kind, a.load_id) for a in actions]


def _order(actions):
    return [a.load_id for a in actions]


# --------------------------------------------------------------------------- greedy ordering


def test_greedy_defers_the_ev_with_the_most_deadline_slack_first(cfg):
    """Stage 1: EVs are ordered by ``deadline slack - remaining/charger``, most slack first.

    At 19:30 both sessions are present. EV-01 is due 07:00 with 5.0 kWh on a 1.25 kW charger
    (slack 7.5 h); EV-02 is due 08:00 with 4.0 kWh on 1.0 kW (slack 8.5 h). The larger slack must
    be deferred first: dropping the tightest deadline first would push it toward failure.
    """
    controller, flex = _build(cfg)
    t = _ts("2025-05-15 19:30")
    obs, forecast, cap, signals = _context(controller, t, flex, 17.47, -1.0)
    state, _, _, _, _ = controller.context(obs, forecast, flex)

    slack = {}
    for key, f in eligible_assets(flex, obs.endpoint_online).items():
        if f.load_class != "ev_charger":
            continue
        assert state["ev"][key]["present"]
        slack[key] = (f.deadline - t).total_seconds() / 3600 - (
            state["ev"][key]["remaining_kwh"] / f.p_max_kw
        )
    assert slack["EV-02/2025-05-15"] > slack["EV-01/2025-05-15"]

    actions, _ = greedy(controller, obs, forecast, cap, flex, signals)
    ev_order = [a.load_id for a in actions if a.kind is ActionKind.SHIFT]
    assert ev_order == ["EV-02/2025-05-15", "EV-01/2025-05-15"]


def test_greedy_breaks_an_exact_deadline_slack_tie_by_load_id(cfg):
    """With identical slack the sort falls through to ``item[0]``, the load id (ascending)."""
    original = crafted()[0]
    earliest = _ts("2025-05-15 19:00")
    deadline = _ts("2025-05-16 07:00")
    twins = [
        replace(
            f,
            earliest=earliest,
            deadline=deadline,
            p_max_kw=1.0,
            energy_need_kwh=5.0,
            energy_capacity_kwh=6.0,
        )
        if f.load_class == "ev_charger"
        else f
        for f in original.flex_loads
    ]
    loadset = LoadSet(
        p_kw=original.p_kw,
        q_kvar=original.q_kvar,
        meta=original.meta,
        ev_requests=original.ev_requests,
        flex_loads=twins,
    )
    controller, flex = _build(cfg, loadset=loadset, plant=Plant(loadset, None))
    t = _ts("2025-05-15 19:30")
    obs, forecast, cap, signals = _context(controller, t, flex, 17.47, -1.0)
    state, eligible, _, _, _ = controller.context(obs, forecast, flex)

    evs = [k for k, f in eligible.items() if f.load_class == "ev_charger"]
    slacks = {
        k: (eligible[k].deadline - t).total_seconds() / 3600 - state["ev"][k]["remaining_kwh"] / 1.0
        for k in evs
    }
    assert len(evs) == 2
    assert slacks[evs[0]] == pytest.approx(slacks[evs[1]])  # the tie the sort must resolve

    actions, _ = greedy(controller, obs, forecast, cap, flex, signals)
    assert [a.load_id for a in actions if a.kind is ActionKind.SHIFT] == sorted(evs)


def test_greedy_orders_evs_then_pumps_then_the_least_burden_circuit(cfg):
    """The three stages run in sequence: EVs, then pumps, then opt-in curtailment."""
    controller, flex = _build(cfg)
    t = _ts("2025-05-16 05:00")
    actions, _ = _run_greedy(controller, flex, t)
    assert _kinds(actions) == [
        (ActionKind.SHIFT, "PUMP-1"),
        (ActionKind.CURTAIL, "HH-002-AC"),
        (ActionKind.CURTAIL, "HH-003-AC"),
    ]


def test_greedy_shifts_a_pump_only_when_its_window_has_slack(cfg):
    """A pump is deferred only if the remaining window still covers its remaining run minutes.

    At 05:00 the 05:00-22:00 window has slack, so the pump is deferred. At 19:30 only four slots of
    the window are left, which cannot cover the remaining 240 minutes, so the pump is left alone even
    though it is earlier in the stage order than the AC circuits.
    """
    controller, flex = _build(cfg)
    early, _ = _run_greedy(controller, flex, _ts("2025-05-16 05:00"))
    late, _ = _run_greedy(controller, flex, _ts("2025-05-15 19:30"))
    assert "PUMP-1" in _order(early)
    assert "PUMP-1" not in _order(late)


def test_greedy_curtails_the_least_burden_circuit_first(cfg):
    """Opt-in circuits are ranked by ascending rolling burden, so the burdened one is spared."""
    controller, flex = _build(cfg)
    t = _ts("2025-05-15 19:30")
    actions, _ = _run_greedy(controller, flex, t)
    assert _order(actions)[-2:] == ["HH-002-AC", "HH-003-AC"]

    controller.burden.add(t - pd.Timedelta(hours=1), "HH-002-AC", 600.0, 1.0)
    burdened, _ = _run_greedy(controller, flex, t)
    assert _order(burdened)[-2:] == ["HH-003-AC", "HH-002-AC"]


def test_greedy_stops_as_soon_as_the_prediction_is_inside_the_headroom(cfg):
    """``predicted`` is the running post-action forecast; the loops break on it, not on a budget."""
    controller, flex = _build(cfg)
    t = _ts("2025-05-15 19:30")

    under, predicted = _run_greedy(controller, flex, t, p90=17.47, headroom=17.47)
    assert under == []
    assert predicted == pytest.approx(17.47)

    one, predicted = _run_greedy(controller, flex, t, p90=17.47, headroom=16.97)
    assert _kinds(one) == [(ActionKind.SHIFT, "EV-02/2025-05-15")]
    # EV-02 draws 1.0 kW at pf 0.95, so the prediction falls by 1.0/0.95 kVA.
    assert predicted == pytest.approx(17.47 - 1.0 / 0.95)


def _deferred_ev(cfg, first_kw=0.0):
    """The fixed schedule finishes at 19:45, but the plant still owes part of the 0.25 kWh."""
    controller, flex = _build(cfg, loadset=crafted(ev2_need=0.25)[0])
    key = "EV-02/2025-05-15"
    t = _ts("2025-05-15 19:30")
    obs, *_ = _context(controller, t, flex, 17.47, 18.0)
    shift = controller.make_action(obs, key, ActionKind.SHIFT, first_kw)
    controller.plant.step(t, [shift], True)
    assert controller.loadset.p_kw.at[t + STEP, "EV-02"] == 0.0
    return controller, {key: flex[key]}, t + STEP


def test_fallback_stops_deferred_ev_rebound_once_fixed_charging_ends(cfg):
    controller, flex, t = _deferred_ev(cfg)
    obs, forecast, cap, signals = _context(controller, t, flex, 17.47, 18.0)
    plan = controller.fallback(obs, forecast, cap, flex, signals, "solver timeout")
    assert plan.solver_status == "fallback_greedy"
    assert _kinds(plan.actions) == [(ActionKind.SHIFT, "EV-02/2025-05-15")]
    assert plan.actions[0].why.kva_impact == pytest.approx(-1.0 / 0.95)
    assert [e.code for e in plan.escalations] == ["OPTIMISER_FALLBACK"]
    result = controller.plant.step(t, plan.actions, True)
    assert result.p_kw["EV-02"] == 0.0


def test_greedy_counts_only_the_remaining_ev_power(cfg):
    controller, flex, t = _deferred_ev(cfg, first_kw=0.6)
    actions, predicted = _run_greedy(controller, flex, t, p90=17.47, headroom=18.0)
    assert actions == []
    assert predicted == pytest.approx(17.47 + 0.4 / 0.95)
    result = controller.plant.step(t, actions, True)
    assert result.p_kw["EV-02"] == pytest.approx(0.4)


@pytest.mark.parametrize("offline", [True, False])
def test_fallback_escalates_unavoidable_ev_rebound(cfg, offline):
    """A disconnected endpoint or the last supplied slot leaves no usable EV flexibility."""
    controller, flex, t = _deferred_ev(cfg)
    obs, forecast, cap, signals = _context(controller, t, flex, 17.47, 18.0)
    if offline:
        obs = replace(obs, endpoint_online={"EV-02/2025-05-15": False})
    else:
        signals.supply_available[1:] = False
    plan = controller.fallback(obs, forecast, cap, flex, signals, "solver timeout")
    assert plan.actions == []
    assert [e.code for e in plan.escalations] == ["OPTIMISER_FALLBACK", "INSUFFICIENT_FLEX"]
    assert controller.plant.step(t, plan.actions, True).p_kw["EV-02"] == pytest.approx(1.0)


def test_greedy_extra_dwell_is_idle_by_default_and_early_completion_removes_evening_draw(cfg):
    key = "EV-02/2025-05-15"
    loads = crafted(ev2_need=0.25)[0]
    t = INDEX[0]
    loads.flex_loads = [
        replace(f, presence_windows=((t, t + STEP),)) if f.id == key else f for f in loads.flex_loads
    ]
    controller, flex = _build(cfg, loadset=loads)
    flex = {key: flex[key]}
    actions, predicted = _run_greedy(controller, flex, t, p90=17.47, headroom=17.0)
    assert actions == []
    assert predicted == pytest.approx(17.47)

    obs, *_ = _context(controller, t, flex, 17.47, 18.0)
    controller.plant.step(t, [controller.make_action(obs, key, ActionKind.SHIFT, 1.0)], True)
    evening = _ts("2025-05-15 19:30")
    actions, predicted = _run_greedy(controller, flex, evening, p90=17.47, headroom=17.0)
    assert actions == []
    assert predicted == pytest.approx(17.47 - 1.0 / 0.95)
    assert controller.plant.step(evening, actions, True).p_kw["EV-02"] == 0.0


def test_greedy_returns_the_requested_curtailment_on_the_action(cfg):
    """A curtailable circuit is reduced by its whole BAU draw, and the why-record names the reason."""
    controller, flex = _build(cfg)
    actions, _ = _run_greedy(controller, flex, _ts("2025-05-15 19:30"))
    curtailed = {a.load_id: a for a in actions if a.kind is ActionKind.CURTAIL}
    assert curtailed["HH-002-AC"].kw == pytest.approx(1.9)
    assert curtailed["HH-003-AC"].kw == pytest.approx(2.0)
    assert all("thermal headroom" in a.why.reason for a in actions)
    assert [int(a.why.tier) for a in actions if a.kind is ActionKind.CURTAIL] == [2, 2]


# ------------------------------------------------------------------- tier and control envelope


def _promote_to_t0(original, load_id):
    """Same loadset, but ``load_id`` is demoted to the protected T0 tier.

    This is the discriminator for the tier rule: the circuit keeps its plant registration, its opt-in
    control level and its consent, so every *other* guard would let it through. Only the ``tier`` test
    in :func:`eligible_assets` stops it.
    """
    flex = [replace(f, tier=Tier.T0) if f.id == load_id else f for f in original.flex_loads]
    loadset = LoadSet(
        p_kw=original.p_kw,
        q_kvar=original.q_kvar,
        meta=original.meta,
        ev_requests=original.ev_requests,
        flex_loads=flex,
    )
    return loadset, {f.id: f for f in flex}


def test_greedy_never_curtails_a_t0_circuit_that_is_otherwise_fully_controllable(cfg):
    """T0 is the protected tier (``docs/safety.md``).

    HH-002-AC is an opt-in, consenting, online, plant-registered circuit with curtailment headroom:
    it is eligible in every respect except its tier. If the tier guard were removed, greedy would
    curtail it. Swept over the whole crafted day and several deficits, no action may target a T0 load,
    and ``check_actions`` must agree.
    """
    original = crafted()[0]
    loadset, loads = _promote_to_t0(original, "HH-002-AC")
    controller, _ = _build(cfg, loadset=loadset, plant=Plant(loadset, None))
    victim = loads["HH-002-AC"]
    assert victim.tier is Tier.T0
    assert victim.controllable  # consenting opt-in: the tier is the only thing protecting it
    assert victim.id not in eligible_assets(loads, {})

    saw_other_actions = False
    for t in INDEX[::8]:
        for p90, headroom in ((17.47, -1.0), (17.47, 0.0), (150.0, -1.0), (250.0, -50.0)):
            actions, _ = _run_greedy(controller, loads, t, p90=p90, headroom=headroom)
            assert victim.id not in {a.load_id for a in actions}, f"T0 curtailed at {t}, p90={p90}"
            assert not [a for a in actions if loads[a.load_id].tier is Tier.T0]
            check_actions(actions, loads)
            saw_other_actions = saw_other_actions or bool(actions)
    assert saw_other_actions, "the sweep must actually exercise the curtailment stage"


def test_greedy_never_acts_on_a_t0_direct_load(cfg):
    """The same guarantee for the direct stages (EV/pump), against a consenting T0 direct load."""
    controller, flex = _build(cfg)
    hostile = FlexLoad(
        id="CLINIC-GRID-TIE",
        load_class="pump",
        feeder="F1",
        phase="A",
        tier=Tier.T0,
        control=ControlLevel.DIRECT,
        consent=True,
        p_max_kw=5.0,
        pf=0.9,
        daily_run_h=4.0,
        window=(time(5, 0), time(22, 0)),
    )
    loads = dict(flex)
    loads[hostile.id] = hostile
    assert hostile.controllable
    assert hostile.id not in eligible_assets(loads, {})

    for t in INDEX[::8]:
        for p90, headroom in ((17.47, -1.0), (250.0, -50.0)):
            actions, _ = _run_greedy(controller, loads, t, p90=p90, headroom=headroom)
            assert not [a for a in actions if loads[a.load_id].tier is Tier.T0]
            check_actions(actions, loads)


def test_greedy_targets_only_t2_consenting_opt_in_circuits(cfg):
    """HH-004 is T1 (emergency only), HH-005 is T2 but not consented: neither is a decision variable."""
    controller, flex = _build(cfg)
    assert flex["HH-004-AC"].tier is Tier.T1
    assert flex["HH-005-AC"].consent is False
    actions, _ = _run_greedy(controller, flex, _ts("2025-05-15 19:30"))
    targeted = set(_order(actions))
    assert "HH-004-AC" not in targeted
    assert "HH-005-AC" not in targeted
    assert {"HH-002-AC", "HH-003-AC"} <= targeted


def test_greedy_drops_an_offline_endpoint(cfg):
    """An offline endpoint is not controllable regardless of tier or consent."""
    controller, flex = _build(cfg)
    t = _ts("2025-05-15 19:30")
    obs, forecast, cap, signals = _context(controller, t, flex, 17.47, -1.0)
    obs = replace(obs, endpoint_online={**obs.endpoint_online, "HH-002-AC": False})
    actions, _ = greedy(controller, obs, forecast, cap, flex, signals)
    assert "HH-002-AC" not in _order(actions)


def test_greedy_respects_the_curtailment_counters(cfg):
    """A circuit that has used its daily allowance is skipped, not curtail beyond its limit."""
    controller, flex = _build(cfg)
    t = _ts("2025-05-15 19:30")
    plant = controller.plant
    plant.step(t, [], True)  # daily counters are only reported for the plant's current local day
    plant._curtail["HH-002-AC"].curtailed_min_today = 90.0
    assert plant.device_states(t)["curtailment"]["HH-002-AC"]["curtailed_min_today"] == 90.0

    actions, _ = _run_greedy(controller, flex, t)
    assert "HH-002-AC" not in _order(actions)
    assert "HH-003-AC" in _order(actions)


def test_greedy_protects_vulnerable_circuits_on_a_heat_alert_step(cfg):
    """``docs/safety.md``: vulnerable cooling is removed from the decision set on alert steps."""
    controller, flex = _build(cfg)
    circulated = {k: (replace(f, vulnerable=True) if k == "HH-002-AC" else f) for k, f in flex.items()}
    t = _ts("2025-05-15 19:30")

    controller._alert_now = True
    alert, _ = _run_greedy(controller, circulated, t)
    assert "HH-002-AC" not in _order(alert)
    assert "HH-003-AC" in _order(alert)

    controller._alert_now = False
    normal, _ = _run_greedy(controller, circulated, t)
    assert "HH-002-AC" in _order(normal)


# ----------------------------------------------------------------------- hold_last and its cap


def _break_greedy(monkeypatch):
    """Make the first fallback level fail, the way the audit says it can."""

    def broken(*args, **kwargs):
        raise RuntimeError("greedy unavailable")

    monkeypatch.setattr(failsafe, "greedy", broken)


@pytest.mark.parametrize("when", ["2025-05-15 12:00", "2025-05-16 04:45"])
def test_hold_last_does_not_start_an_idle_pump(cfg, monkeypatch, when):
    """A spare transformer budget cannot start an unscheduled pump, even inside its window."""
    _break_greedy(monkeypatch)
    controller, flex = _build(cfg)
    t = _ts(when)
    obs, forecast, cap, signals = _context(controller, t, flex, 17.47, 180.0)
    plan = fallback(controller, obs, forecast, cap, flex, signals, "timeout")
    assert plan.solver_status == "hold_last"
    assert controller.plant.step(t, plan.actions, True).p_kw["PUMP-1"] == 0.0


@pytest.mark.parametrize("minutes_left", [0.0, 7.5])
def test_hold_last_limits_pump_to_remaining_daily_minutes(cfg, monkeypatch, minutes_left):
    _break_greedy(monkeypatch)
    controller, flex = _build(cfg)
    # Run the pump early. A scheduled evening interval would now exceed the four-hour requirement.
    for t in INDEX[:16]:
        obs, *_ = _context(controller, t, flex, 17.47, 180.0)
        kw = 3.7 if t != INDEX[15] else 3.7 * (1 - minutes_left / 15)
        controller.plant.step(t, [controller.make_action(obs, "PUMP-1", ActionKind.SHIFT, kw)], True)
    t = _ts("2025-05-15 19:30")
    obs, forecast, cap, signals = _context(controller, t, flex, 17.47, 180.0)
    plan = fallback(controller, obs, forecast, cap, flex, signals, "timeout")
    result = controller.plant.step(t, plan.actions, True)
    assert result.p_kw["PUMP-1"] == pytest.approx(3.7 * minutes_left / 15)
    assert result.state["pumps"]["PUMP-1"]["run_minutes_today"] == pytest.approx(240.0)


def test_greedy_failure_returns_hold_last_under_the_documented_status(cfg, monkeypatch):
    """A greedy failure degrades to the hold-last plan with the documented status string."""
    controller, flex = _build(cfg)
    _break_greedy(monkeypatch)
    obs, forecast, cap, signals = _context(controller, _ts("2025-05-15 19:30"), flex, 17.47, -1.0)

    plan = fallback(controller, obs, forecast, cap, flex, signals, "boom")

    assert plan.solver_status == "hold_last"
    assert plan.t0 == obs.t
    assert plan.solve_time_s == 0.0
    assert [e.code for e in plan.escalations][0] == "OPTIMISER_FALLBACK"


def test_hold_last_caps_direct_loads_at_the_configured_pu_of_rated_kva(cfg, monkeypatch):
    """The cap is an aggregate on the DT, ``fallback_cap_pu x rated_kva`` minus the forecast.

    It is deliberately not per appliance: with a forecast just under the cap there is almost no
    headroom, so the first direct load takes what is left and the rest get zero.
    """
    controller, flex = _build(cfg)
    _break_greedy(monkeypatch)
    assert value(controller.cfg, "dispatch.fallback_cap_pu") == pytest.approx(0.9)
    assert controller.params.rated_kva == pytest.approx(RATED_KVA)
    cap_kva = 0.9 * RATED_KVA
    assert cap_kva == pytest.approx(180.0)

    obs, forecast, headroom, signals = _context(
        controller, _ts("2025-05-15 19:30"), flex, cap_kva - 0.5, -1.0
    )
    plan = fallback(controller, obs, forecast, headroom, flex, signals, "boom")
    assert plan.solver_status == "hold_last"

    direct = [a for a in plan.actions if a.load_id in flex and flex[a.load_id].control is ControlLevel.DIRECT]
    assert direct, "the hold-last level must still decide the direct loads"
    drawn = sum(a.kw / flex[a.load_id].pf for a in direct)
    assert drawn == pytest.approx(0.5, abs=1e-9)
    # EV-01 is first (iterated in load order), p_max 1.25 kW at pf 0.95, so it is clipped to 0.475 kW.
    first = next(a for a in direct if a.load_id == "EV-01/2025-05-15")
    assert first.kw == pytest.approx(0.475)
    assert all(a.kw == pytest.approx(0.0) for a in direct if a.load_id != "EV-01/2025-05-15")
    assert all("0.9 pu direct-load cap" in a.why.reason for a in direct)
    check_actions(plan.actions, flex)


def test_hold_last_cap_never_exceeds_the_aggregate_budget_at_any_forecast(cfg, monkeypatch):
    """Swept over the whole cap range: the direct-load draw never breaches ``cap - forecast``."""
    _break_greedy(monkeypatch)
    for p90 in (0.0, 17.47, 100.0, 179.0, 179.5, 180.0, 250.0):
        controller, flex = _build(cfg)
        obs, forecast, headroom, signals = _context(controller, _ts("2025-05-15 19:30"), flex, p90, -1.0)
        plan = fallback(controller, obs, forecast, headroom, flex, signals, "boom")
        direct = [
            a for a in plan.actions if a.load_id in flex and flex[a.load_id].control is ControlLevel.DIRECT
        ]
        budget = max(0.0, 0.9 * RATED_KVA - p90)
        drawn = sum(a.kw / flex[a.load_id].pf for a in direct)
        assert drawn <= budget + 1e-9, f"p90={p90}: drew {drawn} kVA against a {budget} kVA budget"
        assert all(a.kw <= flex[a.load_id].p_max_kw + 1e-9 for a in direct)
        check_actions(plan.actions, flex)


def test_hold_last_keeps_the_non_direct_actions_of_the_last_safe_plan(cfg, monkeypatch):
    """Only direct loads are re-decided; opt-in curtailment from the last safe plan is carried over."""
    controller, flex = _build(cfg)
    t = _ts("2025-05-15 19:30")
    obs, forecast, cap, signals = _context(controller, t, flex, 17.47, -1.0)
    safe = greedy(controller, obs, forecast, cap, flex, signals)[0]
    controller.last_safe = safe
    assert [a.load_id for a in safe if a.kind is ActionKind.CURTAIL] == ["HH-002-AC", "HH-003-AC"]

    _break_greedy(monkeypatch)
    plan = fallback(controller, obs, forecast, cap, flex, signals, "boom")
    assert plan.solver_status == "hold_last"

    carried = [
        a for a in plan.actions if flex.get(a.load_id) is not None and a.load_id in {s.load_id for s in safe}
    ]
    assert [a.load_id for a in carried if a.kind is ActionKind.CURTAIL] == ["HH-002-AC", "HH-003-AC"]
    # The direct loads appear once each, re-issued with the cap and their own reason.
    direct_ids = [a.load_id for a in plan.actions if flex[a.load_id].control is ControlLevel.DIRECT]
    assert len(direct_ids) == len(set(direct_ids))
    assert all("0.9 pu direct-load cap" in a.why.reason for a in plan.actions if a.load_id in direct_ids)
    check_actions(plan.actions, flex)


def test_hold_last_with_no_last_safe_plan_still_plans_the_direct_loads(cfg, monkeypatch):
    """At a cold start there is no held plan, so the level is just the capped direct-load set."""
    controller, flex = _build(cfg)
    assert controller.last_safe == []
    _break_greedy(monkeypatch)
    obs, forecast, cap, signals = _context(controller, _ts("2025-05-15 19:30"), flex, 17.47, -1.0)
    plan = fallback(controller, obs, forecast, cap, flex, signals, "boom")
    assert plan.solver_status == "hold_last"
    assert {a.load_id for a in plan.actions} == {"EV-01/2025-05-15", "EV-02/2025-05-15", "PUMP-1"}


def test_hold_last_escalates_when_the_forecast_still_exceeds_headroom(cfg, monkeypatch):
    """``predicted`` is left at the forecast, so a degraded plan is never certified inside the envelope."""
    _break_greedy(monkeypatch)
    controller, flex = _build(cfg)
    obs, forecast, headroom, signals = _context(controller, _ts("2025-05-15 19:30"), flex, 17.47, 5.0)
    tight = fallback(controller, obs, forecast, headroom, flex, signals, "boom")
    assert [e.code for e in tight.escalations] == [
        "OPTIMISER_FALLBACK",
        "GREEDY_FALLBACK_ERROR",
        "INSUFFICIENT_FLEX",
    ]
    assert "RuntimeError" in tight.escalations[1].message
    assert "reinforcement required" in tight.escalations[2].message

    controller, flex = _build(cfg)
    obs, forecast, headroom, signals = _context(controller, _ts("2025-05-15 19:30"), flex, 17.47, 300.0)
    roomy = fallback(controller, obs, forecast, headroom, flex, signals, "boom")
    assert [e.code for e in roomy.escalations] == ["OPTIMISER_FALLBACK", "GREEDY_FALLBACK_ERROR"]


# ------------------------------------------------------------------------------ the chain


def test_fallback_returns_the_greedy_level_and_logs_the_escalation(cfg):
    """The normal degraded path is ``fallback_greedy`` and it always logs ``OPTIMISER_FALLBACK``."""
    controller, flex = _build(cfg)
    obs, forecast, cap, signals = _context(controller, _ts("2025-05-15 19:30"), flex, 17.47, -1.0)
    plan = fallback(controller, obs, forecast, cap, flex, signals, "solver timed out")

    assert plan.solver_status == "fallback_greedy"
    assert plan.t0 == obs.t
    assert plan.solve_time_s == 0.0
    codes = [e.code for e in plan.escalations]
    assert codes[0] == "OPTIMISER_FALLBACK"
    assert plan.escalations[0].message == "solver timed out"
    assert plan.escalations[0].t == obs.t
    assert _kinds(plan.actions) == [
        (ActionKind.SHIFT, "EV-02/2025-05-15"),
        (ActionKind.SHIFT, "EV-01/2025-05-15"),
        (ActionKind.CURTAIL, "HH-002-AC"),
        (ActionKind.CURTAIL, "HH-003-AC"),
    ]
    check_actions(plan.actions, flex)


def test_both_fallback_levels_log_optimiser_fallback(cfg, monkeypatch):
    """``docs/safety.md``: "Both fallback levels log OPTIMISER_FALLBACK"."""
    controller, flex = _build(cfg)
    obs, forecast, cap, signals = _context(controller, _ts("2025-05-15 19:30"), flex, 17.47, -1.0)
    first = fallback(controller, obs, forecast, cap, flex, signals, "boom")
    assert "OPTIMISER_FALLBACK" in [e.code for e in first.escalations]

    _break_greedy(monkeypatch)
    second = fallback(controller, obs, forecast, cap, flex, signals, "boom")
    assert "OPTIMISER_FALLBACK" in [e.code for e in second.escalations]


def test_fallback_without_supply_takes_no_load_action(cfg):
    """A supply gap voids network control, so the plan is empty but still says why."""
    controller, flex = _build(cfg)
    obs, forecast, cap, signals = _context(controller, _ts("2025-05-15 19:30"), flex, 17.47, -1.0)
    signals = Signals(
        tod_price=signals.tod_price,
        supply_available=np.zeros(HORIZON, dtype=bool),
        pv_fc_kw=signals.pv_fc_kw,
    )
    plan = fallback(controller, obs, forecast, cap, flex, signals, "outage")
    assert plan.actions == []
    assert plan.solver_status == "fallback_greedy"
    assert [e.code for e in plan.escalations] == ["OPTIMISER_FALLBACK"]


def test_solver_exception_reaches_the_chain_as_fallback_greedy(cfg, monkeypatch):
    """The controller's timeout path is what calls the chain; pin the status end to end."""
    controller, flex = _build(cfg)
    t = _ts("2025-05-15 19:30")
    obs, forecast, cap, signals = _context(controller, t, flex, 17.47, -1.0)

    def timed_out(*args, **kwargs):
        raise TimeoutError("injected solver timeout")

    monkeypatch.setattr(controller, "solve", timed_out)
    plan = controller.plan(obs, forecast, cap, flex, signals)
    assert plan.solver_status == "fallback_greedy"
    assert "OPTIMISER_FALLBACK" in [e.code for e in plan.escalations]


def test_greedy_is_reached_without_any_monkeypatch(cfg):
    """Guard the audit's actual complaint: the module is importable and driven directly."""
    assert failsafe.greedy is greedy
    controller, flex = _build(cfg)
    actions, predicted = _run_greedy(controller, flex, _ts("2025-05-15 19:30"))
    assert actions
    assert np.isfinite(predicted)


# ----------------------------------------------------------------- degraded hold_last on greedy errors


@pytest.mark.parametrize("exc", [IndexError, TypeError, AttributeError])
def test_greedy_failures_outside_the_caught_set_still_degrade_to_hold_last(cfg, exc):
    """Safety requires *any* internal greedy failure to degrade, not just three exception types."""
    controller, flex = _build(cfg)
    obs, forecast, cap, signals = _context(controller, _ts("2025-05-15 19:30"), flex, 17.47, -1.0)

    def broken(*args, **kwargs):
        raise exc("injected heuristic failure")

    original = failsafe.greedy
    failsafe.greedy = broken
    try:
        plan = failsafe.fallback(controller, obs, forecast, cap, flex, signals, "boom")
    finally:
        failsafe.greedy = original
    assert plan.solver_status == "hold_last"
    err = [e for e in plan.escalations if e.code == "GREEDY_FALLBACK_ERROR"]
    assert len(err) == 1
    assert exc.__name__ in err[0].message


def test_optimizer_plan_fallback_logs_exception_class(cfg, monkeypatch):
    controller, flex = _build(cfg)
    obs, forecast, cap, signals = _context(controller, _ts("2025-05-15 19:30"), flex, 17.47, -1.0)

    def broken(*args, **kwargs):
        raise RuntimeError("solver crashed")

    monkeypatch.setattr(controller, "solve", broken)
    plan = controller.plan(obs, forecast, cap, flex, signals)
    assert plan.solver_status == "fallback_greedy"
    fb = [e for e in plan.escalations if e.code == "OPTIMISER_FALLBACK"]
    assert len(fb) == 1
    assert "RuntimeError: solver crashed" in fb[0].message
