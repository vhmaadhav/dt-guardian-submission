# EV2Gym benchmark adapter (#116, part of #113)

**Status: adapter, tests and runner are on `feat/ev2gym` (PR #150). The full comparison has not been run.**
Locally, a 6 h smoke was run for each controller (section 6), with the repeat runs disclosed there. Heavy runs go to Kaggle (section 7).

## 1. What this is

EV2Gym (arXiv:2404.01849) is a V2G smart-charging simulator for EV charging stations behind a power
transformer. It ships heuristics and MPC baselines, and it publishes results for them. This adapter lets
DT Guardian's rolling-horizon MILP act as an EV2Gym charging policy. It then compares that policy with
EV2Gym's own non-Gurobi heuristics and with a clairvoyant reference, on EV2Gym's own statistics, using the
same seeds and scenario configs.

What it can show: how a transformer-limit-aware EV dispatcher behaves against EV2Gym's heuristics on
EV2Gym's physics, measured in EV2Gym's units.

What it cannot show: anything about Indian distribution transformers (section 5).

## 2. How the state maps to DT Guardian's dispatch

| EV2Gym state (per step `t`) | Adapter input | Notes |
|---|---|---|
| `cs.max_charge_current`, `voltage`, `phases` | charger kW `P_ch,max = I·V·√ph / 1000` | same as `EV.step` |
| `ev.max_ac_charge_power`, `max_discharge_power` | EV kW caps, `min(EV, charger)` | |
| `ev.current_capacity`, `desired_capacity`, `battery_capacity`, `min_battery_capacity` | SoC state and departure target | shortfall priced as unmet energy |
| `ev.charge_efficiency`, `discharge_efficiency` | `η_c`, `η_d` | dict form (current-dependent): the **maximum** is used, which is optimistic at low current (section 5) |
| `ev.transition_soc` | linear bound on charge rate above transition SoC | CC-CV approximation |
| `ev.time_of_departure` | horizon length per EV | EV present through its departure step |
| `env.charge_prices`, `discharge_prices` | per-step objective terms | EV2Gym convention: charge price negative |
| `tr.get_power_limits(t, H)` | transformer kW limit, demand-response aware | DR shown `notification_of_event_minutes` ahead |
| `tr.inflexible_load[t]`, `solar_power[t]` | metered base load and PV at step `t` | |
| `tr.inflexible_load_forecast`, `pv_generation_forecast` | base load and PV for `t+1 … t+H-1` | EV2Gym's own forecasts |

**Rolling MILP (`dt_guardian_milp`).** Solves over the next `min(96, remaining)` steps (24 h at 15 min, DT
Guardian's dispatch horizon) with PuLP 4.1.0 and HiGHS 1.15.1 (`solver_seed` 20261207, as in
`config/assumptions.yaml`). It sees only EVs connected now, and it returns the first-step charger action
`a = P_ch / P_ch,max` in `[-1, 1]`. It re-solves at every step. Idle ports get 0. If a solve fails, it falls
back to full-rate charging for short EVs and counts the fallback. The shortfall term for EVs that stay
beyond the horizon uses full-power charging for the steps that remain **inside the episode** only (fixed in
this pass, section 5).

**Clairvoyant reference (`offline_optimal_highs`).** Same objective and penalties. At every step it
re-solves over the remaining episode from the **realised** state, with perfect foresight of every future
arrival and departure in `env.EVs_profiles`, the true loads and PV, the true demand-response schedule and
prices. It applies the first step, then re-solves at the next step. Earlier it solved once at step 0 and
replayed that open-loop plan; that cannot correct EV2Gym's own dynamics, so it was replaced (section 5). It is
a HiGHS stand-in for EV2Gym's Gurobi oracle, not a copy of it.

**Penalties.** Overload 500 EUR/kWh, unmet energy 5 EUR/kWh, price terms from EV2Gym. The ordering (overload >>
unmet >> price) follows DT Guardian's dispatcher (`dispatch.weights.slack` vs `unmet`), at about 100x instead of
about 285x. These are design choices, not calibrated, and not the INR values. The earlier WIP used 1 EUR/kWh
for overload, which let the MILP overload the transformer. Single-seed WIP results under that setting are
superseded and not reported.

**What the policies are not.** The simulator's own dispatcher (`src/dtg/dispatch/optimizer.py`) is coupled to
the Indian feeder, asset and thermal model, so it cannot run on EV2Gym state unchanged. The adapter reproduces
its formulation family (rolling horizon, PuLP/HiGHS, soft transformer slack, unmet-energy penalty, price
terms). It is not a copy of that code.

## 3. Baselines and comparison

Runner: `scripts/bench_ev2gym.py`. For each scenario and seed it runs one full EV2Gym episode per controller
and collects `env.stats`.

| Controller | Source | Status |
|---|---|---|
| `dt_guardian_milp` | `src/dtg/bench/ev2gym_adapter.py` | run |
| `offline_optimal_highs` (clairvoyant reference) | same module | run; compare with care (section 5) |
| `AFAP`, `ALAP` | `ev2gym.baselines.heuristics.ChargeAsFastAsPossible`, `ChargeAsLateAsPossible` | run |
| `AFAP_to_desired`, `ALAP_to_desired` | `ChargeAs…AsPossibleToDesiredCapacity` | run |
| `DoNothing` | `ev2gym.baselines.heuristics.DoNothing` | run (uncontrolled reference) |
| `RR`, `RR_GF` | `ev2gym.baselines.heuristics.RoundRobin`, `RoundRobin_GF` | run only when `power_setpoint_enabled: true`; the shipped scenario sets it false, so recorded as skipped |
| `gurobi_V2GProfitMaxLoadsOracle`, `gurobi_eMPC_V2G_h25` | `ev2gym.baselines.mpc` | **not run (commercial solver)**, recorded as such in the output |

Scenarios (`SCENARIOS` in the runner):

- `table7_workplace_loads`: `V2GProfitPlusLoads.yaml`, 10 chargers, 85 steps. Paper row: Table VII.
- `table6_public_pst`: `PublicPST.yaml`, 20 chargers, 85 steps, V2G off. Paper row: Table VI. Our policies do
  not track setpoints, so this row is a weak comparison.
- `sensitivity_table7_tr30`: Table VII with a 30 kW transformer. Our sensitivity, not a paper scenario.

Seeds: 100 by default, from 0. The summary gives mean, sd and a t-based 95 % interval, with the published mean
beside ours where a paper row exists.

### Metrics

Names follow `ev2gym.utilities.utils.get_statistics`. Paper definitions were not re-read in this pass (section 5).

| Metric | Source | Conversion used |
|---|---|---|
| **Objective (EUR, realised)** | EV2Gym profit − 5 × unmet kWh − 500 × overload kWh | the same penalties the policies optimise; unmet = Σ max(0, desired − energy at end) over every EV spawned |
| Profit (EUR) | `total_profits` | none. Excludes penalties |
| Unmet energy (kWh) | from `env.EVs` | see above |
| User satisfaction ε_usr (%) | `average_user_satisfaction` × 100 | none |
| Energy charged / discharged (kWh) | `total_energy_charged`, `total_energy_discharged` | none |
| Transformer overload | `total_transformer_overload` (sum of kW per step) | kWh = value × timescale / 60. EV2Gym prints this as "kWh"; the sum is kW-steps |
| Battery degradation Q_lost | `battery_degradation` | × 1e3, as in the paper's tables |

Hot-spot temperature and ageing from DT Guardian's thermal model are not EV2Gym outputs. They would be our own
post-hoc metric on the same loading trace, claimable only against our own rerun thermal model.

## 4. Licence and provenance

| Item | Status | Evidence |
|---|---|---|
| EV2Gym code | **MIT**, Copyright (c) 2024 Stavros Orfanoudakis | `LICENSE` in the `ev2gym 2.0.0` wheel (`dist-info/licenses/LICENSE`), read on 2026-10-22 |
| EV2Gym package | PyPI `ev2gym==2.0.0`, uploaded 2025-10-17, the latest release on PyPI | pinned in `pyproject.toml` `[bench]`; no GitHub release used |
| Paper | CC BY 4.0 | arXiv page, per `docs/research/benchmarks.md` |
| Gurobi (`gurobipy`) | Proprietary. It is a **hard dependency in ev2gym's metadata**, though only the MPC baselines use it | `pip show ev2gym`; the pip wheel carries a restricted (size-limited) licence |
| Data shipped in the wheel (`residential_loads.csv`, `pv_netherlands.csv`, Netherlands day-ahead prices, ElaadNL-derived EV statistics, ev_specs) | **Not verified.** Upstream sources include Pecan Street (free tier academic-only, no resale), Renewables.ninja, ENTSO-E, ElaadNL and RVO | `docs/research/benchmarks.md` section 5 |

Consequences. Use EV2Gym's code under MIT with the notice kept. Do not redistribute the shipped data files;
they are installed from PyPI only. Before any public claim, confirm the Pecan Street terms, because they
restrict use to academic and non-commercial purposes. The adapter's tests and runner do not depend on
Gurobi. Gurobi is pulled in only because the package declares it.

Pinning. `pip install -e ".[bench]"` installs `ev2gym==2.0.0` and `setuptools<81` (`ev2gym` imports
`pkg_resources`). The extra's runtime dependencies (`pandapower`, `multicopula`, and others) are unpinned in
`pyproject.toml`. Exact versions come from the Kaggle lock, which the Kaggle push step writes as a
`pip freeze` of the pushing worktree's `.venv`. That covers the extra only when the push runs from a venv
with `[bench]` installed. Local reproduction should use the same freeze.

## 5. Honest limits, and the realised-profit anomaly

### 5.1 The WIP anomaly (oracle realised profit below rolling MILP at 30 kW)

The WIP reported, on the 30 kW sensitivity, a realised profit of −9.13 for the oracle and −8.43 for the
rolling MILP. A perfect-information reference should not realise less on the same objective. Causes checked
in this pass:

1. **Rolling horizon end effect (bug, fixed).** The shortfall term for an EV that stays past the rolling
   horizon used `later_kwh = η·P·dt·(depart_steps − horizon)`. For EVs that stay past the end of the
   episode, that credited charging after the episode ended. In an 85-step episode the horizon is at most 85
   steps, so this hit every EV that departs at or after the last step. The rolling policy then under-charged
   near the end. That raises its realised profit and lowers its satisfaction, which is the direction of the
   WIP anomaly. Reproducible case: `test_horizon_end_does_not_credit_charging_after_the_episode`. An EV
   departing 20 steps after a 6-step episode ends, with 50 kWh desired, received zero action under the old
   formula and the same action as an EV leaving on the last step after the fix.
2. **Open-loop oracle (design bug, fixed).** The oracle planned once at step 0 and replayed the plan. EV2Gym
   zeroes charge commands below minimum current, uses a current-dependent efficiency table, and applies a CC-CV
   taper, so the realised energy differs from the plan and nothing corrects it. The oracle now re-solves at
   every step from the realised state (section 2).
3. **Objective mismatch (legitimate, not a bug).** The optimised objective includes unmet-energy and overload
   penalties. EV2Gym's realised profit includes neither. A policy that serves more EVs (for example one that
   foresees future arrivals) buys energy that realised profit does not reward, so its profit can be lower
   while its objective and satisfaction are higher. For that reason the runner now reports the realised
   **objective** next to profit. Compare controllers on the objective, and report profit and satisfaction too.

