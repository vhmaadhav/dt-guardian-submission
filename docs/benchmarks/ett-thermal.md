# ETT real-transformer check of the IS 2026-7 top-oil model (#123)

**Status: full run done on 2026-12-22. The top-oil structure is NOT supported by this test.** The fit is unidentified
on both transformers, and a memoryless regression with the same inputs does as well or better. The verdict rules were
committed before launch (`e1e46ab`). Do not write "validated on a real transformer" anywhere.

## What this does and does not validate

This checks the **structure** of the first-order top-oil model in `src/dtg/thermal/model.py` (ultimate top-oil
rise from load through the exponent `x`, top-oil time constant, Euler sub-stepping) against the measured oil
temperature `OT` of one real transformer (ETTh1 / ETTm1, Informer's ETT-small).

It does **not** validate the Indian DT parameters. The IS 1180 EEL-2 200 kVA profile (`config/assumptions.yaml`,
`thermal_profiles.is1180_eel2_200kva`) is a different unit at a different site. ETT's fitted values describe that
Chinese unit only.

## What ETT lacks, and what that implies

| Missing in ETT | Consequence for this check |
|---|---|
| **No ambient temperature.** Only `OT` and six load features. | The ambient is a **fitted proxy**: constant, daily harmonic, and an annual harmonic when the training span is at least 180 days. The fitted proxy absorbs any seasonal part of `OT` that the loads do not explain. The seasonal share of the fit is therefore a free fit, not a measured ambient. |
| **No nameplate.** No kVA rating, losses, cooling class, or impedance. | `rated_load` is a fitted scale of a load-magnitude proxy in feature units, not kVA. The loss ratio R, `k11`, `k22` and `tau_w` are held at the IS 1180 profile values, not checked. Losses and cooling class cannot be verified. ONAN is assumed and not verified. |
| **No winding (hot-spot) sensor.** | The hot-spot and relative-ageing outputs of the model are **not validated** here. Only top-oil is. |
| **Load features are not clean loads.** Signed, with 0 % to 35 % negative values per feature in the training split. | A non-negative magnitude proxy is used (see below). This is a documented choice, not a physical identity. |

## Data and licence

Source: `zhouhaoyi/ETDataset`, `ETT-small/` (Informer, Zhou et al., AAAI 2021, arXiv:2012.07436). Two
transformers at two stations, 2016-07 to 2018-06, hourly (ETTh1, ETTh2) and 15-minute (ETTm1, ETTm2).
Columns: `date, HUFL, HULL, MUFL, MULL, LUFL, LULL, OT`.

Pinned by commit `1d16c8f4f943005d613b5bc962e9eeb06058cf07` (`main`, last push 2021-06-04). Each file is fetched
from `raw.githubusercontent.com` at that commit and checked against the sha256 in `data/ett/manifest.json`
(committed). Raw files live in `data/raw/ett/` (gitignored).

**Licence (verified from the repository's `LICENSE` file at the pinned commit, 2026-10-22):**
Creative Commons **Attribution-NoDerivatives 4.0 International (CC BY-ND 4.0)**. LICENSE sha256
`83cbb5c31415b1d0ee1d20d35dae3fda3a045b85fae9364cc57facc9cd6e0946`.
- The earlier note that ETT is CC BY 4.0, from the Hugging Face loader, is **superseded** by this file. It is
  corrected in `docs/research/benchmarks.md`.
- CC BY-ND allows sharing with attribution but forbids derivatives. **No raw data and no modified copy of the
  data is committed.** Only the manifest (URLs and hashes) and summary tables are committed.
- The repo's `README` asks for the Informer citation. Cite it on any published number.

| File | Bytes | sha256 (manifest) |
|---|---|---|
| ETTh1.csv | 2589657 | `f18de3ad269cef59bb07b5438d79bb3042d3be49bdeecf01c1cd6d29695ee066` |
| ETTh2.csv | 2417960 | `a3dc2c597b9218c7ce1cd55eb77b283fd459a1d09d753063f944967dd6b9218b` |
| ETTm1.csv | 10360719 | `6ce1759b1a18e3328421d5d75fadcb316c449fcd7cec32820c8dafda71986c9e` |
| ETTm2.csv | 9677236 | `db973ca252c6410a30d0469b13d696cf919648d0f3fd588c60f03fdbdbadd1fd` |

Checked on load (pandas only; never executed): required columns, finite values, regular sampling.
ETTh1 has 17420 hourly rows, 2016-07-01 00:00 to 2018-06-26 19:00, no gaps.

## Load proxy (chosen on the training split only)

The six features are summed as absolute values: `LOAD = sum |HUFL|, |HULL|, |MUFL|, |MULL|, |LUFL|, |LULL|`.
Choice made from the **training split only** (first 8640 hourly rows of ETTh1). Correlation with `OT`, 1 to 12 h
trailing means: signed sum 0.36 to 0.47; absolute sum 0.40 to 0.56; useful-only (`HUFL, MUFL, LUFL`) 0.20 to 0.27;
the useless-only sum (`HULL, MULL, LULL`) 0.60 to 0.68. The absolute sum was preferred over the signed sum
because it keeps every load component. The useless-only sum is more correlated, but it drops the useful-load
components, so it was not chosen on correlation alone. The choice is documented, not physically derived.
Alternatives are not swept.

Training-split OT has a strong seasonal cycle (monthly means 8.0 to 33.8 °C) and a daily cycle of about 3 K (hourly
means 15.8 to 18.8 °C). The loads explain little of the seasonal part, so the ambient proxy matters.

## Model and fit

Physics (IEC 60076-7 top-oil, as in `thermal-method.md`), with `K = LOAD / rated_load`:

- ultimate rise `Δθo,u = dtheta_or · ((1 + K²R) / (1 + R))^x`, with `R = 9.862` (profile, held fixed);
- top-oil response `θo(t+Δt) = θo + Δt/(k11·τo) · [Δθo,u − (θo − θa)]`, `k11 = 1` (profile);
- sub-stepped exactly as `model.step`, with the closed form `x ← (1−c)ⁿ x + (1−(1−c)ⁿ)(rise + θa)`,
  checked against `model.simulate` to 1e-9 in `tests/thermal/test_ett.py`.

Fitted (4 physics + ambient basis): `rated_load`, `dtheta_or_k`, `tau_o_min`, `x_exp`, and the ambient
coefficients on `{1, cos/sin daily, cos/sin annual}` (annual only when the training span is at least 180 days).

**A-priori bounds** (fixed before any result was seen, not tuned on data): `x ∈ [0.5, 1.2]`,
`τo ∈ [15, 600] min`, `dtheta_or ∈ [1, 60] K`, `rated_load ∈ [0.01, 1000]` (log scale). Any parameter that ends
within 0.1 % of a bound is listed in `fit.json` as `at_bounds`. Such a fit is reported as unidentified.

Fit: Levenberg-Marquardt on the **training** free run from the first training OT. The first 2 days of residuals
are dropped. Three starts for `τo` (30, 150, 400 min), lowest cost kept.

## Protocol (fixed in advance)

- Split: Informer convention, 12 / 4 / 4 months of 30 days (train 8640, val 2880, test 2880 rows for hourly).
  Rows after the test slice are not used, as in the Informer loader. The smoke uses a proportional 18 / 6 / 6-day split.
- **Task A, free run (no test OT used):** the physics model runs from the first training OT with loads and fitted ambient.
  Baselines get the same information but no test OT:
  - persistence: last training OT held constant;
  - seasonal naive: last training day repeated;
  - linear regression on load;
  - linear regression on load plus the same ambient basis (matched features).
- **Task B, one step ahead:** each prediction at `t` may use observed `OT(t−1)` (persistence, physics step) or
  `OT(t−24 h)` (seasonal naive). The linear regressions are memoryless, so they are the same as in Task A.
- Metrics: MAE, RMSE, bias on val and test. No hyperparameter was tuned on val or test.

### Added on 2026-12-22, before any full-data run

Nothing above changes: same split, load proxy, bounds, baselines and metrics. Two additions, committed before launch:

- **Second transformer.** ETTh2 and ETTm2 run with the same command. ETTh1 and ETTm1 are one transformer, ETTh2 and
  ETTm2 the other, so there are **two** independent units here, not four.
- **How each file will be judged**, on the test split:
  1. *Identified*: the fit converged and no physical parameter is `at_bounds`. Otherwise the fit is unidentified, and
     no parameter value or claim about the model structure is quoted from it.
  2. *Thermal inertia adds something* (Task A): the physics MAE is lower than `linreg_load_plus_ambient_basis`, which
     has the same inputs but no memory. This is the main comparison.
  3. *Useful one step ahead* (Task B): the physics MAE is lower than `persistence_t_minus_1`.

  The sentence "the top-oil structure is supported on a real transformer" needs 1 and 2 on **both** units, at hourly
  and 15-minute resolution. Anything less is reported as mixed or not supported. All rows are published either way.

## Full result (Kaggle CPU, commit `e1e46ab`, 2026-12-22)

Test split: 24 Oct 2017 to 20 Feb 2018 (2880 hourly or 11520 quarter-hour rows). Mean absolute error in °C, physics
against the comparison named in the rules. Files: `docs/validation/ett-full-e1e46ab/`.

| Unit | File | 1. Identified? | 2. Free run: physics vs regression + ambient basis | 3. One step: physics vs last reading |
|---|---|---|---|---|
| 1 | ETTh1 | no (at bounds: `tau_o_min`, `x_exp`) | 7.77 vs 6.44: no | 0.83 vs 0.42: no |
| 1 | ETTm1 | no (at bounds: `tau_o_min`, `x_exp`) | 7.76 vs 6.43: no | 0.28 vs 0.21: no |
| 2 | ETTh2 | no (did not converge in 200 steps) | 3.64 vs 3.72: yes | 1.13 vs 0.84: no |
| 2 | ETTm2 | no (did not converge in 200 steps) | 3.64 vs 3.72: yes | 0.34 vs 0.21: no |

**Verdict: not supported.** Rule 1 fails on all four files, so no parameter value is quoted from these fits. Rule 2 fails
on unit 1. On unit 2 the physics is about 2 % better, too little to matter with an unidentified fit. Rule 3 fails on
all four files: repeating the last oil temperature is the better one-step forecast.

**Reading (written after seeing the result, so a hypothesis and not a finding).**
- ETT has no ambient temperature, rating or losses. Most of the oil temperature here follows the season, and the fitted
  ambient curve carries it. Little is left from which load heating and the time constant could be told apart.
- On unit 1 every free-running method is too hot, the physics by 7.8 °C on average and the regression by 6.4 °C. The
  relation between load, date and oil temperature changed after the training year.
- The result does not show that the IEC equation is wrong. It shows that this dataset cannot confirm it with these
  inputs. The model's remaining evidence is its reproduction of the standard's own worked example.
- A useful next test needs measured ambient, load and top-oil temperature from a unit with a known rating.

Nothing was refitted, and no bound, split or proxy was changed after seeing these numbers.

## Smoke result (one month, ETTh1, first 30 days, 18 / 6 / 6-day split) — NOT EVIDENCE

Command: `.venv/bin/python scripts/ett_thermal_fit.py --file ETTh1 --smoke-days 30`
Output: `outputs/ett/ETTh1-smoke30d/` (gitignored: `metrics.csv`, `metrics.md`, `fit.json`).

Test split, 144 hourly rows:

| Task | Model | MAE (°C) | RMSE (°C) | Bias (°C) |
|---|---|---|---|---|
| A free run | physics IS 2026-7 top-oil | 9.2663 | 9.4333 | −9.2663 |
| A free run | persistence (last train OT) | 7.0393 | 7.3401 | −7.0393 |
| A free run | seasonal naive (last train day) | 5.5149 | 5.9201 | −5.5149 |
| A free run | linreg on load | 9.6733 | 9.9458 | −9.6733 |
| A free run | linreg on load + ambient basis | 9.2091 | 9.4586 | −9.2091 |
| B one step | physics step from observed OT(t−1) | 9.1185 | 9.2845 | −9.1185 |
| B one step | persistence OT(t−1) | 1.1436 | 1.4406 | 0.0151 |
| B one step | seasonal naive OT(t−24 h) | 1.2848 | 1.6287 | −0.1446 |

Fit (smoke): `rated_load`, `dtheta_or_k`, `tau_o_min`, `x_exp` **all at their bounds**
(1000, 1 K, 15 min, 1.2). `cond(J) = inf`. The fitted model is an ambient-only curve with a negligible load
response. Smoke residual RMSE on the fitted segment is 3.74 °C.

**Reading.** Eighteen training days cannot identify the top-oil dynamics: the load signal carries too little
information about OT over that window. The physics numbers therefore say nothing about the structure. They show
that the pipeline runs end to end and that the bounds prevent the unbounded drift seen in an earlier unbounded run
(τo ≈ 10¹³ min, dtheta ≈ 4000 K; that run was superseded). The Task-B one-step
persistence beats the physics step here because the physics fit chose a fast response, so the step ignores the
observed state. The full-year fits are reported above.

## Synthetic recovery tests (run locally, no network)

`tests/thermal/test_ett.py` (14 tests, all fast):
- the closed-form path equals `model.simulate` (dt 60 min and 15 min) and the one-step equals `model.step` to 1e-9;
- noise-free data simulated from the model are recovered: rated load within 1 %, rise within 1 %, τo within 2 %, x within 0.02;
- the Jacobian is ill-conditioned (condition number 1.3e4 to 1.5e4, noise-free and noisy alike), so with 0.15 °C noise
  `rated_load` and `dtheta_or_k` move along a ridge. Only τo, x, residual level, and the fitted path are checked. The fitted noise-free path matches the true path
  to 0.006 °C RMSE (seeds 3, 7, 11). The test threshold is 0.02 °C;
- the fit does not read test rows (corrupting them leaves the fit unchanged);
- the Informer split is chronological and disjoint; a too-short series is refused;
- a raw file whose sha256 differs from the manifest is refused.

Identifiability finding: the effective rated load and the rise are weakly separated, and noise moves the estimates along that ridge. Report the path
and τo, not the individual parameter values.

## Deep baseline (run on Kaggle, 2026-12-22)

`scripts/ett_deep_baseline.py`: a 2-layer LSTM (hidden 64), 96 h input of seven standardised features, direct
24 h OT forecast, Informer-style split, Adam 1e-3, batch 128, at most 20 epochs with early stop on val, torch seed 0.
ETTh1 test, 24 h ahead, 2857 windows: MAE 3.67 °C, RMSE 4.10 °C, early stop after 5 epochs (torch 2.16.0+cpu; one seed).
It is never run on the laptop. It exits with a message if torch is missing. Only its windowing helper
(`make_windows`) is tested locally.

**Comparability.** The LSTM sees the last 96 h of observed OT at every origin and forecasts 24 h. The physics model
runs free from the start of training and receives no test OT. These are different tasks. A ranking of the two is
not valid, so the two results are reported side by side with this caveat.

**Published numbers: none quoted.** The Informer table values listed in `docs/research/benchmarks.md` are marked
"re-check in PDF". The arXiv PDF (2012.07436) could not be read here (broken cross-reference table), so the values
were not verified. Quote them only after checking the primary paper's table.

## Kaggle

The kernel builds its own Python environment without torch, so the deep baseline installs it first. The first launch
of that job failed for this reason (exit 2), the second on a wrong install flag, and the third ran; the four physics fits were not affected.

The Kaggle job scripts are not part of this submission.

## Reproduce locally (smoke only)

```bash
make install
.venv/bin/python scripts/fetch_ett.py            # verifies the manifest; downloads missing files
.venv/bin/python scripts/ett_thermal_fit.py --file ETTh1 --smoke-days 30
.venv/bin/pytest -q tests/thermal/test_ett.py
```

`scripts/fetch_ett.py --record` is first-time pinning only. It rewrites the manifest and must not be run
to change an existing pin.
