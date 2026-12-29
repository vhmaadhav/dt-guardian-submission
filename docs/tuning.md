# Equal-budget tuning of every controller (#121)

**Purpose.** Judges must not be able to say a baseline was left weak. Every controller gets the same search
budget, the same seed and the same training cells, and is then evaluated on the headline grid with its tuned
parameters. The default headline tables are unchanged; the tuned tables are a separate output.

**SYNTHETIC loads and forecast errors.** Every result is a simulation result, not a field measurement.

Code: `config/tuning_spaces.yaml` (the declared spaces), `src/dtg/experiments/tuning.py` (the harness),
`scripts/tune_controllers.py` (CLI), `tests/experiments/test_tuning.py`. Headline bridge:
`python -m dtg.experiments.headline --params tuned`.

## Protocol

1. **Budget.** `budget.trials = 40` counted trials per controller. The same number for every controller, enforced
   by construction (`trial_plan`, tested). The default parameters are also run once as a reference on the train
   cells. That reference is reported and is **not** counted in the budget.
2. **Design.** One Latin hypercube of 40 points, drawn with numpy from seed `20261207` (no new dependency: no
   Optuna, no Sobol). Each controller maps the same unit-cube row into its own space, so every controller sees the
   same sampling pattern. Controllers with fewer parameters use a prefix of the row.
3. **Objective.** For each trial, run every train cell and sum the metrics over the cells, then compare trials
   lexicographically (lower is better):
   1. `essential_eens_kwh` (the headline primary: energy not supplied on the critical bus),
   2. `loss_of_life_h` (transformer ageing, maximum over the run),
   3. `curtailed_kwh` (opt-in comfort energy curtailed),
   4. `tod_energy_cost_inr` (ToD energy cost).

   A non-finite value scores +inf. A tie on all four keys goes to the lower trial index.
4. **Selection.** The best counted trial per controller is written to `results/tuning/<controller>.json`. Nothing
   else is selected on. The best trial is never re-selected on evaluation data.
5. **Evaluation.** `headline --params tuned` runs the best parameters on the headline grid (unchanged scenarios,
   unchanged seeds) and writes `results/tuned/`. The manifest records `params_mode: tuned`, the space-file hash, the
   budget, the train days and the parameters used.

## Tunable parameters (the parameters that exist; no invented knobs)

| Controller | Parameter | Target | Bounds (low to high) | Default | Where the bounds come from |
|---|---|---|---|---|---|
| `fixed_threshold` | `limit_pu` | config `baselines.fixed_threshold.limit_pu` | 0.8 to 1.2 | 1.0 | design choice (tuning bounds) |
| `tariff_dr` | `pump_window` | config `baselines.tariff_dr.pump_window` | choice: 05:00-10:00, 10:00-16:00, 06:00-12:00 | 05:00-10:00 | within the physical 05:00-22:00 pump window, long enough to deliver its daily run-hours |
| `battery_only` | `peak_pu` | config `baselines.battery_only.peak_pu` | 0.9 to 1.1 | 1.0 | design choice |
| `battery_only` | `recharge_below_pu` | config `baselines.battery_only.recharge_below_pu` | 0.5 to 0.8 | 0.8 | design choice; upper bound keeps it below `peak_pu` |
| `battery_only` | `reserve_soc` | config `baselines.battery_only.reserve_soc` | 0.2 to 0.8 | 0.5 | design choice |
| `dt_guardian` | `use_quantile` | constructor option | 0.5 to 0.9 | 0.9 | inside the modelled P10/P50/P90 band; 0.5 is the `dtg_no_uncertainty` ablation |
| `dt_guardian` | `fairness_weight` | constructor option | 0.0 to 0.1 | 0.02 | design choice; 0 is the `dtg_no_fairness` ablation |
| `dt_guardian` | `reserve_base` | config `dispatch.reserve_base` | 0.1 to 0.5 | 0.25 | register range |
| `dt_guardian` | `reserve_risk_gain` | config `dispatch.reserve_risk_gain` | 0.25 to 0.75 | 0.5 | register range |
| `dt_guardian` | `reserve_width_gain` | config `dispatch.reserve_width_gain` | 0.1 to 0.3 | 0.2 | register range |
| `dt_guardian` | `discomfort` | config `dispatch.weights.discomfort` | 10 to 20 | 20 | register range (UPERC SoP) |

