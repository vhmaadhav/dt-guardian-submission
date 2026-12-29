# Day-ahead feeder outage-risk forecast on real Uttar Pradesh smart meters

**Status: model frozen, development intervals verified on Bareilly (`7fa70bf`), rules fixed, Mathura voltage STILL SEALED.**

## Why

Existing DT Guardian simulation runs assumed 24-hour advance knowledge of grid outage windows (`simulator/run.py:459`,
`dispatch/battery.py:11`). Real Indian distribution feeders experience semi-scheduled load shedding whose timetable shifts
across weeks. `src/dtg/forecasting/outage_risk.py` learns calibrated day-ahead quarter-hourly outage probabilities from
a feeder line's own past voltage dropouts and the clock, with no cloud or utility schedule feed.

## Data

| Set | Use | Source |
|---|---|---|
| Bareilly, Uttar Pradesh (voltage, 3-minute readings, 2019–2021) | Development | CEEW smart meters, CC0, Kaggle `jehanbhathena/smart-meter-data-mathura-and-bareilly` |
| **Mathura, Uttar Pradesh** (voltage, 3-minute readings, 2019–2021) | **Sealed test** | Same. Mathura voltage has never been read (gated by `open_test=True` in `up_meters.load_voltage`) |

Feeder lines are inferred strictly from each city's first 180 days of voltage readings by grouping meters whose
below-50 V dropouts correlate above 0.6 (groups of at least 3 homes). A line is marked dark when at least 70 % of its
reporting homes sit below 50 V.

## Development result (Bareilly, 16,827 day-ahead forecasts across 8 lines, `7fa70bf`)

Source: `docs/validation/up-outage-dev-7fa70bf/summary.json` (Kaggle CPU, `dtg-custom`, `7fa70bf`, `dirty: false`).
Silent voltage share: 32.6 %; candidate origins dropped by the 80 % history / full-horizon filter: 25.9 %.

| Method | Brier | Skill | AUC | Brier − 28 d rule [95 % block CI] | Power-on top-10 catch | Lines beating best rule (AUC) |
|---|---:|---:|---:|---|---:|---:|
| **Ours (on-site quarterly refit)** | **0.03793** | **21.9 %** | **0.841** | **−0.00199 [−0.00241, −0.00157]** | **36.1 %** (+3.57 pp [+2.32, +4.91]) | **8 / 8** |
| **Ours (leave-one-line-out, unseen line)** | **0.03841** | **20.9 %** | **0.833** | **−0.00151 [−0.00194, −0.00106]** | **35.9 %** (+3.43 pp [+2.28, +4.65]) | **8 / 8** |
| How often near this time, last 28 days | 0.03992 | 17.8 % | 0.827 | — | 32.5 % | — |
| How often near this time, last 7 days | 0.04051 | 16.6 % | 0.811 | — | 33.2 % | — |
| How often at this time, last 7 days | 0.04139 | 14.8 % | 0.769 | — | 34.6 % | — |
| Always the average | 0.04859 | 0.0 % | 0.500 | — | 10.4 % | — |
| Same as yesterday | 0.06704 | −38.0 % | 0.649 | — | 28.3 % | — |

- **Calibration:** every probability bin with > 200 samples matched observed frequency within `max(0.03, 25 % of forecast)` for both on-site and leave-one-line-out arms.
- **Edge footprint (1 CPU thread, `table` + `predict`):** **0.37 MB** model file, **2.7 ms** median latency per forecast.

## Rules, committed before Mathura voltage is opened

Frozen: `OutageRisk(rounds=200)`, all features in `outage_risk.NAMES`, `DARK_VOLTS = 50.0`, `SHARED = 0.7`,
`lines(minimum=3, alike=0.6)`. Lines are discovered once from Mathura's first 180 days (starting from the first step
with ≥ 15 reporting meters) and never regrouped; scoring starts at +180 days.

- **Primary arm (`onsite_primary`):** refitted at the start of each quarter on Bareilly + Mathura targets ending strictly before that quarter starts.
- **Secondary arm (`zero_shot_secondary`):** refitted quarterly on Bareilly targets only (never trained on Mathura; each Mathura line's own past 28 days enter as input features).
- **Rivals:** all five rules in `outage_risk.simple` (using Mathura's own pre-quarter base rate) **plus** a 2-parameter linear-shrinkage `recalibrated 28-day rule` fitted strictly on pre-quarter data.
- **Uncertainty:** 10,000 bootstrap draws of 7-day calendar blocks, resampling all lines together (seed 0).
- **Not evaluable** if zero lines are discovered, fewer than **100 unique `(line, timestamp)` dark quarter-hours** (counting each quarter-hour once, without 4× origin overlap), fewer than **10 cut days**, or fewer than **6 seven-day blocks** occur after +180 days.
- **Selection & crash/NaN policy:** `origins()` scores only forecasts whose next 24 h are fully observed; the script reports silent-meter share, dropped-origin share, and pre-24 h cut rate adjacent to kept vs dropped origins. If a crash, schema error, or `NaN` occurs on the real run, it is recorded honestly as a failed/not-evaluable opening and Mathura is not silently re-scored. The script records `git_sha`/`git_dirty` and refuses to overwrite an existing output file.

Each claim is judged separately on `onsite_primary` (and reported identically for `zero_shot_secondary`):

| Claim | Pass rule |
|---|---|
| **Primary: better than all simple rules** | `Brier(ours) − Brier(rival)` 95 % block-bootstrap interval lies strictly below `0` against **every** non-constant rule (`same as yesterday`, `7 d exact`, `7 d near`, `28 d near`, and `recalibrated 28-day rule`) |
| **Useful** | `Brier(ours) − Brier(always the average)` 95 % interval lies strictly below `0` |
| **Honest chances (calibrated)** | At least **3 populated bins** (> 200 samples each), and every such bin sits within `max(0.03, 25 % of forecast)` (7-day-block CIs on observed − forecast also reported) |
| **Edge size and speed** | Single thread `table` + `predict` median ≤ 1.0 s and model file ≤ 5.0 MB |
| **Catch rate and AUC** | Reported with 95 % block CIs against both the 28-day rule and the **best simple rule on catch** (all forecasts and power-on `out_now == 0`) and per line; not headline gates |

**Sealing order:** `scripts/up_outage_test.py` will NOT be run on Mathura until the closed-loop causal replay protocol
(`docs/benchmarks/up-replay.md`) is also finalized and committed, so both Mathura voltage tests remain blind when locked.
Mathura is opened once.
