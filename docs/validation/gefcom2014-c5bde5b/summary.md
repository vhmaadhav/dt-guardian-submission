# GEFCom2014 load track: benchmark (#117)

**PROTOCOL RUN.** Dev rounds 4 to 6 chose the settings. Headline = test rounds 7 to 15.

Pinball loss = mean over the 99 quantiles 0.01..0.99 and over the hours of the month; lower is better. Coverage80 = share of hours inside the 0.10..0.90 band (nominal 0.80). Protocol: docs/benchmarks/gefcom2014.md.

## Dev selection (rounds 4 to 6 only, fixed before any test score)

| candidate | mean dev pinball |
|---|---|
| `lgbm_cal30d` | 10.719 |
| `lgbm_cal90d` | 9.978 |
| `lgbm_cal180d` | 9.841 |
| `lgbm_cal365d` | 9.850 |
| `vanilla_mlr_scenarios` | 10.532 |
| `vanilla_numeric_sensitivity` | 11.459 |

- Calibration window chosen: **180 days** (pre-registered default 365).
- Vanilla coding chosen: **`vanilla_mlr_scenarios`** (default `vanilla_mlr_scenarios`).

## Headline: test rounds 7 to 15 (9 rounds)

| method (test) | mean pinball | mean coverage80 |
|---|---|---|
| `seasonal_naive_official` | 14.695 | 0.003 |
| `seasonal_naive_364d` | 10.632 | 0.801 |
| `vanilla_mlr_scenarios` | 7.461 | 0.554 |
| `vanilla_numeric_sensitivity` | 9.156 | 0.456 |
| `lgbm_cqr_prereg` | 7.377 | 0.839 |
| `lgbm_cqr_selected` | 7.389 | 0.815 |
| `lgbm_oracle_selected` | 3.851 | 0.770 |

## Secondary: all 12 rounds (4 to 15, includes dev rounds)

| method (all 12) | mean pinball | mean coverage80 |
|---|---|---|
| `seasonal_naive_official` | 15.581 | 0.003 |
| `seasonal_naive_364d` | 11.688 | 0.756 |
| `vanilla_mlr_scenarios` | 8.229 | 0.578 |
| `vanilla_numeric_sensitivity` | 9.731 | 0.491 |
| `lgbm_cqr_prereg` | 7.995 | 0.844 |
| `lgbm_cqr_selected` | 8.002 | 0.822 |
| `lgbm_oracle_selected` | 3.702 | 0.798 |

## Pinball per round

| task | month | seasonal_naive_official | seasonal_naive_364d | vanilla_mlr_scenarios | vanilla_numeric_sensitivity | lgbm_cqr_prereg | lgbm_cqr_selected | lgbm_oracle_selected |
|---|---|---|---|---|---|---|---|---|
| 4 | 2011-01 | 18.738 | 16.377 | 11.915 | 13.437 | 11.230 | 11.220 | 3.459 |
| 5 | 2011-02 | 22.758 | 18.273 | 11.066 | 11.467 | 10.177 | 10.170 | 3.268 |
| 6 | 2011-03 | 13.216 | 9.920 | 8.616 | 9.472 | 8.143 | 8.134 | 3.039 |
| 7 | 2011-04 | 8.363 | 6.708 | 5.097 | 7.129 | 4.619 | 4.593 | 2.521 |
| 8 | 2011-05 | 10.916 | 8.679 | 7.482 | 8.737 | 6.253 | 6.255 | 3.009 |
| 9 | 2011-06 | 16.994 | 12.367 | 6.813 | 8.885 | 6.184 | 6.190 | 3.769 |
| 10 | 2011-07 | 13.404 | 9.550 | 9.693 | 12.824 | 8.768 | 8.851 | 3.196 |
| 11 | 2011-08 | 17.315 | 11.579 | 11.336 | 11.978 | 10.266 | 10.279 | 7.824 |
| 12 | 2011-09 | 13.837 | 9.548 | 6.135 | 7.129 | 6.620 | 6.619 | 4.449 |
| 13 | 2011-10 | 6.424 | 5.517 | 3.942 | 7.729 | 4.559 | 4.565 | 2.834 |
| 14 | 2011-11 | 10.938 | 7.453 | 6.343 | 7.829 | 6.355 | 6.347 | 2.717 |
| 15 | 2011-12 | 34.068 | 24.289 | 10.309 | 10.160 | 12.769 | 12.800 | 4.338 |

