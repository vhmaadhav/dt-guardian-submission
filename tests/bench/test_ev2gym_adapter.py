"""Tests for the EV2Gym benchmark adapter (task #116).

Two groups:

* Fake-environment tests need only the core install (PuLP + HiGHS). They check how the adapter maps a
  one-charger, one-EV state onto charger actions and how it respects the transformer limit.
* Real-simulator tests need the optional ``[bench]`` extra (``ev2gym``). They skip cleanly without it.
  Each runs a 6-hour (24-step) episode, not a benchmark.
"""

from __future__ import annotations

from types import SimpleNamespace as NS

import numpy as np
import pytest

from dtg.bench.ev2gym_adapter import EV2GymMilpPolicy, MilpPolicyConfig

N_STEPS = 8
DT_MIN = 15
KW_CH = 32.0 * 400.0 * np.sqrt(3.0) / 1000.0  # charger-side kW at 32 A, 3 phases, 400 V


def _fake_env(*, limit_kw: float = 100.0, connected: bool = True, desired: float = 50.0, depart: int = 7):
    ev = NS(
        max_ac_charge_power=11.0,
        max_discharge_power=-11.0,
        charge_efficiency=0.95,
        discharge_efficiency=0.95,
        current_capacity=20.0,
        desired_capacity=desired,
        battery_capacity=60.0,
        min_battery_capacity=5.0,
        battery_capacity_at_arrival=20.0,
        transition_soc=1.0,
        time_of_departure=depart,
        ev_phases=3,
    )
    cs = NS(
        id=0,
        n_ports=1,
        phases=3,
        voltage=400.0,
        max_charge_current=32.0,
        max_discharge_current=-32.0,
        connected_transformer=0,
        evs_connected=[ev if connected else None],
    )
    zeros = np.zeros(N_STEPS)
    tr = NS(
        inflexible_load=zeros.copy(),
        solar_power=zeros.copy(),
        inflexible_load_forecast=zeros.copy(),
        pv_generation_forecast=zeros.copy(),
        get_power_limits=lambda step, horizon: np.full(horizon, limit_kw),
    )
    return NS(
        current_step=0,
        number_of_ports=1,
        simulation_length=N_STEPS,
        timescale=DT_MIN,
        config={"v2g_enabled": True},
        charging_stations=[cs],
        transformers=[tr],
        charge_prices=np.full((1, N_STEPS), -0.2),  # EV2Gym convention: charging price is negative
        discharge_prices=np.full((1, N_STEPS), 0.3),
    )


def test_ev_max_ac_power_maps_to_charger_fraction():
    policy = EV2GymMilpPolicy()
    action = policy.get_action(_fake_env(limit_kw=100.0))
    # The EV accepts 11 kW AC, below the charger's 22.17 kW, so the action is 11 / 22.17.
    assert action.shape == (1,)
    assert action[0] == pytest.approx(11.0 / KW_CH, abs=1e-6)


def test_transformer_limit_binds_and_is_not_overloaded():
    policy = EV2GymMilpPolicy()
    action = policy.get_action(_fake_env(limit_kw=5.0))
    # Battery-side flow eta * P_charger must equal the 5 kW limit when there is no base load.
    expected = (5.0 / 0.95) / KW_CH
    assert action[0] == pytest.approx(expected, abs=1e-4)
    assert policy.diagnostics["planned_overload_kwh"] == pytest.approx(0.0, abs=1e-6)


def test_idle_port_gets_zero_and_no_solve():
    policy = EV2GymMilpPolicy()
    action = policy.get_action(_fake_env(connected=False))
    assert np.array_equal(action, np.zeros(1))
    assert policy.diagnostics["solves"] == 0


@pytest.mark.parametrize("limit_kw", [0.0, 5.0, 100.0])
def test_policy_returns_finite_actions_in_range(limit_kw):
    action = EV2GymMilpPolicy(MilpPolicyConfig(horizon_steps=4)).get_action(_fake_env(limit_kw=limit_kw))
    assert np.all(np.isfinite(action))
    assert np.all(action >= -1.0) and np.all(action <= 1.0)


