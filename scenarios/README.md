# Synthetic scenario library

All loads, faults and forecast errors are synthetic; real-weather cases use committed
Open-Meteo reanalysis, not field measurements. Run `make sim SCENARIO=smoke` or
`python -m dtg.simulator.run scenarios/hot_evening.yaml --out /tmp/run`.

Keys (optional unless stated):

- `name` (required): output directory label; `description`: purpose.
- `days` (required): `pick: design_hot|heatwave_run|typical|hottest_contiguous` with `n` selections;
  heatwave `n` counts runs, not days. Alternatively `start`, `end` (exclusive)
  ISO local dates, or `synthetic: {tmax, tmin, n}` in °C and days.
- `variant`: DT-REF (default) or DT-LIGHT; `seed`: root deterministic seed.
- `thermal_profile`: named assumptions profile; `criterion_mode`: normal/emergency.
- `controller: {name, params}`: a name from `dtg.dispatch.registry`: `no_control`, `dt_guardian`, `fixed_threshold`, `tariff_dr`, `battery_only`, `oracle` (DT Guardian with the oracle forecaster, which is forced), `dtg_no_uncertainty` (DT Guardian planning on p50) and `dtg_no_fairness` (DT Guardian with `fairness_weight: 0`), and `rotation` (roster comparator: opt-in AC in a fixed round-robin, two-hour stretch limit; `docs/p0-scenarios.md`). `params` are controller options; baselines take none.
- `forecaster: {name, params}`: persistence or oracle; optional `spread_frac`.

- `controller: {name, params}`: `no_control` (default), `fixed_threshold`, `tariff_dr`,
  `battery_only`, `dt_guardian` or `oracle`; see Controllers below.
- `forecaster: {name, params}`: persistence, oracle or quantile_gbm; optional `spread_frac`.
- `ambient_forecast: {bias_c, sd_c}`: °C error; null sd uses assumptions default.
- `bess_kwh`: energy capacity; zero means absent.
- `bess_topology`: `critical_bus` (default) or `lv_busbar`; with grid available the lv_busbar battery can offset any DT load (no export by default). Outages island the critical bus in both topologies.
- `events: {overrides}`: generator overrides; `disable` lists outages/comms/meter/timeouts;
  `outages` explicit timestamp pairs; `outages_local` daily HH:MM pairs (24:00 allowed
  as end); `outage_rate_per_day` overrides random frequency; `outage_profile` selects a fitted
  profile (`scaled_urban` default, `legacy_esmi`, `scaled_rural`, `scaled_municipal`).
  Forced and disabled outages are mutually exclusive. Local pairs must end after start.
