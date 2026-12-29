# Reserve dispatch under unannounced outages

Synthetic loads and interruptions on Lucknow reanalysis weather. All results are simulations.

**224 runs across 56 matched worlds.** In 36 of the 36 worlds with interruptions, reserve_flex achieved the minimum possible critical energy shortfall under the battery model. The bound ignores network constraints.

In a separate [replay of the archived draws](replay.csv), simple maximum recharge and archived DT Guardian both attained that bound in **40/40** cases. The fixed outage schedule establishes the value of reserve management. It cannot isolate the value of optimization.

## Named scenarios

The tariff comparator combines the existing tariff rules with the same maximum recharge policy. Future supply is hidden from all four policies. The original optimizer is outside this grid.

| World | Policy | Critical shortfall (kWh) | Peak (kVA) | Hot spot (°C) | Over limit (min) | EVs served (%) | Pump shortfall (h) |
|---|---|---:|---:|---:|---:|---:|---:|
| legacy_dt | battery_only | 0.00 | 257.47 | 125.34 | 360 | 100.0 | 0.00 |
| legacy_dt | reserve_only | 0.00 | 257.47 | 125.34 | 360 | 100.0 | 0.00 |
| legacy_dt | reserve_tariff | 0.00 | 236.29 | 117.65 | 0 | 100.0 | 0.00 |
| legacy_dt | reserve_flex | 0.00 | 226.21 | 114.74 | 0 | 100.0 | 0.00 |
| hot_evening | battery_only | 0.00 | 257.47 | 101.47 | 0 | 100.0 | 0.00 |
| hot_evening | reserve_only | 0.00 | 257.47 | 101.47 | 0 | 100.0 | 0.00 |
| hot_evening | reserve_tariff | 0.00 | 236.29 | 95.39 | 0 | 100.0 | 0.00 |
| hot_evening | reserve_flex | 0.00 | 226.21 | 92.97 | 0 | 100.0 | 0.00 |
| overloaded_1p5 | battery_only | 0.00 | 309.70 | 123.29 | 210 | 100.0 | 0.00 |
| overloaded_1p5 | reserve_only | 0.00 | 309.70 | 123.29 | 210 | 100.0 | 0.00 |
| overloaded_1p5 | reserve_tariff | 0.00 | 288.52 | 115.78 | 0 | 100.0 | 0.00 |
| overloaded_1p5 | reserve_flex | 0.00 | 278.44 | 114.09 | 0 | 100.0 | 0.00 |
| outage_6h_30kwh_busbar | battery_only | 86.47 | 249.94 | 99.02 | 0 | 50.0 | 0.00 |
| outage_6h_30kwh_busbar | reserve_only | 56.67 | 257.47 | 101.44 | 0 | 50.0 | 0.00 |
| outage_6h_30kwh_busbar | reserve_tariff | 56.67 | 236.29 | 95.35 | 0 | 82.5 | 0.00 |
| outage_6h_30kwh_busbar | reserve_flex | 56.67 | 244.66 | 97.50 | 0 | 82.5 | 0.00 |
| heatwave_alert_2024 | battery_only | 0.00 | 247.30 | 99.81 | 0 | 100.0 | 0.00 |
| heatwave_alert_2024 | reserve_only | 0.00 | 257.08 | 102.47 | 0 | 100.0 | 0.00 |
| heatwave_alert_2024 | reserve_tariff | 0.00 | 236.70 | 96.36 | 0 | 100.0 | 0.00 |
| heatwave_alert_2024 | reserve_flex | 0.00 | 245.33 | 98.70 | 0 | 100.0 | 0.00 |
| high_pv_100pct_bess_busbar | battery_only | 0.00 | 232.09 | 97.14 | 0 | 100.0 | 0.00 |
| high_pv_100pct_bess_busbar | reserve_only | 0.00 | 257.47 | 99.88 | 0 | 100.0 | 0.00 |
| high_pv_100pct_bess_busbar | reserve_tariff | 0.00 | 236.29 | 93.74 | 0 | 100.0 | 0.00 |
| high_pv_100pct_bess_busbar | reserve_flex | 0.00 | 226.21 | 91.26 | 0 | 100.0 | 0.00 |
| noisy_meter_contiguous | battery_only | 0.00 | 257.47 | 101.47 | 0 | 100.0 | 0.00 |
| noisy_meter_contiguous | reserve_only | 0.00 | 257.47 | 101.47 | 0 | 100.0 | 0.00 |
| noisy_meter_contiguous | reserve_tariff | 0.00 | 236.29 | 95.39 | 0 | 100.0 | 0.00 |
| noisy_meter_contiguous | reserve_flex | 0.00 | 233.23 | 96.52 | 0 | 100.0 | 0.00 |
| comms_failure_contiguous | battery_only | 0.00 | 257.47 | 101.47 | 0 | 100.0 | 0.00 |
| comms_failure_contiguous | reserve_only | 0.00 | 257.47 | 101.47 | 0 | 100.0 | 0.00 |
| comms_failure_contiguous | reserve_tariff | 0.00 | 240.45 | 96.36 | 0 | 100.0 | 4.25 |
| comms_failure_contiguous | reserve_flex | 0.00 | 231.63 | 94.49 | 0 | 100.0 | 0.00 |

