"""Gymnasium environment: spaces, determinism, random smoke, equivalence, reward, domain randomisation."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("gymnasium")

from dtg.config import load_assumptions, value  # noqa: E402
from dtg.dispatch.types import Plan  # noqa: E402
from dtg.experiments import metrics  # noqa: E402
from dtg.rl.domain import DEFAULT_PATHS, leaf_range  # noqa: E402
from dtg.rl.env import DTGuardianEnv  # noqa: E402
from dtg.rl.observation import feature_names  # noqa: E402
from dtg.rl.policies import RegistryPolicy, rollout_plans  # noqa: E402
from dtg.rl.reward import TERM_NAMES  # noqa: E402
from dtg.simulator.run import run_scenario  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SMOKE = str(ROOT / "scenarios" / "smoke.yaml")
HOT_EVENING = str(ROOT / "scenarios" / "hot_evening.yaml")
KEY = [
    "ambient_c",
    "dt_p_kw",
    "dt_q_kvar",
    "dt_kva",
    "top_oil_c",
    "hot_spot_c",
    "loss_of_life_h",
    "curtailed_kw",
    "shifted_kw",
    "bau_kva",
    "ev_kw",
    "flex_kw",
    "supply_available",
    "fc_p50_kva",
    "tod_price_inr_kwh",
]


def _episode(env, actions, seed=None):
    """Run ``env`` with a fixed list of actions; return observations, rewards and the final info."""
    obs, _ = env.reset(seed=seed)
    observations, rewards = [obs], []
    info = {}
    for action in actions:
        obs, reward, terminated, truncated, info = env.step(action)
        observations.append(obs)
        rewards.append(reward)
        if truncated or terminated:
            break
    return np.stack(observations), np.asarray(rewards), info


def test_spaces_are_valid_and_documented():
    env = DTGuardianEnv(SMOKE)
    names = feature_names(8)
    assert env.observation_space.shape == (len(names),) == (50,)
    assert env.observation_space.dtype == np.float32
    assert np.all(env.observation_space.low == 0.0) and np.all(env.observation_space.high == 1.0)
    assert env.action_space.shape == (4,)
    assert env.action_names == ("ev_charge", "pump_on", "ac_curtail", "bess")
    assert np.all(env.action_space.low == -1.0) and np.all(env.action_space.high == 1.0)
    obs, info = env.reset(seed=0)
    assert env.observation_space.contains(obs)
    assert info["n_steps"] == 96
    with pytest.raises(ValueError):
        feature_names(0)


def test_observation_stays_in_bounds_for_random_episode():
    env = DTGuardianEnv(SMOKE)
    env.action_space.seed(1)
    observations, rewards, _ = _episode(env, [env.action_space.sample() for _ in range(96)], seed=1)
    assert observations.shape == (97, env.observation_space.shape[0])
    assert np.all((observations >= 0.0) & (observations <= 1.0))
    assert np.all(np.isfinite(rewards))


def test_reset_and_step_are_deterministic_with_seed():
    env = DTGuardianEnv(SMOKE)
    rng = np.random.default_rng(7)
    actions = [rng.uniform(-1, 1, size=4).astype(np.float32) for _ in range(96)]
    first_obs, first_rewards, _ = _episode(env, actions, seed=7)
    first_csv = env.run_result().timeseries.to_csv()
    second_obs, second_rewards, _ = _episode(env, actions, seed=7)
    second_csv = env.run_result().timeseries.to_csv()
    np.testing.assert_array_equal(first_obs, second_obs)
    np.testing.assert_array_equal(first_rewards, second_rewards)
    assert first_csv == second_csv


def test_random_policy_one_day_smoke():
    env = DTGuardianEnv(SMOKE)
    env.action_space.seed(3)
    obs, _ = env.reset(seed=3)
    truncations, clipped = [], 0
    for _ in range(96):
        obs, reward, terminated, truncated, info = env.step(env.action_space.sample())
        truncations.append(truncated)
        clipped += info["plant_clipped_notes"]
        assert terminated is False
        assert np.isfinite(reward)
        assert set(info["reward_terms"]) == set(TERM_NAMES)
        assert {"energy_inr", "ageing_inr"} <= set(info["reward_terms"])
    assert truncations == [False] * 95 + [True]
    assert clipped == 0, "the projection must leave the plant nothing to clip"
    result = env.run_result()
    assert len(result.timeseries) == 96
    assert len(metrics.compute(result)) == len(metrics.METRICS)


def test_no_control_replayed_through_env_matches_runner():
    env = DTGuardianEnv(SMOKE)
    replay = rollout_plans(env, RegistryPolicy("no_control"))
    reference = run_scenario(SMOKE, write=False)
    pd.testing.assert_frame_equal(
        replay.timeseries[KEY],
        reference.timeseries[KEY],
        check_exact=True,
    )
    # The env computes thermal headroom (the observation needs it); the no_control runner does not.
    # The applied headroom is the same quantity: no controller caps it, so it equals the env's headroom.
    headroom_cols = ("headroom_kva", "headroom_kva_applied")
    columns = [c for c in reference.timeseries.columns if c not in headroom_cols]
    assert replay.timeseries[columns].equals(reference.timeseries[columns])
    assert np.isfinite(replay.timeseries.headroom_kva).all()
    assert reference.timeseries.headroom_kva.isna().all()
    assert replay.timeseries.headroom_kva_applied.equals(replay.timeseries.headroom_kva)


def test_no_control_replay_matches_runner_over_three_days():
    env = DTGuardianEnv(HOT_EVENING)
    replay = rollout_plans(env, RegistryPolicy("no_control"))
    reference = run_scenario(HOT_EVENING, write=False)
    assert replay.timeseries[KEY].equals(reference.timeseries[KEY])
    assert replay.manifest["thermal_blocks"] == reference.manifest["thermal_blocks"] == 1  # contiguous days


def test_reward_is_negative_sum_of_nonnegative_terms():
    env = DTGuardianEnv(SMOKE, reward_scale=2.0)
    env.reset(seed=0)
    _, reward, _, _, info = env.step(np.zeros(4, dtype=np.float32))
    terms = info["reward_terms"]
    assert all(v >= 0.0 for v in terms.values())
    assert reward == pytest.approx(-2.0 * sum(terms.values()))


def test_reward_weights_come_from_the_assumptions_register():
    from dtg.rl.reward import RewardWeights

    cfg = load_assumptions()
    weights = RewardWeights.from_config(cfg)
    assert weights.energy == value(cfg, "dispatch.weights.energy")
    assert weights.discomfort == value(cfg, "dispatch.weights.discomfort")
    assert weights.fairness == value(cfg, "dispatch.weights.fairness")
    assert weights.unmet == value(cfg, "dispatch.weights.unmet")
    assert weights.unmet_essential == value(cfg, "dispatch.weights.unmet_essential")
    assert weights.slack == value(cfg, "dispatch.weights.slack")
    assert weights.degradation == value(cfg, "dispatch.weights.degradation")


def test_vector_policy_refuses_heat_alert_before_any_action():
    spec = {
        "name": "heat-alert-vector-test",
        "days": {"synthetic": {"tmax": 40, "tmin": 28}},
        "bess_kwh": 0,
        "heat_alert": {"dates": ["2025-05-15"], "level": "red", "source": "unit test"},
    }
    env = DTGuardianEnv(spec)
    env.reset(seed=0)
    with pytest.raises(ValueError, match="heat-alert"):
        env.step(np.ones(4, dtype=np.float32))
    assert env._i == 0
    assert not env.run.rows


@pytest.mark.parametrize("pump_action, missed_hours", [(-1.0, 4.0), (1.0, 0.0)])
def test_pump_requirement_is_priced_once_at_window_close(pump_action, missed_hours):
    spec = {
        "name": "pump-reward-test",
        "days": {"synthetic": {"tmax": 40, "tmin": 28}},
        "bess_kwh": 0,
        "events": {"overrides": {"disable": ["outages", "comms", "meter", "timeouts"]}},
    }
    env = DTGuardianEnv(spec, headroom=False)
    env.reset(seed=0)
    penalties = []
    for _ in range(96):
        t = env.current_context.t
        _, _, _, _, info = env.step([0.0, pump_action, 0.0, 0.0])
        if info["reward_terms"]["pump_shortfall_inr"]:
            penalties.append((t, info["reward_terms"]["pump_shortfall_inr"]))
    if missed_hours:
        assert len(penalties) == 1
        t, cost = penalties[0]
        assert (t.hour, t.minute) == (21, 45)
        cfg = env.run.cfg
        expected = (
            value(cfg, "pumps.count")
            * value(cfg, "pumps.rating_kw")
            * missed_hours
            * value(cfg, "dispatch.weights.unmet")
        )
        assert cost == pytest.approx(expected)
    else:
        assert penalties == []


def test_domain_randomisation_samples_ranges_reproducibly():
    cfg = load_assumptions()
    env = DTGuardianEnv(SMOKE, domain_randomisation=True)
    env.reset(seed=11)
    first = dict(env.overrides_applied)
    assert set(first) == set(DEFAULT_PATHS)
    for path, drawn in first.items():
        lo, hi = leaf_range(cfg, path)
        assert lo <= drawn <= hi
        assert value(env.run.cfg, path) == pytest.approx(drawn)
    env.reset(seed=11)
    assert env.overrides_applied == first
    env.reset(seed=12)
    assert env.overrides_applied != first
    # Reward weights and the ageing cost are never randomised.
    for path in ("dispatch.weights.energy", "dispatch.ageing.dt_replacement_cost_inr"):
        assert value(env.run.cfg, path) == value(cfg, path)


def test_domain_randomisation_rejects_paths_without_range():
    cfg = load_assumptions()
    with pytest.raises(ValueError, match="no range"):
        leaf_range(cfg, "tariff.grid_base_inr_kwh")


def test_step_after_episode_end_raises():
    env = DTGuardianEnv(SMOKE)
    env.reset(seed=0)
    for _ in range(96):
        env.step(np.zeros(4, dtype=np.float32))
    with pytest.raises(RuntimeError, match="episode is over"):
        env.step(np.zeros(4, dtype=np.float32))


def test_step_plan_rejects_illegal_plan_through_runner_checks():
    from dtg.dispatch.assets import Tier
    from dtg.dispatch.types import Action, ActionKind, WhyRecord

    env = DTGuardianEnv(SMOKE)
    env.reset(seed=0)
    t = env.current_context.t
    bad = WhyRecord("CLINIC", Tier.T0, "illegal test action", 0.0, None, 0.0, 0.0, None)
    plan = Plan(t, [Action(t, "CLINIC", ActionKind.CURTAIL, 1.0, bad)], [], "optimal", 0.0)
    with pytest.raises(ValueError, match="unknown load|T0"):
        env.step_plan(plan)


@pytest.mark.slow
def test_gymnasium_env_checker_passes():
    from gymnasium.utils.env_checker import check_env

    check_env(DTGuardianEnv(SMOKE), skip_render_check=True)