The tests check that every config target exists and that every default equals the value the controller runs with
today, so the reference evaluation is the real default.

Planning levels between forecast knots use linear interpolation through `QuantileForecast.at` in both the
runner's headroom calculation and the optimiser. They are planning approximations, not separately learned or
calibrated quantiles. The search ceiling is P90: P95 is not supplied by this model. This fixes the earlier
continuous search's missing-key failures; the changed space hash invalidates tuned files from the old bounds.

Pump-window choices are also checked against the physical service window and daily run-hours. The old
00:00–05:00 candidate could operate pumps outside their allowed hours. It is removed, and the tariff baseline
now independently enforces each pump's physical window even if given an invalid custom tariff window.

**Not tuned, on purpose:** `dispatch.ageing.mode` (a mode switch), `dispatch.headroom_hold_steps` and
`dispatch.replan_every_steps` (discretisation), the value-of-lost-load and dominance weights
(`dispatch.weights.unmet`, `unmet_essential`, `slack`, `voltage_slack`, which define the objective's ordering),
battery hardware, and the event and forecast generators.

**Shared parameters.** `oracle`, `dtg_no_uncertainty` and `dtg_no_fairness` take the tuned `dt_guardian`
parameters. Their registry-forced options still win (`use_quantile` 0.5, `fairness_weight` 0), so each ablation
row measures one knob off the tuned controller, not off the default.

## Train and evaluation days

**Train days: 2025-06-12 and 2025-06-13** (real Open-Meteo weather, daily maxima 42.6 and 42.4 °C). Each trial runs
on 3 templates x 2 days = **6 train cells**: `hot_evening` (no battery), `outage_2h` (100 kWh critical-bus battery,
2 h daily outage) and `outage_6h_30kwh_busbar` (30 kWh LV-busbar battery, 6 h outage). Each cell is one day, with the
template's own events and seed. The **forecaster family is the headline cell's** (see the forecasting caveat): DT Guardian
and any DT-family controller use `forecasting.headline_forecaster` (default `quantile_gbm`, or `--forecaster`),
and the baselines keep the template's persistence. `headline_forecaster_for` in `headline.py` is the single source
for both the trials and the headline cells, and the tuning JSON and manifest record the forecaster and protected fitting cutoff that were used.

**Evaluation windows (never used for selection).** Derived by the tests from the scenario files' own day picks,
including the seeded design-hot draw, not hard-coded:

| Scenario(s) on the headline grid | Days |
|---|---|
| `hot_evening`, `forecast_miss_4C`, `legacy_dt`, `overloaded_1p5`, `outage_2h`, `outage_2h_busbar`, `hot_evening_bess_busbar`, `outage_6h_30kwh_busbar` | 2024-05-29 to 2024-05-31 (hottest 3 consecutive days) |
| `heatwave_2024` | 2024-06-07 to 2024-06-19 (longest run at or above 42 °C, 13 days) |
| `outage_4h` (design-hot draw, seed 20261207) | 2024-06-12, 2025-05-15, 2025-06-10 |
| FAST grid (`RESULTS_FAST=1`), one-day trims | 2024-05-31 (hottest single day), smoke 2025-05-15 (synthetic) |

Union: 18 distinct evaluation days. **Buffer.** No train day may be an evaluation day or within 1 day of one. The
nearest evaluation day to a train day is 2025-06-10, two days before 2025-06-12. The test
`test_train_and_evaluation_days_are_disjoint` recomputes this set and fails on any overlap. The search also refuses
to start if the check fails.

Only a 2025 train window is used. The headline evaluation is almost entirely in 2024, so tuning and evaluation also
differ in calendar year.

## Budget and runtime

- Per controller: 40 counted trials + 1 reference (uncounted), each on 6 train cells = 246 simulated cell-runs per
  controller. Four controllers = 984 cell-runs.
- `dt_guardian` dominates: about 125 s per simulated day on the committed grid (`results/manifest.json`, Kaggle R16),
  measured with the persistence forecaster. Its 41 evaluations x 6 cells are about 30,750 cell-seconds. The three
  rule-based baselines take about 6 to 8 s per cell.
- **Runtime with `quantile_gbm` is not measured.** Each DT-family trial now builds a quantile-GBM forecaster per
  cell (`fitted_before`: synthetic history before the day, a LightGBM fit of the quantile models, then the rolling CQR
  calibration), and it predicts at every replan. The fixed fit cost per cell and the prediction cost per replan are
  both unmeasured, so no factor can be given from the code alone. Treat the earlier estimate as a lower bound for the DT
  rows. Before the Kaggle launch, time one DT trial cell on Kaggle CPU and multiply by 41 x 6 for `dt_guardian`
  (the ablations are not tuned separately, so they add nothing here).
- The earlier estimate of **about 2.5 h wall on Kaggle (4 vCPU)**, range 1.5 to 3.5 h, applied to persistence trials
  only. The kernel limit is 6 h (21,600 s).

## Commands

Local smoke (2 trials x 1 controller x 1 train cell, scratch output only; laptop rule: no heavy local compute, so
this is run only when the CPU is cool):

```bash
.venv/bin/python scripts/tune_controllers.py --controllers fixed_threshold --trials 2 \
  --cells hot_evening@2025-06-12 --workers 2 --out <scratch>/tune_smoke
```

Full run on Kaggle (prepared, **not launched**). The job scripts are not part of this submission.

## Honest caveats

1. **The primary metric is informative on one template only.** `hot_evening` disables outages, and the 100 kWh
   critical-bus `outage_2h` template gave essential EENS of zero for every trial in the local smoke (the battery covers
   a 2 h outage). Essential EENS can therefore separate trials mainly through `outage_6h_30kwh_busbar` on two days.
   Most of the ranking will come from the tie-breaks (loss of life, curtailment, cost). The tuned values are less
   informed about reliability than the objective's first key suggests.
2. **Two train days is a thin sample.** The tuned values are tuned to June 2025 weather. Overfitting to those two days
   is possible. The 2024 evaluation windows are the only out-of-sample check, and they are also out-of-year.
3. **40 Latin-hypercube points in up to 6 dimensions is sparse.** The result is the best of 40 draws, not an optimum.
   A tuned value may be worse than the default on evaluation even when it beats the default on train. The JSON
   records `best_beats_default` on train only, and the reference default is kept in every file.
4. **Bounds are design choices, except where the register gives a range.** A tuned value at a bound means the bound
   is binding; check the JSON before reading a result as an optimum.
5. **Ablations inherit the tuned controller.** `dtg_no_uncertainty` and `dtg_no_fairness` are measured against the
   tuned DT Guardian, not the default. Compare them with `dt_guardian` in the same `--params tuned` run.
6. **Forecasting.** The DT-family trials use the headline forecaster (`quantile_gbm` by default), so the tuned DT
   parameters are chosen under the same forecaster they are evaluated with. Baselines use persistence in both. This
   needs two checks before a result is read:
   - GBM tuning fits/calibrates only before an exclusive cutoff derived from the earliest protected headline/FAST
     evaluation day minus the existing day buffer. The cutoff is recorded as `forecast_fit_before` in each trial
     spec, controller JSON and manifest, with `tuning_protocol: holdout-cutoff-v1`; old unguarded files are refused.
     Protected rows are excluded from fitting/calibration feature history too. Ordinary headline fitting remains
     origin-based and unchanged. This removes the previous indirect evaluation-label leakage during selection.
     The 2025 selection windows still come after much of the 2024 evaluation calendar: describe this as retrospective,
     out-of-year simulation, not prospective temporal validation. No training dates, budget, seed or defaults changed.
   - `--params tuned` refuses tuned files searched under a different headline forecaster (`load_tuned`). Rerun the
     tuning with the same `--forecaster` as the evaluation, or evaluate with the default.
7. **Synthetic inputs.** The loads, outages and EV sessions are synthetic and calibrated to the design-hot peak.
   Tuned values reflect the simulator, not a deployed DT.
8. **Interpretation.** A tuned baseline that is still weaker than DT Guardian is evidence about these
   baselines under this objective only. It is not a claim that no better baseline exists.
