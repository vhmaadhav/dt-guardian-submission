# GEFCom2014 load-track benchmark (#117)

**Status:** full 12-round protocol completed on Kaggle (`c5bde5b`, `dtg-custom-s0of2`, exit 0, 9717.1 s, 2026-12-22). Summary in `docs/validation/gefcom2014-c5bde5b/summary.md`.

## Protocol (pre-registered; read first)

- **Dev rounds: 4, 5, 6** (Jan to Mar 2011). **Test rounds: 7 to 15** (Apr to Dec 2011).
- **Choices are made on the dev rounds only, by rule.** (a) Calibration window from {30, 90, 180, 365} days: lowest
  mean dev pinball wins; a tie keeps 365. (b) Vanilla coding from {categorical, numeric}: the same rule; a tie keeps
  categorical. The rule is in `dtg.bench.gefcom.select_on_dev`, which only reads dev-round rows (unit-tested).
- **Pre-registered row:** the untouched defaults (`CAL_DAYS = 365`, categorical Vanilla) on all 12 rounds. It is
  reported whatever the dev result says.
- **Headline:** mean over the nine test rounds (7 to 15) for each method. **Secondary:** mean over all 12 rounds.
- **Order of operations in `scripts/bench_gefcom.py`:** the dev sweep runs first and `dev_selection.json` is written
  before any 12-round score is computed. Test-round rows are read only for the report.
- **What the numbers below are.** The WIP harness (before this protocol) had already looked at round 4, which is a
  dev round, when it rejected the 30-day window. It also looked at all twelve months when it chose the categorical
  Vanilla coding by closeness to Table 4. So the default Vanilla coding has been chosen on test rounds too. The
  baselines table and the smoke below show rounds that are test rounds, so they are **not** test-clean. Only the
  protocol run, on Kaggle, gives the headline numbers.
- **Status.** The dev sweep (4 windows x 3 dev rounds) and the protocol run need about 50 LightGBM fit sets. They are
  **not run locally** and go to Kaggle. The calibration window is therefore not yet chosen. No test-round result for
  the forecaster exists yet.

## What it measures

- **Task.** Probabilistic hourly load forecasts for one calendar month, made before the month starts. Rolling
  over the twelve months of 2011 (Tasks 4 to 15). Tasks 1 to 3 (Oct to Dec 2010) are released but not scored.