**Status.** Causes 1 and 2 are fixed and each has a test or a code change. The model-level check that the
clairvoyant oracle and the rolling MILP reach the same objective when they see identical information is
`test_oracle_objective_matches_rolling_when_information_is_identical` (fast suite). The full-length 30 kW
realised comparison has **not** been re-run: that needs Kaggle. Until the pilot reports, do not cite the
oracle as a bound on realised profit.

### 5.2 Other limits

- **EV2Gym is not an Indian DT.** It has no thermal model, so there is no hot-spot or ageing output. Its data
  is Dutch (prices, PV, EV specs, ElaadNL behaviour) with randomised loads. It has no BESS, no outage model and no
  feeder topology. Results say nothing about Indian tariffs, loads or outages.
- **What transfers.** A transformer kW limit with a 15-min step and a 96-step horizon, under EV arrivals and
  departures. Overload kWh and satisfaction are measured on identical seeds and configs.
- **Efficiency.** Both policies use the maximum of EV2Gym's current-dependent efficiency table (90 % for the
  Tesla 3-phase entry), but at low current the table gives 87 % or less. This overstates the energy planned at
  low rates. Not fixed; it affects both controllers.
- **Minimum charge current.** Commands below EV2Gym's minimum charge current are zeroed by the charger. The rolling
  policy re-solves each step and absorbs this. The clairvoyant oracle also re-solves now, but the model does not
  forbid those small rates.
