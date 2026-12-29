# RL environment (#118)

Status: built and tested. **No training has run.** Every load, fault and forecast error is SYNTHETIC
(see `docs/assumptions.md`); RL results are simulation results, not field measurements.

`DTGuardianEnv` wraps the closed-loop simulator so an RL agent, or any external controller, is trained and
evaluated on the same plant, thermal model, events, forecaster and metrics as the MILP. It is a Gymnasium
environment (`gymnasium==1.4.0`, extra `[rl]`); the controller adapters need no Gymnasium.

## Layout

| Module | What |
|---|---|
| `src/dtg/rl/env.py` | `DTGuardianEnv`: reset, step (aggregate action through the projection), step_plan (a controller's plan), run_result |
| `src/dtg/rl/observation.py` | `feature_names`, `ObservationBuilder`: the observation vector |
| `src/dtg/rl/safety.py` | `project`: the deterministic safety projection, action names and sizes |
| `src/dtg/rl/reward.py` | `RewardModel`, `RewardWeights`: per-step cost terms from the MILP weights |
| `src/dtg/rl/domain.py` | `sample_overrides`, `DEFAULT_PATHS`: domain randomisation from assumption ranges |
| `src/dtg/rl/policies.py` | `RegistryPolicy` (registry controller inside the env), `PolicyController` (SB3-style policy as a runner controller), `sb3_predict`, `rollout_plans`, `rollout_vectors` |
| `src/dtg/simulator/run.py` | `ScenarioRun`: the stepwise core (`begin_step`, `plan_with`, `apply`, `finish`); `run_scenario` is the same loop |

The runner split keeps `run_scenario` byte-identical to the pre-split loop. `tests/simulator/test_run_regression.py`
compares key columns and events with fixtures written before the split (no-control and dt_guardian smoke, a
three-day no-control run, a battery-only busbar outage run). `tests/simulator/test_base_regression.py` compares
the no-control smoke and hot-evening one-day runs with the merged `astra/runner-forecaster` fixtures; the
stepwise core carries that branch's heat-alert, LV feeder proxy, binding-constraint and escalation-basis
behaviour, and the `v_proxy_*`, `reverse_flow_kw`, `binding_constraint` and `heat_alert*` columns are logged.

## Episodes

- One episode is the whole scenario index, so a `days: {pick: ..., n: 3}` scenario is a three-day episode.
  `truncated` is True at the last step. There is no failure termination; a constraint breach is a cost.
- `reset(seed=s)` picks the realisation: weather day picks, loads, outages, meter faults, ambient forecast errors
  and the domain draw all follow `s`. `reset()` with no seed uses the scenario's own seed, so the default episode
  is the scenario as written.
- Each reset rebuilds the scenario (about 0.3 s for three days). A step costs about 8.5 ms on the laptop
  (random policy, projection and reward included), against about 0.3 s per step for the dt_guardian MILP.

## Observation (`Box(0, 1, (50,), float32)` with 8 forecast steps)

Every feature is clipped to [0, 1]; a sign is mapped as `(x + 1) / 2`. Order: `feature_names(horizon_steps)`.

| Group | Features | Scale |
|---|---|---|
| Time and season | `time_sin`, `time_cos` (time of day), `season_summer` (tariff summer months) | (x+1)/2; 0/1 |
| Ambient | `ambient_now`, `ambient_fc_k` for k = 0..7 (forecast, 2 h) | 0 to 50 °C |
| DT forecast | `dt_p10_fc_k`, `dt_p50_fc_k`, `dt_p90_fc_k` for k = 0..7 | kVA / (2 x rated kVA) |
| Thermal | `top_oil`, `hot_spot`, `headroom_now` (largest load now) | 0 to 150 °C; kVA / (2 x rated kVA) |
| Battery | `bess_soc` (0 without a battery), `bess_present` | SoC 0 to 1 |
| Supply | `supply_available` (1 when on), `outage_elapsed` (steps without supply / 96) | 0 to 1 |
| EV | `ev_energy_remaining` (controllable, present sessions), `ev_present` (count / vehicles) | fleet need (vehicles x 5 kWh); count |
| Pumps | `pump_run_remaining` (run-minutes left today / target) | 0 to 1 |
| AC circuits | `ac_available_frac` (circuits with budget left this step), `ac_budget_remaining` | 0 to 1 |
| Price | `price_grid` (ToD grid price), `price_ev` (EV tariff) | grid base x 1.15; EV tariff |

Count: 18 + 4 x horizon_steps features (50 at 8 steps). Headroom is computed in the environment
(`headroom=True`), so the observation has it on every step.

## Action (`Box(-1, 1, (4,), float32)`)

Names: `ev_charge`, `pump_on`, `ac_curtail`, `bess`. The first three map `a` to a fraction `(a + 1) / 2`.

| Component | Meaning | Plant action |
|---|---|---|
| `ev_charge` | fraction of available charger power, for each eligible present session that still needs energy | SHIFT, `kw = fraction x available_kw` |
| `pump_on` | fraction of rated power, for each eligible pump | SHIFT, always issued (a pump with no action runs its BAU schedule) |
| `ac_curtail` | fraction of each eligible opt-in circuit's BAU demand | CURTAIL, only within the continuous and daily limits |
| `bess` | `a < 0` charges at `-a x p_max`; `a > 0` discharges at `a x p_max` | BESS_CHARGE or BESS_DISCHARGE |

One aggregate fraction per device group is deliberate. The policy does not see individual sessions; per-session
control would need a different action space.

## Safety projection (`dtg.rl.safety.project`)

Deterministic: the same observation state and action always give the same plant actions. It never produces an
action on a load that is not `controllable` (consent, not behavioural) or that is below T2, so T0, T1,
behavioural and non-consenting loads are never targeted. `check_actions` passes on every output. Rules:

1. **Outage** (`supply_available` False): no physical action is issued (the plant voids them anyway). The battery
   islands the critical bus on its own. `Projection.voided` is True.
2. **EV**: eligible sessions only; present, with energy still needed. `kw = fraction x available_kw`, so the
   charger rate, the remaining energy and the capacity limit all hold. Sessions outside the eligible set keep BAU.
3. **Pumps**: eligible pumps only. `kw = fraction x rated`, clipped to the window (`pumps.window`, the MILP's
   rule), to the remaining daily run-minutes, and to zero without supply.
4. **AC circuits**: eligible opt-in circuits only. `kw = fraction x BAU`. Withheld when the continuous
   (`max_curtail_continuous_min`) or daily (`max_curtail_daily_min`) limit would be exceeded, which is checked
   against the plant counters as the MILP does (`safe_actions`).
5. **Battery**: power is `min(request, p_max, energy limit, discharge cap)`. The cap is the plant's: critical
   demand on the critical bus, or the expected net busbar load (after the projected actions, less PV) on
   `lv_busbar`, or unlimited with `allow_export`. Charging is limited by SoC headroom and `p_max`.
6. Out-of-range or NaN action components are clipped (NaN is 0). The count goes to `info["projection"]`.

`info["projection"]` reports, per group, the requested kW, the applied kW and the clipped kW (requested minus
applied). `info["plant_clipped_notes"]` counts plant notes that mention clipping. Random episodes
(`tests/rl/test_safety.py`) keep it at zero: the projection leaves the plant nothing to clip.

## Reward

Reward = -(sum of cost terms), in INR-equivalent units; `reward_scale` multiplies it (default 1). Weights are
read from `config/assumptions.yaml`, never re-tuned for RL, and the reward weights and ageing cost are never
randomised.

| Term (`info["reward_terms"]`) | Cost per step | MILP counterpart (`dispatch.weights.*`) |
|---|---|---|
| `energy_inr` | `energy x h x (EV tariff x EV kW + grid ToD price x other import)` | `energy` |
| `discomfort_inr` | `discomfort x h x curtailed kW` (opt-in circuits) | `discomfort` |
| `fairness_inr` | `fairness x max(7-day burden - tier median, 0) x step minutes`, per circuit curtailed | `fairness` |
| `ageing_inr` | economic ageing at the realised kVA and actual ambient (`dispatch.ageing`) | economic ageing mode |
| `degradation_inr` | `degradation x h x (charge + discharge kW)` | `degradation` |
| `unserved_essential_inr` | `unmet_essential x h x critical-bus demand not served` (outage) | `unmet_essential` |
| `ev_shortfall_inr` | `unmet x energy still needed` at a controllable session's departure | `unmet` (EV kWh) |
| `pump_shortfall_inr` | `unmet x missing run-minutes x rated kW / 60`, once when the daily pump window closes | `unmet` (pump kWh) |
| `thermal_slack_inr` | `slack x max(realised kVA - headroom now, 0)` | `slack` |
| `thermal_limit_excess_inr` | `slack x degC above the normal hot-spot and top-oil limits` | none (hard limit in the MILP) |

Notes:

- Voltage slack is not in v1. The runner logs the LV feeder proxy (`v_proxy_max_pu`, `v_proxy_min_pu`), but the
  reward does not price it yet; the term is added once the network constraints are part of the reward (#48).
- The ageing mode must be `economic` (the default). The hinge mode needs the dispatcher's planning headroom and
  is refused.
- The fairness term uses the MILP's rolling seven-day burden (`BurdenTracker`) and tier median, before the step's
  own curtailment is added.
- Under no control the smoke day costs about 16.5k INR, almost all energy. The EV-shortfall term is zero there,
  because the BAU sessions meet their need.

## Adapters

- **Registry controllers in the environment**: `RegistryPolicy(name, params).act(env)` builds the registry
  controller on the environment's plant and returns its plan (with the injected-timeout fallback and the runner's
  events). Pass it to `env.step_plan(plan)`. `rollout_plans(env, policy)` runs an episode. A forced forecaster
  (`oracle`) must match the scenario's forecaster.
- **Policies in the runner**: `PolicyController(predict, cfg=..., plant=..., ...)` is a runner `Controller`. Its
  `predict` takes the observation vector and returns the action (a tuple's first element is used). Use
  `ScenarioRun(spec, controller_builder=lambda **kw: PolicyController(predict, **kw))`. `sb3_predict(model)` wraps a
  stable-baselines3 model. The headline grid can then run a trained policy next to the MILP on the same plant, once
  the policy is registered (not done yet).
- **Vector policies in the environment**: `rollout_vectors(env, predict)` uses `env.step`, the same projection.
  A test checks that this and the runner adapter give the same timeseries for the same policy.

## Evaluation

`env.run_result()` returns the run as a `RunResult`. `dtg.experiments.metrics.compute(result)` gives every metric
in the registry, from the same code as the headline tables. Use the same scenarios, seeds and metric keys as the
headline grid. A learned policy is not a headline result until its runs are in `results/`.

## Tests

`make test` (fast): spaces and bounds, determinism with a seed, a random one-day episode, no-control replay equal
to `run_scenario` for smoke and a three-day scenario (key columns exact, and every column except `headroom_kva`),
reward terms non-negative and the sum, weights from the register, domain-randomisation draws within range and
reproducible, projection never targets protected loads (checked against the full register), out-of-range and NaN
actions clipped, outage voids physical actions, curtailment and run-hour limits held over a day, pumps only inside
their window, battery SoC and power limits, adapter equivalence. Slow (`make test-all`): the Gymnasium
`check_env` and the dt_guardian regression (about 30 s).

## Training plan (not run)

Training runs on Kaggle or Colab, not on the laptop. Nothing here is run yet.

1. Environment: `pip install "dtg[rl]"` (pins `gymnasium==1.4.0`) plus the chosen RL library, pinned at training
   time. Stable-baselines3 is not a dependency of this repository.
2. Vectorise with 4 workers (one per Kaggle vCPU): one scenario per worker, `domain_randomisation=True`, a
   distinct seed per worker. Use `VecNormalize` (or a fixed `reward_scale`) because the cost terms span several
   orders of magnitude (energy about 10^4 INR per day; unmet energy 10^5 per kWh).
3. Training scenarios: the three design-hot days and the heatwave runs, with randomised domain. Held out: seeds
   and scenarios never used in training (e.g. `forecast_miss_4C`, `comms_failure`, the busbar outage cases).
4. Evaluation: `metrics.compute` on held-out episodes, against `no_control`, `fixed_threshold`, `battery_only`
   and `dt_guardian` on the same seeds. Report the deltas with the metric definitions in `docs/metrics.md`.
5. Log each run; jobs notify on completion, no status polling.
6. Save the trained policy as an artifact with its config hash, observation names and `horizon_obs_steps`.
   `PolicyController` needs the same `horizon_obs_steps` at load time.

## Known gaps

- Default domain randomisation uses `loads.mc_load_multiplier`, preserving the calibrated household
  scale. Pump daily run-hours are capped at the shortest BAU window (4 h); larger draws cannot construct
  a scenario. The remaining listed ranges describe a synthetic training domain, not an observed population.

- Vector-policy `step(action)` refuses scenarios with a configured heat alert before applying any action;
  `PolicyController.plan` also refuses a heat-alert horizon before evaluating the policy.
  The vector observation/projection does not implement vulnerable-cooling protection, the alert headroom
  margin or raised reserve. Use the registry-controller `step_plan` path for those scenarios; no heat-aware
  RL comparison is supported yet.
- Energy accounting uses the logged DT import net of PV and the same EV/grid tariff split as
  `metrics.grid`, including its zero floor on residual grid import. Essential unserved energy uses the
  separate `unmet_essential` dominance weight; EV shortfall still uses `unmet`.

- Voltage is logged as a proxy but not priced in the reward (see the reward notes).
- One fraction per device group: no per-session EV control, no per-circuit AC control.
- Forecast-based observations use the scenario's forecaster; a quantile-GBM run is possible but untested here.
- Rewards are not normalised. Tuning the scale is the trainer's job; the weights are not.
- The random-policy and equivalence tests cover the reference neighbourhood only. DT-LIGHT is not tested.

## Provenance

See `docs/PROVENANCE.md` (AI-assisted content rows for this change, and the `gymnasium` library row).
