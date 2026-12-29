# Neighbourhood load forecaster against Amazon's and Google's models

**Status: design frozen, rules fixed (`ebc6fcc`). Both sealed tests opened once on 2026-12-22 at `ebc6fcc`. Test 1 (Mathura): matched Google TimesFM 2.5, beat all simple rules, honest band passed (74.4 %); Amazon Chronos-2 was more accurate (+0.34 pp). Test 2 (Slovenia): FAILED — all 12 stations hit `NaN` on solar-exporting feeders; no claim supported on Slovenia.**

## Why

The controller's first forecaster lost to "same as yesterday" on a real transformer (`real-claims.md`, part E). This is
its replacement: `src/dtg/forecasting/neighbourhood.py`. It uses only past load and the clock.

## Data

| Set | Use | Source |
|---|---|---|
| Bareilly, Uttar Pradesh: 46 homes, May 2019 to Oct 2021 | Development | CEEW smart meters, CC0, Kaggle `jehanbhathena/smart-meter-data-mathura-and-bareilly` |
| **Mathura, Uttar Pradesh**: about 50 homes, May 2019 to Feb 2021 | Sealed test 1 | Same. Only file names, row counts and dates have been read |
| **Slovenia: 12 real 20/0.4 kV transformer stations**, 2025 | Sealed test 2 | STREAM project, CC BY 4.0, https://zenodo.org/records/20927130. Only column names, row count, first and last time stamp and missing share have been read |

The homes of a city are averaged into one neighbourhood load. About 50 homes is less than a 200 kVA transformer serves,
so the load is jumpier than a real feeder's.

## Development result (Bareilly, 847 day-ahead forecasts, 2020 and 2021)

Error is the mean absolute error as a share of the average load.

| Method | Error | Ours minus this, 95 % interval |
|---|---:|---|
| **Ours, second design (frozen)** | **16.81 %** | |
| Ours, first design | 16.87 % | |
| Amazon Chronos-2 | 16.92 % | −0.11 [−0.32, +0.08] |
| Google TimesFM 2.5 | 17.03 % | −0.22 [−0.39, −0.06] |
| Average of last 7 days | 19.27 % | |
| Same time yesterday | 21.41 % | |

Tried and not kept because they changed almost nothing: 400 rounds, three seeds, other blends. In an earlier round of
517 forecasts Amazon's older Chronos-Bolt scored 16.89 % against 16.78 % for our first design. Averaging ours with
Chronos-2 is better than either (16.64 %), but needs the large model.

## Rules, committed before either test is opened

Frozen: `NeighbourhoodForecaster(rounds=200)`, refitted at the start of each quarter on data from before that quarter.
Every method forecasts the same 24-hour windows. The pretrained models get the last 2048 readings (21 days) and no tuning.

- **Test 1, Mathura.** Every six-hourly start from 1 Oct 2019. Ours learns **only from Bareilly**, never from Mathura.
- **Test 2, Slovenia.** Every fifth six-hourly start from 1 Apr 2025, each station weighted equally. Ours learns from
  Bareilly and from the stations' own earlier months, as a controller on site would. The rivals are not trained on
  site; that must be said. A version of ours that never saw the stations is also reported.

For each rival and each test, from the 95 % interval of the difference in error (whole days resampled, 10 000 draws):

- **"More accurate than X"**: the interval lies below zero.
- **"As accurate as X"**: its upper end is below 2 % of X's own error.
- Otherwise: **not shown**, and X is not named in any claim about that test.
- **"Honest range"**: the 80 % band holds 70 to 90 % of readings.

Speed and size are measured on the same Kaggle machine, one thread, one forecast at a time. A rival that fails to run is
reported as such and gives no claim. Each test is opened once. "World's best" is not a claim any result here supports.

## Sealed Test 1: Mathura, Uttar Pradesh (opened once, 2026-12-22)

1,804 day-ahead forecasts over 456 days (1 Oct 2019 to 19 Feb 2021). Ours trained **only on Bareilly**, never on Mathura.
Source: `docs/validation/up-forecaster-ebc6fcc/mathura.json` (Kaggle `dtg-custom-s0of3`, `ebc6fcc`, `dirty: false`, exit 0).