# 24 steps (6 h). Shorter episodes are not usable: EV2Gym's loader redraws arrivals until at least one EV
# spawns (utilities/loaders.py load_ev_profiles), and a short episode with a 180-min minimum stay may spawn
# none, so the loop never ends.
REAL_STEPS = 24


def _real_config(tmp_path, steps: int = REAL_STEPS):
    from pathlib import Path

    import ev2gym

    from dtg.bench.ev2gym_adapter import resolve_config

    template_dir = Path(ev2gym.__file__).resolve().parent / "example_config_files"
    return resolve_config(
        template_dir / "V2GProfitPlusLoads.yaml",
        tmp_path / "cfg.yaml",
        {"number_of_charging_stations": 10, "simulation_length": steps},
    )


def _run_episode(config_path, seed: int):
    from dtg.bench.ev2gym_adapter import make_env

    env = make_env(config_path, seed)
    policy = EV2GymMilpPolicy()
    actions = []
    while True:
        action = policy.get_action(env)
        actions.append(action.copy())
        _obs, _reward, done, _truncated, _info = env.step(action)
        if done:
            break
    return np.stack(actions), dict(env.stats), policy


@pytest.mark.slow  # runs real 6 h episodes: Kaggle test-all, not the laptop fast suite
def test_real_episode_actions_are_valid(tmp_path):
    # Shape (steps, ports), finite, within the charger action range, and EV2Gym's stats are readable.
    pytest.importorskip("ev2gym")
    cfg = _real_config(tmp_path)
    actions, stats, policy = _run_episode(cfg, seed=1)
    assert actions.shape[0] == REAL_STEPS
    assert actions.shape[1] >= 1
    assert np.all(np.isfinite(actions))
    assert np.all(actions >= -1.0 - 1e-9) and np.all(actions <= 1.0 + 1e-9)
    assert policy.diagnostics["solves"] > 0
    assert np.isfinite(float(stats["total_profits"]))
    assert float(stats["total_transformer_overload"]) >= 0.0


@pytest.mark.slow  # runs real 6 h episodes: Kaggle test-all, not the laptop fast suite
def test_real_episode_is_deterministic_with_seed(tmp_path):
    pytest.importorskip("ev2gym")
    cfg = _real_config(tmp_path)
    a1, s1, _ = _run_episode(cfg, seed=3)
    a2, s2, _ = _run_episode(cfg, seed=3)
    assert np.array_equal(a1, a2)
    assert float(s1["total_profits"]) == pytest.approx(float(s2["total_profits"]), abs=1e-9)
    assert float(s1["total_energy_charged"]) == pytest.approx(float(s2["total_energy_charged"]), abs=1e-9)


def test_resolve_config_applies_overrides_and_absolute_paths(tmp_path):
    pytest.importorskip("ev2gym")
    import yaml

    cfg_path = _real_config(tmp_path, steps=5)
    cfg = yaml.safe_load(cfg_path.read_text())
    assert cfg["simulation_length"] == 5
    assert cfg["number_of_charging_stations"] == 10
    assert str(cfg["ev_specs_file"]).startswith("/")


# ---- Model-level consistency (no EV2Gym episode is run) -------------------------------------------------
# Both formulations are checked on the same tiny world: two stations, two EVs present at step 0, one shared
# transformer. With full information and an identical EV set, the offline oracle and the rolling MILP solve
# the same problem, so their objectives must agree. Oracle >= rolling then holds with equality here.


def _ev(*, location, depart, desired, cap=20.0, battery=60.0):
    return NS(
        location=location,
        time_of_arrival=0,
        time_of_departure=depart,
        max_ac_charge_power=11.0,
        max_discharge_power=-11.0,
        charge_efficiency=0.95,
        discharge_efficiency=0.95,
        current_capacity=cap,
        battery_capacity_at_arrival=cap,
        desired_capacity=desired,
        battery_capacity=battery,
        min_battery_capacity=5.0,
        transition_soc=1.0,
        ev_phases=3,
    )


