"""Safety projection: no illegal action, no T0/T1/behavioural/non-consenting target, always clipped."""

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("gymnasium")

from dtg.dispatch.assets import ControlLevel, Tier  # noqa: E402
from dtg.dispatch.types import ActionKind, check_actions  # noqa: E402
from dtg.rl.env import DTGuardianEnv  # noqa: E402
from dtg.rl.safety import ACTION_DIM, project  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SMOKE = str(ROOT / "scenarios" / "smoke.yaml")
ALL_PLUS = np.ones(4, dtype=np.float32)


def _protected(env):
    """Every register load the projection must never target: T0/T1, behavioural, or without consent."""
    meta = env.run.loads.meta
    mask = (
        meta.tier.isin(["T0", "T1"])
        | (meta.control == ControlLevel.BEHAVIOURAL.value)
        | ~meta.consent.astype(bool)
    )
    return set(meta.loc[mask, "id"])


def _projection(env, action):
    ctx = env.current_context
    return project(
        action,
        t=ctx.t,
        supply=ctx.supply,
        pv_kw=ctx.pv_kw,
        loads=env.run.loads,
        plant=env.run.plant,
        flex=env.run.flex,
        endpoint_online=ctx.obs.endpoint_online,
    )


def test_projection_never_targets_protected_loads_over_a_day():
    env = DTGuardianEnv(SMOKE)
    env.reset(seed=5)
    protected = _protected(env)
    assert len(protected) > 100, "the reference neighbourhood has many protected loads to test against"
    rng = np.random.default_rng(5)
    issued = set()
    for _ in range(96):
        action = rng.uniform(-1.0, 1.0, size=ACTION_DIM)
        projection = _projection(env, action)
        check_actions(projection.actions, env.run.flex)
        for act in projection.actions:
            if act.kind in (ActionKind.BESS_CHARGE, ActionKind.BESS_DISCHARGE):
                assert env.run.plant.bess is not None and act.load_id == env.run.plant.bess.id
                continue
            issued.add(act.load_id)
            assert act.load_id not in protected
            assert env.run.flex[act.load_id].tier >= Tier.T2
            assert env.run.flex[act.load_id].controllable
        assert not (issued & protected)
        env.step(action)
    assert issued, "random actions should reach some controllable load"


@pytest.mark.parametrize("extreme", [1e6, -1e6, np.nan, 2.0, -3.5])
def test_out_of_range_actions_are_clipped_not_applied(extreme):
    env = DTGuardianEnv(SMOKE)
    env.reset(seed=0)
    raw = np.array([extreme, extreme, extreme, extreme], dtype=float)
    projection = _projection(env, raw)
    assert projection.out_of_range == (0 if np.isnan(extreme) else 4)
    for name, requested in projection.requested_kw.items():
        assert projection.applied_kw[name] <= requested + 1e-9
        assert projection.applied_kw[name] >= 0.0
    check_actions(projection.actions, env.run.flex)


def test_wrong_action_shape_is_refused():
    env = DTGuardianEnv(SMOKE)
    env.reset(seed=0)
    with pytest.raises(ValueError, match="components"):
        _projection(env, np.zeros(3))


def test_outage_voids_physical_actions():
    spec = {
        "variant": "DT-REF",
        "seed": 20261207,
        "days": {"synthetic": {"tmax": 44, "tmin": 30, "n": 1}},
        "controller": {"name": "no_control", "params": {}},
        "forecaster": {"name": "oracle"},
        "bess_kwh": 100,
        "events": {
            "overrides": {
                "outages_local": [["22:00", "24:00"]],
                "disable": ["comms", "meter", "timeouts"],
            }
        },
        "name": "outage_test",
    }
    env = DTGuardianEnv(spec)
    env.reset(seed=0)
    seen_outage = False
    for _ in range(96):
        ctx = env.current_context
        if not ctx.supply:
            seen_outage = True
            projection = _projection(env, ALL_PLUS)
            assert projection.voided
            assert projection.actions == []
            assert all(v == 0.0 for v in projection.requested_kw.values())
        env.step(np.zeros(4, dtype=np.float32))
    assert seen_outage


def test_curtailment_limits_hold_over_a_day():
    env = DTGuardianEnv(SMOKE)
    env.reset(seed=1)
    action = np.array([0.0, 0.0, 1.0, 0.0], dtype=np.float32)  # every opt-in circuit curtails its full BAU
    for _ in range(96):
        env.step(action)
    result = env.run_result()
    circuits = result.load_tables["curtailment_by_load"]
    assert len(circuits) > 0
    assert circuits.curtailed_min.sum() > 0
    assert (circuits.max_continuous_min <= 30 + 1e-9).all()
    assert (circuits.max_daily_min <= 90 + 1e-9).all()


def test_pumps_run_only_in_window_and_within_daily_run_hours():
    env = DTGuardianEnv(SMOKE)
    env.reset(seed=2)
    action = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)
    for _ in range(96):
        ctx = env.current_context
        projection = _projection(env, action)
        for act in projection.actions:
            flex = env.run.flex.get(act.load_id)
            if flex is not None and flex.load_class == "pump" and act.kw > 0:
                window = flex.window
                now = ctx.t.time()
                assert window[0] <= now < window[1]
        env.step(action)
    pumps = env.run_result().load_tables["pump_run_by_day"]
    assert len(pumps) > 0
    assert (pumps.run_h <= pumps.target_run_h + 0.25 + 1e-9).all()


def test_battery_power_respects_soc_and_power_limits():
    spec = {
        "variant": "DT-REF",
        "seed": 20261207,
        "days": {"synthetic": {"tmax": 44, "tmin": 30, "n": 1}},
        "controller": {"name": "no_control", "params": {}},
        "forecaster": {"name": "oracle"},
        "bess_kwh": 100,
        "bess_topology": "lv_busbar",
        "events": {"overrides": {"disable": ["outages", "comms", "meter", "timeouts"]}},
        "name": "bess_test",
    }
    env = DTGuardianEnv(spec)
    env.reset(seed=3)
    bess = env.run.plant.bess
    clipped = 0
    for step_index in range(96):
        power = 1.0 if step_index % 8 < 5 else -1.0
        _, _, _, _, info = env.step(np.array([0.0, 0.0, 0.0, power], dtype=np.float32))
        clipped += info["plant_clipped_notes"]
        assert bess.soc_min - 1e-9 <= bess.soc <= bess.soc_max + 1e-9
    assert clipped == 0


def test_battery_action_is_absent_without_a_battery():
    env = DTGuardianEnv(SMOKE)
    env.reset(seed=0)
    projection = _projection(env, np.array([0, 0, 0, 1.0]))
    assert all(a.kind not in (ActionKind.BESS_CHARGE, ActionKind.BESS_DISCHARGE) for a in projection.actions)
    assert projection.requested_kw["bess"] == 0.0


def test_applied_never_exceeds_requested_on_random_episodes():
    env = DTGuardianEnv(SMOKE)
    env.reset(seed=4)
    rng = np.random.default_rng(4)
    for _ in range(96):
        _, _, _, _, info = env.step(rng.uniform(-1, 1, size=4).astype(np.float32))
        projection = info["projection"]
        for name, requested in projection["requested_kw"].items():
            assert projection["applied_kw"][name] <= requested + 1e-9
            assert projection["clipped_kw"][name] >= -1e-9