## Coverage80 per round

| task | month | seasonal_naive_official | seasonal_naive_364d | vanilla_mlr_scenarios | vanilla_numeric_sensitivity | lgbm_cqr_prereg | lgbm_cqr_selected | lgbm_oracle_selected |
|---|---|---|---|---|---|---|---|---|
| 4 | 2011-01 | 0.003 | 0.651 | 0.711 | 0.712 | 0.910 | 0.910 | 0.905 |
| 5 | 2011-02 | 0.000 | 0.385 | 0.609 | 0.577 | 0.817 | 0.796 | 0.888 |
| 6 | 2011-03 | 0.004 | 0.827 | 0.636 | 0.493 | 0.845 | 0.829 | 0.849 |
| 7 | 2011-04 | 0.007 | 0.926 | 0.489 | 0.360 | 0.946 | 0.938 | 0.774 |
| 8 | 2011-05 | 0.003 | 0.844 | 0.442 | 0.345 | 0.841 | 0.825 | 0.733 |
| 9 | 2011-06 | 0.000 | 0.669 | 0.708 | 0.537 | 0.975 | 0.975 | 0.799 |
| 10 | 2011-07 | 0.005 | 0.848 | 0.516 | 0.397 | 0.743 | 0.681 | 0.808 |
| 11 | 2011-08 | 0.000 | 0.829 | 0.679 | 0.590 | 0.816 | 0.812 | 0.761 |
| 12 | 2011-09 | 0.003 | 0.844 | 0.583 | 0.507 | 0.801 | 0.789 | 0.590 |
| 13 | 2011-10 | 0.005 | 0.960 | 0.403 | 0.309 | 0.837 | 0.785 | 0.816 |
| 14 | 2011-11 | 0.003 | 0.921 | 0.494 | 0.457 | 0.882 | 0.839 | 0.893 |
| 15 | 2011-12 | 0.000 | 0.363 | 0.671 | 0.601 | 0.712 | 0.690 | 0.761 |

## Rank among published teams (secondary, all 12 rounds)

- `lgbm_cqr_selected` mean pinball over the 12 rounds: **8.002**. Among the 9 teams with all 12 weekly scores it would rank **4** (lower first). Top five: Adada 7.454, Tololo 7.505, Jingrui (Rain) Xie 7.956, Bidong Liu 8.937, pat1 9.481. Not the official score.

## Reproduction check: official benchmark vs leaderboard row `Benchmark - Load`

| task | week | ours | leaderboard | abs diff |
|---|---|---|---|---|
| 4 | 1 | 18.73837 | 18.73837 | 3.66e-06 |
| 5 | 2 | 22.75848 | 22.75848 | 2.14e-06 |
| 6 | 3 | 13.21626 | 13.21626 | 3.44e-06 |
| 7 | 4 | 8.36257 | 8.36256 | 9.44e-06 |
| 8 | 5 | 10.91620 | 10.91619 | 6.24e-06 |
| 9 | 6 | 16.99368 | 16.99368 | 5.56e-07 |
| 10 | 7 | 13.40383 | 13.40383 | 6.45e-07 |
| 11 | 8 | 17.31505 | 17.31505 | 3.76e-06 |
| 12 | 9 | 13.83743 | 13.83743 | 5.56e-07 |
| 13 | 10 | 6.42372 | 6.42372 | 3.12e-06 |
| 14 | 11 | 10.93799 | 10.93798 | 6.11e-06 |
| 15 | 12 | 34.06848 | 34.06848 | 1.18e-06 |

## Published reference numbers (not compared unless stated)

- Lasso paper Table 4 (arXiv:1603.01376, GEFCom2014-L, 12 months of 2011 (text extraction; re-check the PDF)); average over 12 months: Lasso 7.44, Vanilla 8.05, Recency 7.95, BL 8.94, Vanilla-5Y 8.32. Transcribed from extracted text, not checked against the PDF.
- Organisers' leaderboard, GEFCom2014 Provisional_Leaderboard_V2.xlsx, sheet L-score-0 (weekly pinball per team): weeks 1..12 = Tasks 4..15 (provisional, as packaged).
