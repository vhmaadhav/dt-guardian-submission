"""Adapters: registry controllers inside the environment, and an SB3-style policy inside the runner."""

from pathlib import Path

import numpy as np
import pytest
import yaml

pytest.importorskip("gymnasium")

from dtg.dispatch.types import ActionKind  # noqa: E402
from dtg.experiments import metrics  # noqa: E402
from dtg.rl.env import DTGuardianEnv  # noqa: E402
from dtg.rl.policies import PolicyController, RegistryPolicy, rollout_plans, rollout_vectors, sb3_predict  # noqa: E402
from dtg.simulator.run import ScenarioRun, run_scenario  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SMOKE = str(ROOT / "scenarios" / "smoke.yaml")
KEY = [
    "dt_kva",
    "dt_p_kw",
    "ev_kw",
    "flex_kw",
    "curtailed_kw",
    "shifted_kw",
    "bau_kva",
    "top_oil_c",
    "hot_spot_c",
]


def _runner_with_policy(spec, predict):
    """The headline runner loop, with the policy as the scenario's controller."""

    def builder(**kwargs):
        return PolicyController(predict, **kwargs)

    run = ScenarioRun(spec, controller_builder=builder)
    for i in range(run.n_steps):
        ctx = run.begin_step(i)
        plan = run.plan_with(run.controller, ctx)
        run.apply(ctx, plan)
    return run.finish(write=False)


def test_registry_controller_runs_inside_env_with_runner_events():
    env = DTGuardianEnv(SMOKE)
    result = rollout_plans(env, RegistryPolicy("fixed_threshold"))
    actions = [e for e in result.events if e.type == "ACTION"]
    assert actions, "the smoke peak is above the fixed limit, so the baseline must act"
    assert {a.payload["kind"] for a in actions} <= {ActionKind.SHIFT.value, ActionKind.CURTAIL.value}
    assert len(metrics.compute(result)) == len(metrics.METRICS)


def test_registry_policy_checks_forecaster_requirement():
    env = DTGuardianEnv(SMOKE)
    env.reset(seed=0)
    plan = RegistryPolicy("oracle").act(env)  # smoke uses the oracle forecaster, so the check passes
    assert plan.t0 == env.current_context.t
    spec = yaml.safe_load(Path(SMOKE).read_text())
    spec["forecaster"] = {"name": "persistence"}
    env2 = DTGuardianEnv(spec)
    env2.reset(seed=0)
    with pytest.raises(ValueError, match="needs forecaster"):
        RegistryPolicy("oracle").act(env2)


def test_holding_evs_in_the_runner_reduces_ev_energy():
    baseline = run_scenario(SMOKE, write=False)
    hold = _runner_with_policy(SMOKE, lambda _: np.array([-1.0, 0.0, -1.0, 0.0]))
    assert hold.manifest["controller"] == "rl_policy"
    assert hold.timeseries.ev_kw.sum() < baseline.timeseries.ev_kw.sum()
    assert hold.timeseries.curtailed_kw.sum() == 0.0  # the AC fraction is zero, so nothing is curtailed


def test_env_and_runner_adapters_agree_on_the_same_policy():
    def predict(vector):
        # A deterministic function of the observation: charge EVs harder when the price is low.
        price = vector[-1]
        return np.array([1.0 - 2.0 * price, 0.5, 0.5, 0.0], dtype=np.float32)

    env = DTGuardianEnv(SMOKE)
    via_env = rollout_vectors(env, predict, seed=None)
    via_runner = _runner_with_policy(SMOKE, predict)
    assert via_env.timeseries[KEY].equals(via_runner.timeseries[KEY])


def test_sb3_style_predict_tuple_is_accepted():
    class Model:
        def predict(self, vector, deterministic=True):
            del vector, deterministic
            return np.array([0.0, 0.0, 0.0, 0.0], dtype=np.float32), None

    result = _runner_with_policy(SMOKE, sb3_predict(Model()))
    assert len(result.timeseries) == 96


def test_policy_controller_rejects_wrong_action_size():
    def predict(vector):
        del vector
        return np.zeros(3)

    with pytest.raises(ValueError, match="expected"):
        _runner_with_policy(SMOKE, predict)


def test_policy_controller_refuses_heat_alert_before_predicting():
    spec = {
        "name": "heat-alert-policy-test",
        "days": {"synthetic": {"tmax": 40, "tmin": 28}},
        "bess_kwh": 0,
        "heat_alert": {"dates": ["2025-05-15"], "level": "red", "source": "unit test"},
    }

    def predict(vector):
        pytest.fail("a policy without heat-alert support must not be evaluated")

    with pytest.raises(ValueError, match="heat-alert"):
        _runner_with_policy(spec, predict)