- `overrides`: existing assumption dot-path → point value; never changes uncertainty ranges.
- `headroom_every_steps`: positive recomputation period (default 4), shifted/padded between calls.
- `save_loads`: write BAU load kW matrix as gzip (default false).
- `heat_alert`: manual heat-alert input (#97), `{dates: [YYYY-MM-DD, ...], level:
  yellow|orange|red, source: "..."}`. Optional sibling `heat_alert_file: path.csv` with a
  `date,level` header adds per-date levels; relative paths resolve from the repository root.
  Dates are validated, deduplicated and sorted, duplicates keep the more severe level, and
  `source` is required. There is no network or IMD API: the input is manual/file only. With the
  key absent, every run is the pre-#97 run. See `docs/heat-resilience.md`.

Non-contiguous days are independent thermal blocks, logged with BLOCK_START. Each
block is validated against the regular schema, starts at steady state and contributes
to cumulative loss of life. No thermal evolution is invented over unobserved gaps.
Absent power-flow values and skipped headroom are NaN, not invented zero measurements.
Forecast tails repeat the preceding day then hold the final value. Persistence retains
its supplied first-day same-clock convention (optimistic cold start, disclosed in manifest).
EV requested/delivered totals and completion include only fully observed sessions;
truncated sessions have separate counts and energy totals. The synthetic weather mode uses a committed first-day
irradiance proxy. No-control BESS does not recharge automatically between outages.

`manifest.json` records the run: git metadata, seed, resolved config and its SHA-256, `n_steps`,
runtime, `controller` (the class), `controller_label` (the scenario/registry name, so an ablation run
is identifiable), `controller_params` (registry defaults merged with scenario params, so an ablation's
`use_quantile: 0.5` is visible in the output) and `headroom_quantile` (the quantile the thermal
headroom was built on; `null` when the controller does not use headroom).

## Controllers and ablations

Run `make sim SCENARIO=reserve_flex` for the [reserve policy example](reserve_flex.yaml).
Its controller computes a fresh local thermal cap in `headroom_kva_applied`. It does not request
the full forecast horizon. The [evaluation guide](../docs/reserve-dispatch.md) explains the
information available to each controller.

Every controller implements the same `Controller` contract. A baseline only uses what its
real-world counterpart could use; all baselines declare `needs_headroom: false`, so the runner
skips the thermal headroom computation for them.

| `name` | sees | ignores |
|---|---|---|
| `no_control` | nothing | everything |
| `reserve_only` | current supply and battery state | future supply, price, peak shaving |
| `reserve_flex` | current supply, battery, thermal state, delayed meter, connected requests and clock | forecast, future outages and unconnected sessions |
| `fixed_threshold` | measured DT kVA, endpoint online flags, static load metadata | forecast, thermal model/headroom, fairness, per-load power or energy state |
| `tariff_dr` | clock, tariff signal, supply schedule, endpoint reachability | every power/temperature measurement, forecast, headroom, EV energy state |
| `battery_only` | measured DT kVA, battery SoC and static limits | every load, forecast, headroom, fairness |
| `dt_guardian` | forecast quantiles, thermal state/headroom, plant state | nothing by design |
| `oracle` | DT Guardian plus the oracle forecaster | nothing (upper bound) |

`fixed_threshold` defers EVs most-deadline-slack first, then curtails opt-in AC circuits, with the
same tier rules and continuous/daily limits as DT Guardian. It estimates each action's relief from
the nameplate rating because it has no per-load feedback, so one 15-minute step can over- or
under-shoot. `tariff_dr` charges EVs only in the solar window or an off-peak ToD band and moves
pumps to 05:00-10:00 within their daily run-hours; it is not energy-aware and can miss an EV
departure requirement, which is one of the weaknesses being measured. `battery_only` peak-shaves
above 1.0 pu and holds an outage reserve; with `bess_kwh: 0` it is a no-op.

Run a baseline on the hot-evening scenario (synthetic loads, no forecast dependence):

```
make sim SCENARIO=baselines_fixed_threshold
make sim SCENARIO=baselines_tariff_dr
make sim SCENARIO=baselines_battery_only
```

or `python -m dtg.simulator.run scenarios/baselines_fixed_threshold.yaml --out /tmp/run`.

`scenarios/baselines_oracle.yaml` is the reference upper bound, not a deployable policy. Its
`controller: oracle` is an alias that refuses to run unless `forecaster: oracle` is set too; the
scenario also sets `ambient_forecast: {bias_c: 0, sd_c: 0}` so the thermal checks see the true
future ambient. The name describes the forecast, not a controller trick. `dt_guardian` plus
`forecaster: oracle` is the same policy; the `oracle` alias additionally asserts the pairing so a
misconfigured run cannot be labelled perfect foresight. It re-solves at every step and is much
slower than the other baseline scenarios; use it for the reference row, not for smoke tests.

### Ablations

The two DT Guardian ablations use the scenario `controller.params`; no config leaves are needed:

```yaml
controller:
  name: dt_guardian
  params:
    use_quantile: 0.5   # risk-neutral: plan on P50 and build headroom on P50
```

```yaml
controller:
  name: dt_guardian
  params:
    fairness_weight: 0.0   # overrides dispatch.weights.fairness for this run