- **CC-CV taper** is approximated by one linear bound on the charge rate above the transition SoC.
- **Information.** The rolling policy sees only EVs connected now, as EV2Gym's online baselines do. The
  clairvoyant reference sees every future EV, so it is not a realisable benchmark.
- **Published numbers** (Tables VI and VII) were extracted from the arXiv HTML and not re-checked against the PDF or
  the journal version (TITS 2024). The Table VII profit column's sign convention is also unchecked. Re-check
  both before quoting any paper number.
- **Single-seed evidence is not a result.**

## 6. Smoke table (one 6 h episode per controller, local, labelled smoke)

Runner: `scripts/bench_ev2gym.py --smoke`. Scenario `V2GProfitPlusLoads.yaml`, 10 chargers, 24 steps (6 h
simulated), seed 0, DT Guardian commit a0a8229 plus the uncommitted changes of this pass. Not a benchmark: six hours with a few EVs cannot discriminate
between controllers, and there is no paper row. Tctl was checked before every run. Wall time about 17 s for all
seven controllers.

| Controller | Objective € (realised) | Profit € | Unmet kWh | ε_usr % | E_ch kWh | Overload kWh |
|---|---|---|---|---|---|---|
| dt_guardian_milp | −3.99 | −3.14 | 0.17 | 99.70 | 20.01 | 0.00 |
| offline_optimal_highs (clairvoyant) | −3.99 | −3.14 | 0.17 | 99.70 | 20.01 | 0.00 |
| AFAP | −1241.08 | −3.28 | 0.00 | 100.00 | 20.20 | 2.48 |
| ALAP | −40.42 | −1.17 | 7.85 | 86.35 | 12.37 | 0.00 |
| AFAP_to_desired | −1241.08 | −3.28 | 0.00 | 100.00 | 20.20 | 2.48 |
| ALAP_to_desired | −40.42 | −1.17 | 7.85 | 86.35 | 12.37 | 0.00 |
| DoNothing | −101.26 | 0.00 | 20.25 | 64.78 | 0.00 | 0.00 |
| RR, RR_GF | skipped (setpoints off) | | | | | |
| Gurobi MPC (2) | not run (commercial solver) | | | | | |