- **Metric.** Pinball loss averaged over the 99 quantiles 0.01 to 0.99 and over the hours of the month. The
  overall score is the mean of the monthly scores (the organisers' convention). We also report **coverage of the
  nominal 80 % interval**: the share of hours inside the 0.10 to 0.90 band.
- **Data.** The GEFCom2014 load track (Hong et al., *International Journal of Forecasting* 32(3), 2016, DOI
  10.1016/j.ijforecast.2016.02.001): hourly load of an anonymous US utility and 25 weather stations.
  **This is not a transformer.** A result here says how well our quantile forecaster does on another load
  series. It says nothing about the thermal twin, the dispatcher or the transformer-level claims.

## Data, source and licence

- Fetch with `python scripts/fetch_gefcom2014.py` (one network call; afterwards the cached archive is used and
  its SHA256 is checked against the pin in the script). Files are unpacked under `data/raw/gefcom2014/`, which
  is gitignored. Unsafe zip member names are refused before anything is written.
- Source, archive SHA256 and the SHA256 of the key files are in the committed record
  `data/gefcom2014_manifest.json`.
- **Licence: not stated.** The package README asks users to cite Hong et al. (2016). The #114 verification pass
  (`docs/research/benchmarks.md`, section 2.4) found no licence on the author's page either. Status: **unverified**.
  The raw data is used for local research only, is never committed, and is not redistributed. Any output must
  cite the paper.

## Protocol (what the code does)

- Round `k` receives the files `L1..Lk`. Its target month is released in `L(k+1)`. Each round asserts that the
  history ends at the hour before the target month, so no future value can enter a forecast.
- The forecast month's temperatures are not released before the solution. The honest forecasters therefore use
  prior-year climatology of the 25-station mean (same hour, plus or minus 3 days, years before the target year
  only). The **oracle** variant uses the actual temperatures and is an upper bound, not a forecast.
- **Our forecaster** (`lgbm_cqr_climatology`) is `dtg.forecasting.quantile_gbm.QuantileGBM`, the class the
  dispatcher uses, now with a configurable level set (default P10/P50/P90 unchanged, so the dispatcher path is
  the same code). It is trained at 99 levels with the `forecasting` block of `config/assumptions.yaml`
  (learning rate 0.05, 31 leaves, 180 rounds, the config seed). The 80 % and other bands are split conformal
  (CQR) on symmetric pairs, using `dtg.forecasting.conformal.ConformalCalibrator`. Model A is fitted before a
  365-day calibration window and gives the residuals. Model B is fitted on all released data and gives the
  forecast.
- The feature set is ours: hour, day of week, month, day of year, climatological temperature, and load 364 and
  728 days earlier. The dispatcher's `origin_features` (15-minute steps, PV and EV covariates) cannot be used on
  hourly data that has neither.

## Adapters

| Name | What it is | Role |
|---|---|---|
| `seasonal_naive_official` | The organisers' benchmark file: same month last year, the same value at all 99 quantiles | Official benchmark |
| `seasonal_naive_364d` | Last year's same-weekday hour as the median, plus the empirical quantiles of year-over-year differences over the calibration window | Our simple probabilistic baseline |
| `vanilla_mlr_scenarios` | Hong's Vanilla model (arXiv:1603.01376, section 4.1): categorical calendar coding, ten weather scenarios | Literature baseline |
| `vanilla_numeric_sensitivity` | The same model with the printed equations read literally (numeric codes) | Sensitivity only |
| `lgbm_cqr_climatology` | Our forecaster as above | Under test |
| `lgbm_cqr_oracle_temperature` | Our forecaster with actual temperatures | Upper bound, not a forecast |

## Checks done

- **Reproduction of the official benchmark.** Its pinball matches the organisers' leaderboard row
  `Benchmark - Load` for all twelve weeks to within 1e-5 (`summary.md` of the baselines run). This confirms the
  round and target alignment.
- **Vanilla.** The categorical coding averages 8.23 over the twelve months, against 8.05 in Table 4 of
  arXiv:1603.01376 (text extraction). It is close but **not an exact reproduction**. The literal numeric coding
  averages 9.73.
- **Tests.** `tests/bench/test_gefcom.py` runs on a tiny synthetic layout with no network. It covers the pinball
  reference values, the label-to-timestamp parser (including its ambiguous cases), the leakage assertions,
  climatology using prior years only, a full on-disk layout read through the real reader, the leaderboard
  reader, the 364-day baseline on an exactly periodic series, the LightGBM CQR shape and ordering, the level
  configuration of `QuantileGBM`, and the zip path-traversal guard.

## Caveats and decisions for review

1. **Calibration window and Vanilla coding are chosen by the dev rule above, not by the earlier look.** The 365-day
   default and the categorical Vanilla coding are kept as the pre-registered row. Their earlier selection used scored
   rounds (see Protocol), so the pre-registered row is not a clean out-of-sample estimate.
2. **Coverage.** The smoke band covers 91 % of hours in round 4 (a dev round), against the nominal 80 %. It was not
   tuned. A cause is not established. Model A (the calibration model) is trained on data before the 365-day window, so
   its residuals may overstate the error of model B. Report it as it is.
3. **Earlier WIP numbers are superseded.** The WIP used 300 boosting rounds with its own parameters. The harness
   now trains the dispatcher class with the dispatcher's config (180 rounds). Its numbers are not reported here.
4. **Published numbers are not checked against the PDF.** Table 4 values were transcribed from extracted text
   in the #114 doc. The leaderboard is the provisional file in the package, not the final ranking. The
   organisers' "Rating" is not reproduced.
5. **Rank among teams** (in the full run) uses the mean weekly pinball of teams with all twelve weeks. It is our
   computation, not the official score.
6. **Coverage of the official benchmark is near zero by construction**, because it has the same value at every
   quantile. It is a point forecast, so the coverage column means little for it.
7. **Conformal coverage is measured, not guaranteed.** The guarantee needs exchangeability, which seasonal load
   does not satisfy (the same caveat as `dtg.forecasting.conformal`). The reported coverage is what it is.

## How to run

```bash
# Smoke, laptop, one round (Task 4, Jan 2011). Not a result.
.venv/bin/python -I scripts/bench_gefcom.py --fast

# Cheap baselines on all 12 rounds, laptop, about 10 s. No LightGBM.
.venv/bin/python -I scripts/bench_gefcom.py --skip-lgbm --out outputs/bench/gefcom2014-baselines

```

**Kaggle.** The shared kernel slug is `maadhavvh/dtg-custom`. Earlier job references are historical, not current job state. The kernel has internet access, so
the fetch step can download the package (about 126 MB). The job writes `summary.md`, `scores.csv`,
`published_leaderboard_load.csv` and `manifest.json` to `/kaggle/working/out/gefcom2014/`, which the fetch step
collects. Results enter `results/` only from a clean pushed sha.

## Known failing tests (not fixed here)

The historical G3 check found stale DT Guardian base fixtures; the later failed `ec56505` full gate also predates the current integration. This lane does not re-pin fixtures or validate against freshly generated expectations in the same job.

## Results

### Smoke: one round (Task 4, January 2011). Labelled smoke, not a result.

Source: `outputs/bench/gefcom2014-fast/` (run at commit 40cbadd). One month, one calibration, no ranking.

| Method | Pinball (Jan 2011) | Coverage80 |
|---|---|---|
| `seasonal_naive_official` (organisers' benchmark) | 18.738 | 0.003 |
| `seasonal_naive_364d` (ours, simple baseline) | 16.377 | 0.651 |
| `vanilla_mlr_scenarios` (Hong's Vanilla) | 11.915 | 0.711 |
| `vanilla_numeric_sensitivity` | 13.437 | 0.712 |
| `lgbm_cqr_climatology` (ours, forecaster under test) | 11.230 | 0.910 |
| `lgbm_cqr_oracle_temperature` (upper bound, not a forecast) | 3.448 | 0.898 |

What this smoke says, and does not say:

- It shows the harness runs end to end on real data for one round, with the official benchmark pinball matching the
  organisers' week-1 row. It is not a ranking and is not compared with the leaderboard.
- Our forecaster beats the Vanilla baseline here (11.23 against 11.92), but one month is far too little to call that a
  difference.
- Its 80 % band covers 91 % of hours, over-wide against the nominal 80 %. A likely cause, not tested here: model A
  (the calibration model) is trained on data before 2010, so its residuals may overstate the error of model B,
  and the 2010 calibration year includes the unusually cold December 2010.
- The oracle's 3.45 shows how much the forecast loses from not knowing the month's temperatures. Temperature
  forecasts, not the model, are the bottleneck on this data.


### Baselines only: all twelve rounds (local, no LightGBM, about 7 s)

Pinball loss per month (lower is better). Source: `outputs/bench/gefcom2014-baselines/scores.csv`, reproduced with
`python -I scripts/bench_gefcom.py --skip-lgbm`.

| Task | Month | seasonal_naive_official | seasonal_naive_364d | vanilla_mlr_scenarios | vanilla_numeric_sensitivity |
|---|---|---|---|---|---|
| 4 | 2011-01 | 18.738 | 16.377 | 11.915 | 13.437 |
| 5 | 2011-02 | 22.758 | 18.273 | 11.066 | 11.467 |
| 6 | 2011-03 | 13.216 | 9.920 | 8.616 | 9.472 |
| 7 | 2011-04 | 8.363 | 6.708 | 5.097 | 7.129 |
| 8 | 2011-05 | 10.916 | 8.679 | 7.482 | 8.737 |
| 9 | 2011-06 | 16.994 | 12.367 | 6.813 | 8.885 |
| 10 | 2011-07 | 13.404 | 9.550 | 9.693 | 12.824 |
| 11 | 2011-08 | 17.315 | 11.579 | 11.336 | 11.978 |
| 12 | 2011-09 | 13.837 | 9.548 | 6.135 | 7.129 |
| 13 | 2011-10 | 6.424 | 5.517 | 3.942 | 7.729 |
| 14 | 2011-11 | 10.938 | 7.453 | 6.343 | 7.829 |
| 15 | 2011-12 | 34.068 | 24.289 | 10.309 | 10.160 |
| **mean** | | **15.581** | **11.688** | **8.229** | **9.731** |
| mean coverage80 | | 0.003 | 0.756 | 0.578 | 0.491 |

For reference only, Table 4 of arXiv:1603.01376 (text extraction, not checked against the PDF) gives an average of
7.44 for its Lasso model, 8.05 for Vanilla, and 8.94 for BL. Those are not our models, and no comparison is made here.


### Full run (Kaggle CPU, clean `c5bde5b`, shard 0 of 2, 2026-12-22)

Source: `docs/validation/gefcom2014-c5bde5b/summary.md` (`manifest.json`, exit 0, `9717.1 s`, `dirty: false`).
Dev selection on rounds 4–6 chose **180 days** calibration (`9.841` vs `9.850` for 365 d) and `vanilla_mlr_scenarios` (`10.532` vs `11.459`).

| Method | Test rounds 7–15 pinball | Test coverage80 | All 12 rounds pinball | All 12 coverage80 |
|---|---:|---:|---:|---:|
| `seasonal_naive_official` | 14.695 | 0.003 | 15.581 | 0.003 |
| `seasonal_naive_364d` | 10.632 | 0.801 | 11.688 | 0.756 |
| `vanilla_mlr_scenarios` | 7.461 | 0.554 | 8.229 | 0.578 |
| `vanilla_numeric_sensitivity` | 9.156 | 0.456 | 9.731 | 0.491 |
| **`lgbm_cqr_selected` (180 d, headline)** | **7.389** | **0.815** | **8.002** | **0.822** |
| `lgbm_cqr_prereg` (365 d default) | 7.377 | 0.839 | 7.995 | 0.844 |
| `lgbm_oracle_selected` (upper bound) | 3.851 | 0.770 | 3.702 | 0.798 |

- Beats `seasonal_naive_official` on **9 of 9** test rounds (`7.389` vs `14.695`, −49.7 %), and beats our probabilistic `seasonal_naive_364d` baseline (`10.632`, −30.5 %). Note that `seasonal_naive_official` is a weak point forecast.
- Beats `vanilla_mlr_scenarios` on test mean pinball (`7.389` vs `7.461`, a **1.0 % margin with no CI**; won **5 of 9** test rounds and **lost the last four**, Sep–Dec 2011), with calibrated 80 % coverage (`81.5 %` vs `55.4 %`).
- Official benchmark reproduced within `< 1e-5` across all 12 rounds.
- After the event, by our own calculation over all 12 rounds on the provisional leaderboard file, `lgbm_cqr_prereg` (`7.995`) / `lgbm_cqr_selected` (`8.002`) would rank **4th of 9** teams that completed all 12 rounds (top three: 7.454, 7.505, 7.956; 4th published: 8.937). Not an official competition score; cite Hong et al. (2016); data licence unverified.
