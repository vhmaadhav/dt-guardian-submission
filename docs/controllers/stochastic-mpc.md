# Scenario-based stochastic MPC (`stochastic_mpc`, #120)

Competitor controller in the headline grid. It is a scenario-based two-stage MILP built on DT Guardian's
plant, thermal model, objective weights, planning cache and fail-safe chain (`src/dtg/dispatch/stochastic.py`).
`DTGuardian` itself is unchanged (`src/dtg/dispatch/optimizer.py` has no diff in the #120 commit).

All loads and forecast errors are SYNTHETIC. Nothing here is a field result.

## Formulation

Let the uncaptured net demand at step `k` be `D(k)` (kVA, forecast). DT Guardian plans on one quantile,
`D_q(k)` at `dispatch.use_quantile` (P90 by default). `stochastic_mpc` replaces it by `S` scenario trajectories
`D_s(k)`, `s = 1..S`, and minimises the expected cost

    min  (1/S) * sum_s  J_s(x_s)        subject to   x_s in X_s  for every scenario s

where `J_s` is DT Guardian's objective evaluated on scenario `s` (same terms and weights: energy at ToD price,
comfort/discomfort on opt-in circuits, the fairness burden, economic or hinge ageing, the thermal, reverse-flow
and voltage slacks, the two-tier unmet-energy terms, and battery degradation). `X_s` is DT Guardian's constraint
set for scenario `s`: the thermal envelope on the scenario's net kVA, reverse flow, per-feeder voltage proxy,
SoC and reserve, curtailment limits and requirement deficits.

**Non-anticipativity (decision structure):**

| Steps | Decisions | Copies |
|---|---|---|
| `k < replan_every_steps` (first stage, here-and-now) | AC flags, pump flags, EV power, battery charge/discharge/direction | one, shared by all scenarios |
| `replan_every_steps <= k < recourse_steps` (recourse) | same | one per scenario |
| `k >= recourse_steps` (open-loop tail) | same | one, shared by all scenarios |

Slacks, deficits, the SoC chain and the critical-load shortfall are per scenario, because they are outcomes.
Every constraint is written for every scenario over all 96 steps. A decision that is shared is therefore
still checked against each scenario's envelope. Tests assert the copy structure
(`tests/dispatch/test_stochastic.py::test_non_anticipativity_first_stage_and_tail_are_shared`).

## Choices

* **Scenario generation (comonotone).** One uniform level `u_s` per scenario is mapped through every step's
  quantile function. A scenario is therefore a whole-horizon high or low draw. The levels are stratified: the
  unit interval is cut into `S` equal strata and one uniform is drawn per stratum, then permuted (a seeded Latin
  hypercube). The RNG is seeded with `dispatch.solver_seed` and the planning epoch, so the same seed and the
  same plan time give the same scenarios and the same plan.
* **Quantile function.** Only the P10, P50 and P90 levels exist in the forecast (`QuantileForecast`). Between
  them the function is piecewise linear. Beyond P10 and P90 it extends linearly with the adjacent segment slope
  and is clipped at zero kVA. At a forecast knot it returns that quantile exactly.
* **Ambient.** The ambient forecast is deterministic (one trajectory). Only the load is scenario-dependent.
* **BESS reserve.** The SoC reserve target is computed from the forecast as in DT Guardian, not per scenario.
* **Expected cost.** Equal scenario weights `1/S`. The expected-cost objective is the scenario average, not a
  risk measure. No chance constraint is included (the issue's chance-constrained variant is not built).
* **Verification.** `DTGuardian.plan` verifies the planned profile with the thermal model and tightens the cap
  if it fails. For `stochastic_mpc` the verified profile is the elementwise maximum of the scenario profiles.
  The thermal response is monotone in loading, so this envelope is conservative for every scenario.
* **Actions.** The first stage is identical across scenarios. Recourse actions for later steps are read from the
  median scenario (the one with level closest to P50). Those later actions only feed the planning cache.
* **Size control.** `dispatch.stochastic.scenarios` (S, default 10) and
  `dispatch.stochastic.recourse_steps` (default 24, i.e. 6 h) are config leaves (`config/assumptions.yaml`).
  The shared tail is the compute budget that keeps the MILP tractable. Shared-only constraints are added once.
* **Fail-safe.** Solver failure raises `TimeoutError` and reaches the same fallback as DT Guardian
  (`dtg.dispatch.failsafe`: greedy, then hold-last), with the `OPTIMISER_FALLBACK` escalation.

## Equivalence and tests

* **S=1 at P50 equals DT Guardian at P50.** With `scenarios=1, scenario_levels="median"` and
  `use_quantile=0.5`, `stochastic_mpc` builds the same MILP as `DTGuardian(use_quantile=0.5)`. On the crafted
  world the planned profile and every action agree exactly (difference 0.0 kVA and 0.0 kW, below the 1e-6
  tolerance the test asserts). The tolerance is the solver tolerance (single thread, fixed seed).
* **Determinism.** Two identical calls give identical plans, objective and scenario levels.
* **Non-anticipativity.** Structure test on the built model, as above.
* **Fallback.** A forced solver failure returns a fallback plan with `OPTIMISER_FALLBACK`.

Run: `make test` (7 new tests in `tests/dispatch/test_stochastic.py`; full fast suite 499 passed).

## Plan time (local, laptop)

Measured with the closed-loop runner on the `hot_evening` scenario, `S=10`, default `recourse_steps=24`.
The run used the full scenario (3 days, 288 plans), not a one-day trim: `scenario_spec(..., fast=True)` only trims
the battery scenarios. Every plan solved to optimality, none hit the 5 s HiGHS time limit.

| Metric | Value |
|---|---|
| Median plan time | 2.05 s |
| p95 plan time | 2.31 s |
| Max plan time | 3.21 s |
| Total wall clock (288 plans) | 600 s |
| Model size, S=10 (crafted world, 96 steps) | 9,659 variables, 881 integer, 14,184 constraints |

At `S=10` a plan takes about 2 s, which is inside the 5 s solver limit but much slower than DT Guardian's
plan. This is a local timing on one machine and was run once. The full grid timing belongs on Kaggle.

## Honest limits

* Comonotone scenarios correlate the whole horizon. They cannot represent a timing error (a late ramp with the
  right magnitude) or a short spike, so the scenario spread is a level spread, not a shape spread.
* The tail beyond `recourse_steps` is non-adaptive by construction. It is conservative and limits the value of
  the stochastic model to the first 6 h.
* Scenarios are drawn from a forecaster that has only three quantile levels. The tails are linear extensions,
  not fitted tail distributions.
* `S` is small (10 by default). The expected cost is a sample estimate; no convergence study has been run.
* The objective is expected cost, not a risk measure, and there is no chance constraint.
* Plan time is ~2 s per plan on the laptop, so a full headline grid costs far more than DT Guardian's. Results
  must come from a Kaggle run, not from this document.
* The thermal verification uses the envelope profile, which is conservative but not tight.

## Kaggle run (prepared, not launched)

The full headline grid now includes
`stochastic_mpc` as a new row in every scenario.


The committed `results/headline*.csv` are not regenerated here. They are stale for the new row. The regeneration
belongs to the Kaggle job.
