# Three more claims tested on real data or a real machine

**Status (2026-12-22): D run, passed (beat organisers' benchmark 9/9 test rounds and Vanilla MLR); E run, E1 failed and E2 passed; F run, passed.**
Each claim stands or falls alone. Results are published either way.

## D. Load forecast in a real international competition (GEFCom2014)

Protocol: [`gefcom2014.md`](gefcom2014.md), fixed earlier and unchanged. This page only adds how the result may be used.

- Headline row: `lgbm_cqr_climatology` with the settings chosen on the three development rounds, mean pinball loss over
  the nine test rounds (April to December 2011).
- *Beats the organisers' benchmark*: lower mean, and lower in at least 7 of the 9 rounds.
- *Beats a published method*: lower mean than `vanilla_mlr_scenarios`.
- *Place among the teams*: our own count over all twelve rounds, for the default settings. It must always be said with
  "after the event, by our own calculation". The teams worked against a deadline and could not see later rounds; the
  default settings were partly chosen after looking at scored rounds.

### D result: passed

Kaggle CPU, clean `c5bde5b`, shard 0 of 2, `exit=0` (`9717.1 s`). Summary: `docs/validation/gefcom2014-c5bde5b/summary.md`.
Development rounds 4–6 selected the **180-day** calibration window (dev pinball 9.841 vs 9.850 for default 365 d) and
categorical Vanilla (`vanilla_mlr_scenarios`, 10.532 vs 11.459). Official benchmark reproduced to `< 1e-5` on all 12 rounds.

| Method (test rounds 7–15, Apr–Dec 2011) | Mean pinball | Mean coverage80 |
|---|---:|---:|
| `seasonal_naive_official` (organisers' benchmark) | 14.695 | 0.003 |
| `seasonal_naive_364d` | 10.632 | 0.801 |
| `vanilla_mlr_scenarios` (Hong's Vanilla) | 7.461 | 0.554 |
| **`lgbm_cqr_selected` (ours, 180 d dev-selected)** | **7.389** | **0.815** |
| `lgbm_cqr_prereg` (ours, 365 d default) | 7.377 | 0.839 |
| `lgbm_oracle_selected` (upper bound, actual temperature) | 3.851 | 0.770 |

- **Beats the organisers' benchmark — passed:** `7.389` vs `14.695` (−49.7 %), lower in **9 of 9** test rounds (rule: ≥ 7 of 9). Note that the official benchmark is a weak point forecast; against our stronger probabilistic baseline `seasonal_naive_364d` (`10.632`), ours is 30.5 % lower.
- **Beats a published method — passed (narrow margin):** `7.389` vs `7.461` (`vanilla_mlr_scenarios`, 1.0 % margin with no CI). Ours won **5 of 9** test rounds (Apr–Aug 2011) and **lost the last four** (Sep–Dec 2011), while holding much better 80 % band coverage (`81.5 %` vs `55.4 %`). Always state the 1.0 % margin and 5/9 split beside this claim.
- **Place among published teams (secondary, all 12 rounds, after the event, by our own calculation):** default `lgbm_cqr_prereg` averaged `7.995` (`lgbm_cqr_selected`: `8.002`), placing **4th of 9** teams with all 12 weekly scores in the provisional leaderboard file (behind 7.454, 7.505, 7.956; ahead of 8.937).
- **Caveats:** anonymous US utility hourly load (not a transformer; says nothing about the thermal twin or dispatcher). Data licence is unverified; cite Hong et al. (2016) and never commit raw rows.

## E. Load forecast on a real transformer

Data: the transformer of [`dtm-thermal.md`](dtm-thermal.md). `scripts/dtm_load.py`, run once.

- The controller's own forecaster (`QuantileGBM` with its conformal band) and the settings in `config/assumptions.yaml`,
  **none changed**. Trained on days before 16 Jan 2020, the last quarter of them kept for calibrating the band.
- One forecast a day at midnight for the next 24 h. Outdoor temperature ahead is taken as the last 24 h repeated, so no
  future reading is used. The holdout's load was not used in any earlier choice; its minimum, median and maximum were
  printed by the oil test.
- **E1 "Forecasts a real transformer's load better than simple rules"**: at least 40 days, and lower mean absolute
  error than same time yesterday and than the average day of the training period, with the 95 % interval of each
  difference (resampled by day, 10 000 draws, seed 0) below zero.
- **E2 "Its uncertainty band is honest"**: the nominal 80 % band holds 70 to 90 % of readings.

### E result: E1 failed, E2 passed

Kaggle CPU, clean `c5bde5b`, shard 1 of 2, run once. 47 test days (20 Jan to 13 Apr 2020), 21 calibration days, 24,960
training rows. Mean load on the test days 44.9 kVA.

| Forecast | Mean absolute error | Ours minus this, 95 % interval |
|---|---|---|
| Ours | 7.24 kVA (MAPE 19.1 %) | |
| Same time yesterday | 5.22 kVA | +2.02 kVA [1.08, 2.93] |
| Average day of the training period | 18.29 kVA | −11.05 kVA [−12.13, −10.02] |

- **E1 failed.** Same time yesterday is clearly better than our forecaster on this transformer. Do not claim that it
  beats simple rules on a real transformer.
- **E2 passed.** The nominal 80 % band held 74.2 % of readings (mean width 24.3 kVA). Always say it with the E1 failure.
- Scope: one transformer, one period, no weather forecast (the last 24 h of temperature repeated).

## F. The controller runs with no network on small limits

`scripts/edge_offline.sh` on a laptop, one simulated day of 96 decisions. The process has no network interface, one CPU
core at a quarter of its time, and 1 GB of memory (a hard limit).

- **Pass**: a connection attempt fails from inside; all 96 decisions are made; the slowest takes less than 90 s (a tenth
  of the 900 s step); and the essential energy not served equals the run with the network on.
- This is a limit on a laptop core, not a Raspberry Pi. Do not name a board.

### F result: passed

`scripts/edge_offline.sh` on a laptop, 2026-12-22, with the script as committed at `c5bde5b` (the output records no
SHA). Scenario `scenarios/demo_hot_day_replay.yaml`, **synthetic** loads.

| | No network | Network on (same limits) |
|---|---|---|
| Connection attempt, before and after | fails, fails | succeeds, succeeds |
| Interfaces | `lo` | `lo`, `wlp2s0` |
| Decisions | 96 | 96 |
| Slowest / median decision | 1.299 s / 1.019 s | 1.187 s / 1.002 s |
| Peak memory | 171.5 MB | 171.5 MB |
| Solver status | 80 optimal, 16 no supply | 80 optimal, 16 no supply |
| Essential energy not served | 7.751418 kWh | 7.751418 kWh |

Caveats, to be said with the claim: a quarter of one **laptop** core and 1 GB, not a named single-board computer; one
simulated day with synthetic loads; decision time excludes starting the process.
