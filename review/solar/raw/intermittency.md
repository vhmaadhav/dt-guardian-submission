# Renewable Intermittency Evaluation (SYNTHETIC)

> **SYNTHETIC SCENARIOS.** Neighbourhood loads, outage windows, BESS sizing, and the monsoon
> `pv.derate=0.4` attenuation proxy are synthetic. Weather/irradiance traces are real Open-Meteo
> ERA5 reanalysis for Lucknow (`data/weather/lucknow_summer.csv`): `2024-05-07` (sharp afternoon
> cloud ramp) and `2024-06-29` (lowest-solar overcast day in archive).

## Causal & Simulator Notes

- **Outage causality:** `hide_future_outages=True` for all controllers
  in this sweep (no future outage foresight).
- **Residual lookahead caveat:** `ScenarioRun` passes `horizon(self.pv, fi)` as `signals.pv_fc_kw`
  and `ambient_fc` as `ambient_fc_c`; `persistence` forecaster reads the extended BAU series with
  cold-start convention. Rule-based `reserve_only`, `reserve_flex`, and `tariff_dr` ignore future
  PV forecasts and thermal headroom; `dt_guardian` consumes them.
- **Composite policy:** `reserve_tariff` combines `tariff_dr` with `ReserveOnly` BESS charging,
  matching `src/dtg/experiments/reserve_study.py`.
- **Losses metric:** `losses_kwh` is DT copper load loss verbatim from `metrics.losses()`
  (`P_LL,rated * sum(K^2) * 0.25 h`); no-load core loss cancels across controllers and LV feeder
  line losses are excluded.
- **Simulator limitations:** `config/assumptions.yaml` has no synthetic cloud-ramp or monsoon
  irradiance override (`days.synthetic` tiles a clear-sky reference), so real ERA5 dates are used.
  Baseline `DT-REF` EV yard (20 vehicles) is retained unchanged for schema parity.

- **Git SHA:** `ddc757384c6f742aa8f5d1c6dadbaf25e2c5cc57` (`git_dirty=False`)

## Results

| scenario | controller | outage_min | pv_total_kwh | essential_eens_kwh | peak_pu | max_hot_spot_c | losses_kwh | pv_self_consumption_kwh | renewable_aligned_kwh | pump_shortfall_h | tod_energy_cost_inr | solver_status_counts | hide_future_outages |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| re_cloud_ramp | no_control | 240 | 825.6 | 9.19 | 1.129 | 73.5 | 14.89 | 814.8 | 863.6 | 7.00 | 12013.5 | `{"optimal": 96}` | True |
| re_cloud_ramp | battery_only | 240 | 825.6 | 7.77 | 1.129 | 73.5 | 14.91 | 814.8 | 863.6 | 7.00 | 12022.2 | `{"optimal": 96}` | True |
| re_cloud_ramp | reserve_only | 240 | 825.6 | 7.77 | 1.197 | 75.0 | 15.40 | 814.8 | 863.6 | 7.00 | 12225.9 | `{"no_supply": 16, "rule_based": 80}` | True |
| re_cloud_ramp | reserve_tariff | 240 | 825.6 | 7.77 | 1.115 | 72.8 | 15.33 | 815.2 | 895.0 | 0.00 | 12370.2 | `{"optimal": 96}` | True |
| re_cloud_ramp | reserve_flex | 240 | 825.6 | 7.77 | 1.144 | 73.2 | 15.24 | 825.6 | 964.5 | 0.00 | 12438.3 | `{"no_supply": 16, "rule_based": 80}` | True |
| re_cloud_ramp | dt_guardian | 240 | 825.6 | 9.19 | 0.999 | 72.0 | 14.26 | 815.2 | 906.1 | 0.00 | 11934.6 | `{"no_supply": 16, "optimal": 80}` | True |
| re_monsoon_low_solar | no_control | 240 | 49.6 | 20.60 | 1.051 | 70.9 | 18.26 | 49.6 | 85.2 | 5.00 | 16049.0 | `{"optimal": 96}` | True |
| re_monsoon_low_solar | battery_only | 240 | 49.6 | 7.78 | 1.051 | 70.9 | 18.44 | 49.6 | 85.2 | 5.00 | 16127.6 | `{"optimal": 96}` | True |
| re_monsoon_low_solar | reserve_only | 240 | 49.6 | 0.00 | 1.119 | 74.2 | 18.87 | 49.6 | 85.2 | 5.00 | 16323.5 | `{"no_supply": 16, "rule_based": 80}` | True |
| re_monsoon_low_solar | reserve_tariff | 240 | 49.6 | 0.00 | 1.048 | 71.7 | 19.30 | 49.6 | 116.1 | 0.00 | 16534.9 | `{"optimal": 96}` | True |
| re_monsoon_low_solar | reserve_flex | 240 | 49.6 | 0.00 | 1.060 | 71.7 | 19.47 | 49.6 | 175.3 | 0.00 | 16620.9 | `{"no_supply": 16, "rule_based": 80}` | True |
| re_monsoon_low_solar | dt_guardian | 240 | 49.6 | 20.60 | 0.927 | 69.4 | 18.42 | 49.6 | 119.8 | 0.00 | 16136.5 | `{"no_supply": 16, "optimal": 80}` | True |
