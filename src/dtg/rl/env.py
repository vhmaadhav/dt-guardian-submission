"""Gymnasium environment around the DT Guardian closed-loop simulator.

``DTGuardianEnv(scenario)`` runs the same plant, thermal model, events, forecaster and logging as
:func:`dtg.simulator.run.run_scenario`: it drives :class:`dtg.simulator.run.ScenarioRun` one step at a
time, with
external control. One episode is the whole scenario index (its days, in order), so ``truncated`` is True
at the
last step. There is no failure termination: a constraint breach is a cost, not an end.

Two ways to act, both logged identically by the runner's ``apply``:

* :meth:`DTGuardianEnv.step` takes the aggregate action (``Box(-1, 1, (4,))``, see :mod:`dtg.rl.safety`).
  The safety projection maps it to plant actions that honour tier, consent, window, curtailment and battery
  limits. The projection never produces an illegal action; it clips.
* :meth:`DTGuardianEnv.step_plan` takes a :class:`dtg.dispatch.types.Plan` directly. This is how the registry
  controllers run inside the environment (:mod:`dtg.rl.policies`). The runner's ``check_actions`` still
applies.

Observation: :mod:`dtg.rl.observation` (``Box(0, 1, (D,))``). Reward: :mod:`dtg.rl.reward` (negative
cost, INR-
equivalent, using the MILP's weights). ``info`` carries the per-step reward terms, the projection report
and the
timeseries row. For evaluation, :meth:`run_result` returns the :class:`RunResult` that
:func:`dtg.experiments.metrics.compute` reads.

SYNTHETIC: loads, faults and forecast errors are synthetic (see the runner's docstring).
"""

from __future__ import annotations

import copy
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import gymnasium as gym
import numpy as np
import yaml
from gymnasium import spaces

from dtg.config import load_assumptions
from dtg.dispatch.assets import ControlLevel
from dtg.dispatch.types import Plan
from dtg.rl.domain import resolve_paths, sample_overrides
from dtg.rl.observation import ObservationBuilder, feature_names
from dtg.rl.reward import RewardModel
from dtg.rl.safety import ACTION_DIM, ACTION_NAMES, Projection, project
from dtg.rng import DEFAULT_SEED
from dtg.schema import STEP
from dtg.simulator.run import RunResult, ScenarioRun, StepContext


def _load_spec(scenario: dict | str | Path) -> dict:
    if isinstance(scenario, (str, Path)):
        return yaml.safe_load(Path(scenario).read_text())
    return copy.deepcopy(dict(scenario))