```

Both are validated against the physical config: unknown params raise, `use_quantile` must be one
of 0.1/0.5/0.9, `fairness_weight` must be finite and non-negative, and every
`dispatch.weights.*` leaf must be non-negative. The run manifest records `controller_params` and
`headroom_quantile` so an ablation run is identifiable from its outputs alone.

## Cases

- `approaching_0p85`: Calibrated `approaching` (`0.80–0.90 pu`) DT-REF baseline using the measured-level `household_scale` (`0.45`, `config/calibration_record.yaml`) on 1 hottest contiguous day (`176.4 kVA` / `0.882 pu` peak `no_control` -> `150.4 kVA` / `0.752 pu` `dt_guardian`).

- `baselines_battery_only`: Hot evening, 100 kWh battery-only peak shave; no load control.

- `baselines_fixed_threshold`: Hot evening, fixed 1.0 pu measurement threshold; no forecast or
  thermal model.

- `baselines_oracle`: Hot evening, DT Guardian with perfect foresight (upper bound).

- `baselines_tariff_dr`: Hot evening, solar/off-peak EV charging and pumps in 05:00-10:00.

- `comms_failure`: Endpoint faults: offline loads remain BAU.

- `forecast_miss_4C`: Ambient forecast 4 C too cool: forecast safety sensitivity.

- `heatwave_2024`: Longest heatwave: accumulated thermal stress.

- `heatwave_alert_2024`: The 2024 Lucknow heatwave window (28–31 May 2024, four complete days
  from the committed ERA5 record) with manual red heat-alert days. DT Guardian, 100 kWh
  critical-bus battery, seeded outages enabled, and a 3 kW community cooling centre on alert
  days. Dates follow the Lucknow City Heat Action Plan 2025 May thresholds; this is a manual
  scenario input, not an archived IMD bulletin.

- `heatwave_alert_2024_noalert`: the twin of `heatwave_alert_2024` with `heat_alert` omitted
  (and therefore no cooling centre). Same days, seed, controller, forecaster, battery and
  event schedule; the only intended difference is the alert input. `make heat-resilience`
  runs the pair and writes `results/heat_resilience.{md,csv}` plus a manifest.

- `heatwave_onset_lag_2024`: P0 E4. 7–9 June 2024 (Lucknow ERA5, first days of the longest 2024 run at or above 42 C), DT Guardian with persistence, 100 kWh critical-bus battery and seeded outages. The heat alert covers onset day 2 onward (IMD two-day declaration; `forecasting.heatwave_declaration_lag_days`). Dates derived from data; `docs/p0-scenarios.md`.

- `heatwave_onset_nolag_2024`: P0 E4 counterfactual. Same as the lag case, with the alert from onset day 1.

- `heatwave_onset_lag_2024_gbm`: P0 E4 forecast-value variant: the lag case with the production quantile-GBM forecaster.

- `heatwave_onset_lag_2024_oracle`: P0 E4 forecast-value variant: the lag case with the oracle forecaster (upper bound).

- `high_ac`: Pre-#94 high-AC mix (38.1 % of households, all low-income households with a cooler) at the
  #94 household level: appliance-share sensitivity, about 327 kVA against 245 kVA for the BEE mix.

- `hot_evening`: Three design-hot days: evening ramp without control.

- `outage_sampled`: Three design-hot days with no forced outage schedule: outages are drawn from the configured rate, start-hour weights and lognormal duration (ranged), with a 100 kWh critical-bus battery. The Monte Carlo harness (#115) samples the outage ranges here; the fixed `outage_*` cases do not.

- `hot_evening_bess_busbar`: 100 kWh battery on the LV busbar under `battery_only` peak shaving on the hottest three days.

- `high_pv_60pct`: 120 kWp rooftop PV (60 % of the 200 kVA rating) on the hottest three consecutive days under `dt_guardian`, no faults. Reports reverse flow, the feeder voltage proxy and binding constraints (#96).

- `high_pv_100pct`: 200 kWp rooftop PV (100 % of the rating, the UPERC aggregate limit) on the same days under `dt_guardian`.

- `high_pv_60pct_bess_busbar`, `high_pv_100pct_bess_busbar`: the two PV cases with a 100 kWh LV-busbar battery (`bess_topology: lv_busbar`), which can absorb midday PV.

The PV cases set `overrides: {pv.aggregate_kwp: ...}`; the feeder split of PV is `pv.feeder_split_f1_pct` / `_f3_pct` (50 / 50 on F1 and F3). PV is never curtailed in v1 (no control lever), so `pv_curtailed_kwh` is 0 by construction. The LV feeder voltages are a simplified proxy from `network.voltage` (`src/dtg/simulator/network.py`), not a power-flow solution (OpenDSS, #47). A one-day `dt_guardian` run takes about 25 s here (three-day runs were not timed). The PV cases go to Kaggle, not `make test`.

- `legacy_dt`: IEC example: hotter asset sensitivity.

- `legacy_esmi`: Stochastic outages on the unscaled ESMI urban profile (#95): 54.1 min/day of raw 0 V
  time (including monitoring-downtime blocks) against 36 min/day for the FY2024-25 anchor. Stress case,
  not a current estimate; same seed as the other scenarios.

- `lightly_loaded`: DT-LIGHT: limited thermal value expected.

- `noisy_meter`: Noisy/missing meter: hold last good measurement.

- `outage_2h`: Two-hour daily outage: battery protects critical bus.

- `outage_2h_nobess`: Two-hour outage without battery: critical demand unserved.

- `outage_2h_busbar`: Two-hour daily outage with a 100 kWh LV-busbar battery under `battery_only`; outage behaviour matches `outage_2h`.

- `outage_4h`: Four-hour outage: reserve exhaustion sensitivity.
- `outage_6h_30kwh_busbar`: Six-hour daily outage (22:00-04:00, as two windows) with a 30 kWh, 15 kW LV-busbar battery. Stress case where the battery cannot cover the outage (about 48 kWh critical energy against about 24 kWh usable), so reserve management decides essential EENS. The evidence memo's UP 2016-19 figure of 37 % of outages above 3 h is not reproduced by the 2014-15 detection (16.1 % rural; `docs/data-esmi.md`), so this window is a stress case, not a calibrated duration.

- `outage_rural_esmi`: Stochastic outages on the scaled ESMI rural profile (#95): 84 min/day anchored
  to the FY2024-25 rural supply of 22.6 h/day, with the fitted Gram Panchayat shape.

- `overloaded_1p5`: Bisection-calibrated 1.5 pu mean design-hot peak.

- `participation_20`: 20% opt-in across classes: control availability sensitivity.

- `participation_40`: 40% opt-in across classes: control availability sensitivity.

- `participation_60`: 60% opt-in across classes: control availability sensitivity.

- `repeated_curtail_5d`: P0 E7. Five days, 7–11 June 2024 (real weather), with the `overloaded_1p5` household scale and no battery, so DT Guardian curtails opted-in AC on several days. Run with `dt_guardian`, `dtg_no_fairness` and `rotation`. Fairness is reported on curtailed minutes per circuit, with the curtailed kWh alongside (`docs/p0-scenarios.md`).

- `smoke`: One synthetic day: schema and plumbing smoke test.

`overloaded_1p5` scale is generated by `scripts/calibrate_overload.py`,
30 bisections targeting a 300 kVA mean daily peak on these three design-hot days. It is re-bisected
whenever the base load model changes; #94 re-ran it after the household shape and appliance shares
changed.

`quantile_gbm` fits pooled direct quantile models on synthetic histories strictly
before the scenario start (minimum ten days); CQR uses a held-out chronological
calibration tail. `hot_evening_gbm` exercises this path. Forecast evaluation and its
plot are generated by `scripts/eval_forecast.py`. Its holdout is separate from the
runner's per-scenario training. PV forecasts are idealised; EV bookings are known.

### Contiguous EV evaluation
`{pick: hottest_contiguous, n: 3}` selects complete consecutive days by highest
mean daily maximum temperature, breaking ties by earliest date. It never bridges
missing samples or the gap between summers. `hot_evening` and its headline
sensitivities now use this selection; `hot_days_disjoint` preserves the original
seeded design-hot sample. All six headline scenarios are contiguous and must have
positive eligible EV session counts. The overloaded scenario retains the original
household scale calibrated on disjoint design-hot days; 1.5 pu describes that
reference calibration, not an enforced peak of the new window.