Over-limit minutes count any hot-spot, oil or current threshold exceedance at step ends. EV completion includes fully observed sessions only. The [per-run data](samples.csv) also give truncated EV delivery, final battery energy, tariffs, PV use, voltage proxy and pump excess.

Across all worlds, reserve_flex missed pump service in 0 cases. Offline pumps can resume their original schedule. Extra pumping in the communications failure case was 1.00 pump-hours.

## Paired differences across new seeds

Each row compares the same twelve worlds within one family. Values are reserve_flex minus the comparator. Negative values mean less shortfall or lower peak. Intervals are descriptive 95% percentile bootstrap intervals for the paired mean using 10,000 resamples. They do not estimate field risk. The [complete table](paired.csv) includes extrema and ties.

| Family | Comparator | Measure | Mean [95% interval] | Lower / equal / higher |
|---|---|---|---:|---:|
| legacy | battery_only | Critical shortfall (kWh) | +0.00 [+0.00, +0.00] | 0 / 12 / 0 |
| legacy | reserve_tariff | Peak (kVA) | -8.16 [-9.52, -6.95] | 12 / 0 / 0 |
| legacy | reserve_tariff | EV shortfall (kWh) | +0.36 [+0.07, +0.71] | 0 / 7 / 5 |
| legacy | reserve_tariff | Pump shortfall (h) | +0.00 [+0.00, +0.00] | 0 / 12 / 0 |
| sampled | battery_only | Critical shortfall (kWh) | -0.72 [-2.16, +0.00] | 1 / 11 / 0 |
| sampled | reserve_tariff | Peak (kVA) | +1.98 [-1.65, +5.12] | 4 / 0 / 8 |
| sampled | reserve_tariff | EV shortfall (kWh) | +0.00 [+0.00, +0.00] | 0 / 12 / 0 |
| sampled | reserve_tariff | Pump shortfall (h) | +0.00 [+0.00, +0.00] | 0 / 12 / 0 |
| long | battery_only | Critical shortfall (kWh) | -12.41 [-19.34, -5.92] | 8 / 4 / 0 |
| long | reserve_tariff | Peak (kVA) | +7.95 [+6.27, +9.87] | 0 / 0 / 12 |
| long | reserve_tariff | EV shortfall (kWh) | -32.97 [-47.27, -18.76] | 10 / 2 / 0 |
| long | reserve_tariff | Pump shortfall (h) | -17.17 [-22.42, -12.50] | 12 / 0 / 0 |
| clustered | battery_only | Critical shortfall (kWh) | -28.76 [-34.96, -21.64] | 12 / 0 / 0 |
| clustered | reserve_tariff | Peak (kVA) | +7.20 [+5.79, +8.81] | 0 / 0 / 12 |
| clustered | reserve_tariff | EV shortfall (kWh) | -30.69 [-40.66, -20.32] | 11 / 1 / 0 |
| clustered | reserve_tariff | Pump shortfall (h) | -19.17 [-23.08, -15.33] | 12 / 0 / 0 |

## Which legacy overloads can shifting alone prevent?

The bound removes all EV and pump demand for three days, dropping their service requirements. The other loads, PV, starting temperature, weather and asset stay fixed. A bound above 120 °C rules out compliance using only those two load classes. A lower bound below 120 °C does not prove a feasible schedule exists.

| Legacy world | Relaxed peak (°C) | Local controller (°C) | EV shortfall (kWh) |
|---|---:|---:|---:|
| legacy_dt | 113.94 | 114.74 | 0.00 |
| legacy_00 | 110.51 | 112.13 | 0.00 |
| legacy_01 | 122.88 | 123.42 | 0.71 |
| legacy_02 | 116.38 | 116.94 | 0.00 |
| legacy_03 | 111.38 | 112.92 | 0.00 |
| legacy_04 | 123.33 | 123.78 | 0.01 |
| legacy_05 | 126.33 | 126.79 | 0.97 |
| legacy_06 | 128.03 | 128.46 | 0.81 |
| legacy_07 | 105.18 | 109.78 | 0.00 |
| legacy_08 | 125.27 | 125.77 | 1.83 |
| legacy_09 | 114.09 | 114.78 | 0.00 |
| legacy_10 | 109.25 | 111.82 | 0.00 |
| legacy_11 | 119.37 | 120.04 | 0.00 |

Among the twelve new legacy cases, 6 exceeded the hot-spot limit. In 5 cases even zero EV and pump consumption exceeded it. Other interventions, including opt-in cooling control, are outside this bound.

See the [method and reproduction commands](../../docs/reserve-dispatch.md) and [explicit scenarios](worlds.json). Regenerate this page with `python -m dtg.experiments.reserve_report`.