| Method | Error | Ours minus this [95 % interval] | Verdict |
|---|---:|---|---|
| Amazon Chronos-2 (478 MB) | 17.86 % | +0.34 [+0.21, +0.48] | Chronos-2 more accurate (not shown) |
| **Ours (`NeighbourhoodForecaster`, 1.9 MB)** | **18.21 %** | | |
| Google TimesFM 2.5 (200M) | 18.29 % | −0.08 [−0.29, +0.11] | **as accurate** |
| Blend of recent days | 18.73 % | −0.52 [−0.71, −0.34] | **more accurate** |
| Average of last 7 days | 19.69 % | −1.48 [−1.84, −1.13] | **more accurate** |
| Same time yesterday | 22.99 % | −4.78 [−5.13, −4.45] | **more accurate** |
| Same time last week | 26.94 % | −8.74 [−9.57, −7.95] | **more accurate** |

- **Honest 80 % band:** passed our 70–90 % rule (**74.4 %**), though it under-covered the nominal 80 % target and trailed Chronos-2 (77.3 %) and TimesFM 2.5 (79.0 %).
- **Edge size and speed (same Kaggle CPU, 1 thread, 1 forecast at a time; source: `docs/validation/up-forecaster-ebc6fcc/mathura_speed.txt`):** ours is **1.9 MB** and **14.2 ms** per forecast, against **478 MB** and **671 ms** for Amazon Chronos-2 (47× faster, 250× smaller). Make **no** speed claim against TimesFM 2.5: its batch run used 4 threads (`0.65 s/forecast`) and was not timed single-threaded.
- **Provenance note:** this sealed result is attributed strictly to frozen commit `ebc6fcc` (before the post-Slovenia zero-mean bugfix in `537e3e8`).
- **What may be said:** *"On 1,804 day-ahead forecasts over 456 days of real Uttar Pradesh smart meters from an unseen city (Mathura, trained only on Bareilly), our offline 1.9 MB forecaster (`ebc6fcc`) matched Google's 200M-parameter TimesFM 2.5 (18.21 % vs 18.29 % error), beat every simple rule by 0.5 to 8.7 percentage points, held 74.4 % coverage on its 80 % band, and ran in 14.2 ms per forecast on one CPU thread — 47× faster and 250× smaller than Amazon Chronos-2 (478 MB, 671 ms), which was 0.34 percentage points more accurate."*
- **What may not be said:** do not claim to beat or match Amazon Chronos-2 on Mathura (its 95 % CI `[+0.21, +0.48]` lies entirely above zero, so Chronos-2 was more accurate), and make no speed claim against TimesFM 2.5.

## Sealed Test 2: Slovenia (12 transformer stations — opened once, 2026-12-22, FAILED)

2,628 day-ahead forecasts across 12 real 20/0.4 kV stations (219 days each, 1 Apr to 29 Dec 2025).
Source: `docs/validation/up-forecaster-ebc6fcc/slovenia.json` (Kaggle `dtg-custom-s1of3`, `ebc6fcc`, `dirty: false`, exit 0, `3034.2 s`).

**Result: failed (`NaN` on all 12 stations for ours, honest band `false`, neither pretrained rival matched).**

- **Root cause found:** in `neighbourhood.py:115–116`, `trend_1` and `trend_3` divide by the signed mean daily power `np.nanmean(level[:, 1:], axis=1)`. On European stations with net solar export, signed multi-day mean power crosses zero (`inf`/`NaN`), poisoning the linear model's standardization and weights during on-site refits (`band_holds["ours"] = 0.257`, `error_percent["ours"] = NaN` on all 12 stations).
- **Pretrained rivals and baselines (all finite):** Amazon Chronos-2 **17.78 %** (cov80 76.1 %), Google TimesFM 2.5 **19.88 %** (cov80 80.4 %), blend of recent days **24.01 %**, 7-day average **26.10 %**, same time yesterday **26.59 %**, same time last week **28.34 %**.
- **Artefact warning:** the `"more accurate"` verdict strings against simple rules inside `slovenia.json` are **invalid NaN-skipping artefacts** of `pd.Series.groupby().sum()` over the partial finite subset before NaN contamination, not valid passes. On that partial finite subset alone, ours trailed Chronos-2 by +3.2 to +5.3 pp and TimesFM 2.5 by +0.4 to +2.7 pp.
- **Verdict:** **no claim on Slovenia.** Neither Chronos-2, TimesFM 2.5, nor simple rules are claimed as matched or beaten on Slovenia, and the test is spent (the post-test zero-mean fix `537e3e8` requires new data for any future sealed claim).