Reading: on this slice the rolling MILP and the clairvoyant reference tie, and both avoid overload. AFAP
overloads the transformer (2.48 kWh), which the 500 EUR/kWh penalty dominates. Both differ from the paper's
Table VII scale, which is expected for a 6 h slice.

Episode count, disclosed in full. Before the real-simulator tests were marked `slow`, pytest ran them locally
in three invocations, each running three 24-step MILP episodes (nine in total). That broke the
one-episode-per-controller rule. Local totals: the MILP has run **12** six-hour episodes (nine through pytest,
one direct smoke, the runner smoke R36 and its repeat R37), the clairvoyant reference **2**, and each other
controller **2**. R36 and R37 gave identical numbers, which is a determinism check. No further local episodes
will be run. Two earlier attempts were killed before any episode finished, because EV2Gym's loader redraws
arrivals until an EV spawns (see the comment in `tests/bench/test_ev2gym_adapter.py`).

Fast suite: `make test` 500 passed, 44 deselected. The three real-simulator tests and the realised-objective
test are marked `slow` and run on Kaggle `test-all`. They were not run locally.

## 7. Kaggle job (prepared, not launched)

The Kaggle job scripts are not part of this submission.
Outputs must go under `/kaggle/working/out`, because only that directory is fetched.

- **Pilot first:** `python scripts/bench_ev2gym.py --seeds 2 --scenarios table7_workplace_loads --out /kaggle/working/out/pilot`.
  Read `job.log`, time it, and only then launch the full job. The full job is 3 scenarios × 100 seeds × 7
  controllers.
- Runtime: **not measured at full length.** Locally, the 24-step smoke used 0.2 s of solver time for the
  clairvoyant reference. The 85-step oracle re-solves each step over a larger model, so its solver time is
  unknown until the pilot reports. Planning guess: several hours serial on Kaggle's 4 vCPU. Split by scenario if
  the pilot projects more than the Kaggle session limit (check it in the kernel settings).

Output: `summary.md`, `summary.csv`, `runs.csv`, `meta.json` and the generated configs, under `out/ev2gym/`.

## 8. Reproduce locally (small)

```bash
make install                              # core
.venv/bin/pip install -e ".[bench]"       # optional extra, from PyPI
make test                                 # bench model tests; real-simulator tests are slow-marked and skip without the extra
.venv/bin/python scripts/bench_ev2gym.py --smoke   # one 6 h episode per controller: laptop smoke, approve before rerunning
```

## 9. Open items before any claim

1. Full-length realised comparison at 30 kW and 85 steps (Kaggle pilot, then full job).
2. Efficiency model: replace the max-of-table with a current-aware or conservative value.
3. Re-check the EV2Gym paper's metric definitions and Tables VI/VII in the PDF.
4. Confirm the data licences shipped with `ev2gym` (Pecan Street in particular).
5. Run the slow real-simulator tests on Kaggle `test-all`.