class DTGuardianEnv(gym.Env):
    """One scenario as a Gymnasium episode. See the module docstring.

    ``domain_randomisation``: ``None`` (the scenario as written), ``True`` (the default paths in
    :mod:`dtg.rl.domain`) or a list of assumption paths to sample from their ranges on each reset.
    ``headroom``: compute the thermal headroom for the observation and the slack term (default True).
    ``reward_scale``: multiplies the reward; the cost terms stay in INR-equivalent units.
    """

    metadata = {"render_modes": []}

    def __init__(
        self,
        scenario: dict | str | Path,
        *,
        horizon_obs_steps: int = 8,
        domain_randomisation: bool | Sequence[str] | None = None,
        headroom: bool = True,
        reward_scale: float = 1.0,
    ) -> None:
        super().__init__()
        self._spec = _load_spec(scenario)
        self.horizon_obs_steps = int(horizon_obs_steps)
        self.domain_paths = resolve_paths(domain_randomisation)
        self.headroom = bool(headroom)
        self.reward_scale = float(reward_scale)
        feature_count = len(feature_names(self.horizon_obs_steps))
        self.observation_names = feature_names(self.horizon_obs_steps)
        self.action_names = ACTION_NAMES
        self.observation_space = spaces.Box(low=0.0, high=1.0, shape=(feature_count,), dtype=np.float32)
        self.action_space = spaces.Box(low=-1.0, high=1.0, shape=(ACTION_DIM,), dtype=np.float32)
        self.run: ScenarioRun | None = None
        self.overrides_applied: dict[str, float] = {}
        self._reward: RewardModel | None = None
        self._observation: ObservationBuilder | None = None
        self._ctx: StepContext | None = None
        self._obs: np.ndarray | None = None
        self._i = 0

    # ------------------------------------------------------------------ gymnasium API

    def reset(self, *, seed: int | None = None, options: dict | None = None):
        """Start an episode. ``seed`` picks the realisation (weather days, loads, events, forecast errors and
        domain parameters). Without a seed the scenario's own seed is used, so the default episode is the
        scenario as written."""
        super().reset(seed=seed)
        episode_seed = int(seed) if seed is not None else int(self._spec.get("seed", DEFAULT_SEED))
        drawn = (
            sample_overrides(load_assumptions(), self.domain_paths, episode_seed) if self.domain_paths else {}
        )
        spec = dict(self._spec)
        spec["seed"] = episode_seed
        spec["overrides"] = {**dict(self._spec.get("overrides", {})), **drawn}
        self.run = ScenarioRun(spec, external_control=True, headroom=self.headroom)
        self.overrides_applied = drawn
        self._reward = RewardModel(self.run.cfg, self.run.params, self.run.criterion, self.run.flex)
        self._observation = ObservationBuilder(
            self.run.cfg,
            self.run.plant,
            self.run.loads,
            self.run.params,
            horizon_steps=self.horizon_obs_steps,
        )
        self._i = 0
        self._ctx = self.run.begin_step(0)
        self._obs = self._observe(self._ctx)
        return self._obs.copy(), self._reset_info()

    def step(self, action):
        """Apply the aggregate action through the safety projection, then advance one step."""
        ctx = self._active_context()
        if self.run.alert_steps is not None and self.run.alert_steps.any():
            raise ValueError(
                "vector RL actions do not support heat-alert protection or reserve; "
                "use step_plan with a heat-aware registry controller"
            )
        projection = project(
            action,
            t=ctx.t,
            supply=ctx.supply,
            pv_kw=ctx.pv_kw,
            loads=self.run.loads,
            plant=self.run.plant,
            flex=self.run.flex,
            endpoint_online=ctx.obs.endpoint_online,
        )
        plan = Plan(ctx.t, projection.actions, [], "optimal", 0.0)
        return self._advance(plan, projection)

    def step_plan(self, plan: Plan):
        """Apply a controller's plan for the current step (the registry-controller path). Returns as step."""
        self._active_context()
        return self._advance(plan, None)

    def close(self):
        self.run = None

    # ------------------------------------------------------------------ evaluation helpers

    @property
    def current_context(self) -> StepContext:
        """What a controller sees at the current step (valid between reset and the last step)."""
        return self._active_context()

    def run_result(self) -> RunResult:
        """The run so far as a :class:`RunResult` (no files written), for :mod:`dtg.experiments.metrics`."""
        if self.run is None:
            raise RuntimeError("call reset() before run_result()")
        return self.run.finish(write=False)

    # ------------------------------------------------------------------ internals

    def _observe(self, ctx: StepContext) -> np.ndarray:
        assert self._observation is not None
        return self._observation.build(
            obs=ctx.obs,
            forecast=ctx.forecast,
            headroom_kva=ctx.headroom_kva,
            ambient_fc_c=ctx.ambient_fc_c,
            supply=ctx.supply,
        )

    def _active_context(self) -> StepContext:
        if self.run is None or self._ctx is None:
            raise RuntimeError("call reset() before stepping the environment")
        if self._i >= self.run.n_steps:
            raise RuntimeError("the episode is over; call reset()")
        return self._ctx

    def _departure_shortfall(self, t) -> float:
        """Energy still needed by controllable sessions that depart at the end of this step."""
        assert self.run is not None
        end = t + STEP
        shortfall = 0.0
        for sid, s in self.run.plant.device_states(t)["ev"].items():
            if self.run.flex[sid].controllable and s["departure"] == end and s["remaining_kwh"] > 1e-9:
                shortfall += s["remaining_kwh"]
        return shortfall

    def _pump_shortfall(self, t) -> float:
        """Price unmet daily pump energy once, when its allowed service window closes."""
        end = t + STEP
        states = self.run.plant.device_states(t)["pumps"]
        shortfall = 0.0
        for pid, state in states.items():
            load = self.run.flex[pid]
            if (
                not load.controllable
                or load.daily_run_h is None
                or load.window is None
                or end.time() != load.window[1]
            ):
                continue
            need_min = max(0.0, load.daily_run_h * 60.0 - state["run_minutes_today"])
            shortfall += need_min * load.p_max_kw / 60.0
        return shortfall

    def _advance(self, plan: Plan, projection: Projection | None):
        assert self.run is not None and self._reward is not None
        ctx = self._active_context()
        record = self.run.apply(ctx, plan)
        eligible_ac = [
            cid
            for cid, f in self.run.flex.items()
            if f.control is ControlLevel.OPT_IN and f.controllable and ctx.obs.endpoint_online.get(cid, True)
        ]
        shortfall = self._departure_shortfall(ctx.t)
        reward, terms = self._reward.evaluate(
            t=ctx.t,
            result=record.result,
            row=record.row,
            supply=ctx.supply,
            headroom_now=float(ctx.headroom_kva[0]),
            eligible_ac=eligible_ac,
            ev_shortfall_kwh=shortfall,
            pump_shortfall_kwh=self._pump_shortfall(ctx.t),
        )
        self._i += 1
        done = self._i >= self.run.n_steps
        if not done:
            self._ctx = self.run.begin_step(self._i)
            self._obs = self._observe(self._ctx)
        assert self._obs is not None
        clipped_notes = sum("clipped" in note for note in record.result.notes)
        info: dict[str, Any] = {
            "t": ctx.t.isoformat(),
            "supply_available": bool(ctx.supply),
            "reward_terms": {k: float(v) for k, v in terms.items()},
            "reward_scale": self.reward_scale,
            "actions_issued": len(plan.actions),
            "plant_clipped_notes": int(clipped_notes),
            "timeseries_row": {
                k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in record.row.items()
            },
            "episode_done": bool(done),
        }
        if projection is not None:
            info["projection"] = {
                "requested_kw": dict(projection.requested_kw),
                "applied_kw": dict(projection.applied_kw),
                "clipped_kw": projection.clipped_kw,
                "out_of_range": projection.out_of_range,
                "voided": projection.voided,
            }
        return self._obs.copy(), float(self.reward_scale * reward), False, done, info

    def _reset_info(self) -> dict[str, Any]:
        assert self.run is not None and self._ctx is not None
        return {
            "t": self._ctx.t.isoformat(),
            "n_steps": self.run.n_steps,
            "overrides_applied": dict(self.overrides_applied),
            "controller": self.run.controller_name,
        }