def _world(evs, *, n_steps=6, limit_kw=12.0, charge=None, discharge=None):
    stations = []
    for cs_id in sorted({ev.location for ev in evs}):
        stations.append(
            NS(
                id=cs_id,
                n_ports=1,
                phases=3,
                voltage=400.0,
                max_charge_current=32.0,
                max_discharge_current=-32.0,
                connected_transformer=0,
                evs_connected=[next(ev for ev in evs if ev.location == cs_id)],
            )
        )
    zeros = np.zeros(n_steps)
    tr = NS(
        inflexible_load=zeros.copy(),
        solar_power=zeros.copy(),
        inflexible_load_forecast=zeros.copy(),
        pv_generation_forecast=zeros.copy(),
        max_power=np.full(n_steps, limit_kw),
        get_power_limits=lambda step, horizon: np.full(horizon, limit_kw),
    )
    n_cs = len(stations)
    charge = np.array(charge if charge is not None else [[-0.10, -0.30, -0.05, -0.40, -0.20, -0.15]] * n_cs)
    default_dis = [0.35, 0.10, 0.30, 0.10, 0.25, 0.20]
    discharge = np.array(discharge if discharge is not None else [default_dis] * n_cs)
    return NS(
        current_step=0,
        number_of_ports=n_cs,
        simulation_length=n_steps,
        timescale=DT_MIN,
        config={"v2g_enabled": True},
        charging_stations=stations,
        transformers=[tr],
        EVs_profiles=list(evs),
        charge_prices=charge,
        discharge_prices=discharge,
    )


def test_oracle_objective_matches_rolling_when_information_is_identical():
    from dtg.bench.ev2gym_adapter import HighsOfflineOracle

    evs = [_ev(location=0, depart=4, desired=40.0), _ev(location=1, depart=5, desired=45.0)]
    world = _world(evs, limit_kw=12.0)  # limit binds: two EVs at 11 kW each would need 22 kW

    rolling = EV2GymMilpPolicy(MilpPolicyConfig(horizon_steps=6))
    rolling.get_action(world)
    oracle = HighsOfflineOracle(MilpPolicyConfig(horizon_steps=6))
    oracle.get_action(world)

    assert oracle.model_objective is not None
    assert rolling.last_objective == pytest.approx(oracle.model_objective, rel=1e-6, abs=1e-6)
    # Perfect information on the same objective cannot be worse than the rolling policy.
    assert oracle.model_objective <= rolling.last_objective + 1e-6  # minimisation: lower cost is better


def test_horizon_end_does_not_credit_charging_after_the_episode():
    # An EV that departs after the episode ends gets no more charging time than one leaving on the last step.
    n = 6
    inside = _world([_ev(location=0, depart=n - 1, desired=50.0)], n_steps=n, limit_kw=100.0)
    beyond = _world([_ev(location=0, depart=n + 20, desired=50.0)], n_steps=n, limit_kw=100.0)
    a_inside = EV2GymMilpPolicy(MilpPolicyConfig(horizon_steps=n)).get_action(inside)
    a_beyond = EV2GymMilpPolicy(MilpPolicyConfig(horizon_steps=n)).get_action(beyond)
    assert a_beyond[0] == pytest.approx(a_inside[0], abs=1e-6)


@pytest.mark.slow  # two real 6 h episodes: Kaggle test-all, not the laptop fast suite
def test_oracle_realised_objective_at_least_rolling_on_seeded_episode(tmp_path):
    # Realised objective = EV2Gym profit minus the same unmet and overload penalties the policies optimise.
    # On this seeded 6 h episode the clairvoyant oracle must not realise a worse objective than the MILP.
    pytest.importorskip("ev2gym")
    from dtg.bench.ev2gym_adapter import HighsOfflineOracle, MilpWeights, make_env

    cfg = _real_config(tmp_path)
    w = MilpWeights()

    def realised(policy):
        env = make_env(cfg, 0)
        done = False
        while not done:
            _o, _r, done, _t, _i = env.step(policy.get_action(env))
        unmet = sum(max(0.0, float(e.desired_capacity) - float(e.current_capacity)) for e in env.EVs)
        overload_kwh = float(env.stats["total_transformer_overload"]) * float(env.timescale) / 60.0
        profit = float(env.stats["total_profits"])
        return profit - w.unmet_eur_per_kwh * unmet - w.overload_eur_per_kwh * overload_kwh

    rolling = realised(EV2GymMilpPolicy())
    oracle = realised(HighsOfflineOracle())
    assert oracle >= rolling - 1e-6
