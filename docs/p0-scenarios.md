# P0 scenarios: heatwave onset lag (E4) and repeated curtailment vs a rotation roster (E7)

Source of the experiment design: `docs/research/evidence-2026-10-22-weaknesses.md` (now integrated). W2 (forecasting adds nothing) gives E4; W4 (fairness shows no visible benefit) gives E7.
Everything here is synthetic simulation on real weather. No field data, no measured Indian DT outcomes.

## Weather and dates (from data, not typed in)

- Source: `data/weather/lucknow_summer.csv`, hourly Open-Meteo archive (ERA5 reanalysis, not station data),
  committed by `scripts/fetch_weather.py`. Reanalysis is spatially smoothed, so maxima may understate station peaks.
- Onset rule: the longest run of consecutive days with daily maximum at or above `weather.heatwave_tmax_c`
  (42 °C, existing config). In 2024 the longest such run is **7 to 19 June 2024 (13 days)**, the same run that
  `heatwave_2024` is used. Onset = **7 June 2024**. Test: `tests/simulator/test_p0_scenarios.py`.
- E4 window: 7–9 June 2024 (three days). E7 block: 7–11 June 2024 (five days, same run).
- Daily maxima (°C, ERA5 Lucknow): 7 June 42.6, 8 June 42.6, 9 June 43.4, 10 June 43.9, 11 June 44.6.

## E4: heatwave onset lag and the forecast-value gap

IMD declares a heat wave on the **second day** of the criteria at 2 or more stations in a sub-division for two
consecutive days (IMD FAQ "What is heat wave?", https://mausam.imd.gov.in/pdfs/heatcolduser/Definition.pdf,
opened 2026-10-22, evidence F2.3). The config leaf `forecasting.heatwave_declaration_lag_days` = 1 (tier A) records
this rule. The lag is applied to the heat-alert input: the alert covers onset day 2 onward. Heat-alert mode
semantics are unchanged (`docs/heat-resilience.md`): the alert lowers the thermal headroom to 0.9 and raises the
critical-bus reserve by 0.15 SoC on alert steps; the forecaster itself is not changed by the lag.

| Scenario | Forecaster | Alert days | Purpose |
|---|---|---|---|
| `heatwave_onset_lag_2024` | persistence | 8, 9 June (day 2 onward) | the lagged declaration (main E4 case) |
| `heatwave_onset_nolag_2024` | persistence | 7, 8, 9 June (day 1 onward) | counterfactual: the cost of late declaration is lag minus no-lag |
| `heatwave_onset_lag_2024_gbm` | quantile_gbm (production: quantile-GBM, conformal intervals, trained only on history before 7 June 2024) | as lag | forecast-value variant |
| `heatwave_onset_lag_2024_oracle` | oracle (perfect foresight) | as lag | forecast-value upper bound |

Forecast-value gap, to be computed from the grid: gap share = (essential/peak/ageing of `no_control` minus that of
the forecaster) / (same for `no_control` minus `oracle`). The VSS caveat applies (Escudero et al. 2007, DOI
10.1007/S11750-007-0005-4): the oracle gap depends on the problem structure and is not a general measure of forecast value.
Use `--forecaster scenario` in the P0 command below to preserve the E4 forecast-value variants. Without that flag, the integration default selects production GBM for the DT-family rows. The registry `oracle` entry always forces oracle; rotation keeps each scenario forecaster like the other baselines.

Level `orange` is a scenario label; the controller reads only the alert days, so the level does not change dispatch.
The alert is a manual scenario input, not an archived IMD bulletin. The IMD criteria were not checked against
station data for these days.

## E7: repeated curtailment and a rotation roster

`repeated_curtail_5d` uses the household scale of `overloaded_1p5` (0.9368, calibrated on design-hot days) on the
five-day block, with no battery, so opt-in AC is the flexibility. The scale is not recalibrated for this block; the realised
peak and curtailment are reported as they come out.

`rotation` (`src/dtg/dispatch/baselines.py`, class `Rotation`) is the "how utilities do it today" comparator:
- Roster: opt-in AC circuits, sorted by id, split round-robin into `baselines.rotation.groups` = 4 fixed groups
  (empty groups dropped). The roster is fixed, so an offline circuit keeps its place.
- Trigger: measured DT kVA above `baselines.rotation.limit_pu` = 1.0 pu (same as `fixed_threshold`). Only AC is shed;
  EVs and pumps run BAU.
- Turn: the active group is shed each step. A group is shed for at most `events.roster_max_stretch_h` = 2 h in a
  stretch (DERC 2016 Schedule-I item (ix)). When the active group cannot be shed (per-circuit plant limits), the turn passes.
- Plant limits still apply: 30 min continuous and 90 min per day per circuit (`curtailment_limits`, tier none). These are
  stricter than the DERC stretch, so **the per-circuit 30-min limit binds first** and the 2 h stretch is a backstop. The
  tests check both: `tests/dispatch/test_rotation.py`.
- Rotation uses no burden, forecast or thermal headroom.

Fairness metrics (`src/dtg/experiments/metrics.py`, `dispatch/fairness.py`):
- `fairness_jain_index`: Jain over per-circuit curtailed minutes of all opt-in circuits (1 = equal, 1/n = one circuit).
- `fairness_gini_index`: Gini over the same vector (normalisation as in `dispatch/fairness.py`; see F4.2 of the evidence doc).
- `fairness_worst_served_min`: most curtailed minutes on any one circuit (worst-circuit curtailed hours = value / 60).
- `curtailed_kwh`: total curtailed energy (cost side of the fairness term).

The integrated metrics use `dispatch.fairness_min_curtailment_kwh` (currently 5 kWh): below that total opt-in curtailment, fairness values are NaN and `fairness_reason` explains why. Report curtailed kWh and the reason alongside every fairness value; do not interpret tiny or zero curtailment as equity evidence.

Expected direction (hypotheses from the evidence doc, not results): DT Guardian with fairness reaches the rotation's equity
at lower curtailment cost or better thermal outcome, and `dtg_no_fairness` has worse equity. The smoke below cannot test
either claim: it covers one day.

## Grid and Kaggle

- `scenarios/README.md` lists the five new scenarios. The default headline grid (`HEADLINE_SCENARIOS`, `CONTROLLERS`,
  results-v2) is unchanged.
- The P0 grid is behind `RESULTS_P0=1` (full grid only; writes `results/p0/` or `--out`): the ten headline
  scenarios plus the five P0 scenarios, and `rotation` added to every scenario. Fresh P0 manifests carry `results_version: results-v2-p0` (or `results-v2-tuned-p0` with `--params tuned`), distinct from the default release; shard merging preserves that label. The MC protocol remains separate.
- Kaggle (prepared, not run). Heavy compute is intended for Kaggle; the job scripts are not part of this submission.

  The full run is 15 scenarios × 10 controllers = 150 cells (including integrated `stochastic_mpc`). The P0 windows are 3 and 5 days long.
  Expected size is in the ballpark of the results-v1 cost (about 72 s per cell). Check the manifest after the run.

## Smoke results

pending — Kaggle (command below). No local smoke was run on this laptop (CPU overheating); the P0 smoke and grid runs happen on Kaggle.

## Limits

- The lag acts on the alert input only. The forecaster does not see the heat before day 2; a forecaster that sees the
  temperature earlier would need its own lag (not built here).
- The E4 window is three days and E7 is five, both from one heatwave (2024). One year and one station-scale reanalysis.
- The overload scale is calibrated on design-hot days, not this block (see above).
- Synthetic loads and households. Outages in E4 are seeded synthetic draws from the ESMI fit.
