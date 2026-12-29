"""Adapters between the RL environment and the runner's controllers, in both directions.

* :class:`RegistryPolicy` runs any registry controller (``no_control``, ``dt_guardian``, ``fixed_threshold``,
  ``tariff_dr``, ``battery_only``, ``oracle`` and the ablations) inside
:class:`dtg.rl.env.DTGuardianEnv`. Its plan
  goes through :meth:`dtg.simulator.run.ScenarioRun.plan_with`, so the injected-timeout fallback and the
events are
  the runner's own.
* :class:`PolicyController` wraps an SB3-style policy (any callable ``obs -> action``, or an object with
  ``predict``) as a runner :class:`~dtg.dispatch.types.Controller`. Pass it to
  ``ScenarioRun(spec, controller_builder=...)`` and the policy runs in the headline runner on the same plant.

Neither adapter imports Gymnasium, so the controller side works without the ``[rl]`` extra.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from dtg.dispatch.registry import build_controller, resolve_controller
from dtg.dispatch.types import Plan
from dtg.rl.observation import ObservationBuilder
from dtg.rl.safety import ACTION_DIM, project
from dtg.simulator.run import RunResult, horizon


class RegistryPolicy:
    """Evaluate a registry controller inside the environment, one plan per step."""

    def __init__(self, name: str, params: dict[str, Any] | None = None) -> None:
        self.entry = resolve_controller(name)
        self.name = name
        self.params = dict(params or {})
        self._run = None
        self._controller = None

    def act(self, env) -> Plan:
        """Return the controller's plan for the environment's current step. Call before ``env.step_plan``."""
        run = env.run
        if run is None:
            raise RuntimeError("call reset() before act()")
        if run is not self._run:
            if self.entry.forecaster is not None and run.fc_name != self.entry.forecaster:
                raise ValueError(
                    f"controller {self.name!r} needs forecaster {self.entry.forecaster!r}, "
                    f"the scenario uses {run.fc_name!r}"
                )
            self._controller = build_controller(
                self.name,
                self.params,
                cfg=run.cfg,
                plant=run.plant,
                loadset=run.loads,
                thermal=run.params,
                criterion=run.criterion,
                ambient_fc=run.ambient_fc,
            )
            self._run = run
        return run.plan_with(self._controller, env.current_context)


class PolicyController:
    """An SB3-style policy as a runner controller: observation, prediction, safety projection, plan.

    ``predict`` is called with the observation vector (see :mod:`dtg.rl.observation`) and returns the action
    (see :mod:`dtg.rl.safety`). A tuple return (as SB3's ``predict`` gives) uses its first element. Use
    :func:`sb3_predict` for a stable-baselines3 model. ``horizon_obs_steps`` must match the environment the
    policy was trained in.
    """

    needs_headroom = True
    uses_optimiser = False

    def __init__(
        self,
        predict: Callable[[np.ndarray], Any] | Any,
        *,
        cfg: dict,
        plant,
        loadset,
        thermal,
        criterion,
        ambient_fc: pd.Series,
        horizon_obs_steps: int = 8,
        name: str = "rl_policy",
    ) -> None:
        del criterion
        self.name = name
        self._predict = predict.predict if hasattr(predict, "predict") else predict
        self.plant = plant
        self.loadset = loadset
        self.ambient_fc = ambient_fc
        self.flex = {f.id: f for f in loadset.flex_loads}
        self.observation = ObservationBuilder(cfg, plant, loadset, thermal, horizon_steps=horizon_obs_steps)
        self.last_projection = None

    def plan(self, obs, forecast, headroom_kva, loads, signals) -> Plan:
        del loads  # the projection uses the full load set, as the runner's eligibility rules do
        if signals.heat_alert_mask() is not None:
            raise ValueError(
                "vector RL policies do not support heat-alert protection or reserve; "
                "use a heat-aware registry controller"
            )
        t = pd.Timestamp(obs.t)
        supply = bool(signals.supply_available[0])
        vector = self.observation.build(
            obs=obs,
            forecast=forecast,
            headroom_kva=headroom_kva,
            ambient_fc_c=horizon(self.ambient_fc, forecast.index),
            supply=supply,
        )
        action = self._act(vector)
        projection = project(
            action,
            t=t,
            supply=supply,
            pv_kw=float(signals.pv_fc_kw[0]),
            loads=self.loadset,
            plant=self.plant,
            flex=self.flex,
            endpoint_online=obs.endpoint_online,
        )
        self.last_projection = projection
        return Plan(t, projection.actions, [], "optimal", 0.0)

    def _act(self, vector: np.ndarray) -> np.ndarray:
        out = self._predict(vector)
        if isinstance(out, tuple):
            out = out[0]
        action = np.asarray(out, dtype=float).reshape(-1)
        if action.shape != (ACTION_DIM,):
            raise ValueError(f"policy returned {action.shape}, expected ({ACTION_DIM},)")
        return action


def sb3_predict(model, *, deterministic: bool = True) -> Callable[[np.ndarray], np.ndarray]:
    """Wrap a stable-baselines3 model's ``predict`` for :class:`PolicyController` (no SB3 import here)."""

    def predict(vector: np.ndarray) -> np.ndarray:
        action, _ = model.predict(vector, deterministic=deterministic)
        return action

    return predict


def rollout_plans(env, policy: RegistryPolicy, *, seed: int | None = None) -> RunResult:
    """Run one episode of a registry controller inside ``env`` and return its :class:`RunResult`."""
    env.reset(seed=seed)
    done = False
    while not done:
        _, _, terminated, truncated, _ = env.step_plan(policy.act(env))
        done = terminated or truncated
    return env.run_result()


def rollout_vectors(env, predict: Callable[[np.ndarray], Any], *, seed: int | None = None) -> RunResult:
    """Run one episode of an observation-to-action policy via ``env.step``; return its :class:`RunResult`."""
    obs, _ = env.reset(seed=seed)
    done = False
    while not done:
        action = predict(obs)
        if isinstance(action, tuple):
            action = action[0]
        obs, _, terminated, truncated, _ = env.step(action)
        done = terminated or truncated
    return env.run_result()
