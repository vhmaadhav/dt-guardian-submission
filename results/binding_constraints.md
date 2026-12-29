# Binding-constraint summary (generated)

**SYNTHETIC loads**, driven by committed Lucknow reanalysis weather. Not field measurements.
Voltage labels (`voltage_high`, `voltage_low`) use the simplified lumped LV feeder proxy
(`src/dtg/simulator/network.py`), not an OpenDSS power-flow solution.

## Mean constraint share by controller

| Controller | Scenarios | Dominant | Active % | Thermal % | Ageing % | Reverse flow % | Voltage high % | Voltage low % | None % |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| no_control | 10 | ageing | 16.6% | 0.0% | 16.6% | 0.0% | 0.0% | 0.0% | 83.4% |
| fixed_threshold | 10 | ageing | 14.8% | 0.0% | 14.8% | 0.0% | 0.0% | 0.0% | 85.2% |
| tariff_dr | 10 | ageing | 13.3% | 0.0% | 13.3% | 0.0% | 0.0% | 0.0% | 86.7% |
| battery_only | 10 | ageing | 16.3% | 0.0% | 16.2% | 0.0% | 0.0% | 0.1% | 83.7% |
| dt_guardian | 10 | ageing | 16.5% | 0.0% | 16.5% | 0.0% | 0.0% | 0.0% | 83.5% |
| oracle | 10 | ageing | 10.9% | 0.0% | 10.9% | 0.0% | 0.0% | 0.0% | 89.1% |
| dtg_no_uncertainty | 10 | ageing | 13.8% | 0.0% | 13.8% | 0.0% | 0.0% | 0.0% | 86.2% |
| dtg_no_fairness | 10 | ageing | 16.6% | 0.0% | 16.6% | 0.0% | 0.0% | 0.0% | 83.4% |
| stochastic_mpc | 10 | ageing | 13.3% | 0.0% | 13.3% | 0.0% | 0.0% | 0.0% | 86.7% |

## Per-scenario detail

| Scenario | Controller | Dominant | Active % | Thermal % | Ageing % | Reverse flow % | Voltage high % | Voltage low % | None % |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| hot_evening | no_control | ageing | 14.2% | 0.0% | 14.2% | 0.0% | 0.0% | 0.0% | 85.8% |
| hot_evening | fixed_threshold | ageing | 10.8% | 0.0% | 10.8% | 0.0% | 0.0% | 0.0% | 89.2% |
| hot_evening | tariff_dr | ageing | 6.6% | 0.0% | 6.6% | 0.0% | 0.0% | 0.0% | 93.4% |
| hot_evening | battery_only | ageing | 14.2% | 0.0% | 14.2% | 0.0% | 0.0% | 0.0% | 85.8% |
| hot_evening | dt_guardian | ageing | 2.4% | 0.0% | 2.4% | 0.0% | 0.0% | 0.0% | 97.6% |
| hot_evening | oracle | ageing | 4.5% | 0.0% | 4.5% | 0.0% | 0.0% | 0.0% | 95.5% |
| hot_evening | dtg_no_uncertainty | ageing | 0.3% | 0.0% | 0.3% | 0.0% | 0.0% | 0.0% | 99.7% |
| hot_evening | dtg_no_fairness | ageing | 2.4% | 0.0% | 2.4% | 0.0% | 0.0% | 0.0% | 97.6% |
| hot_evening | stochastic_mpc | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| heatwave_2024 | no_control | ageing | 14.0% | 0.0% | 14.0% | 0.0% | 0.0% | 0.0% | 86.0% |
| heatwave_2024 | fixed_threshold | ageing | 10.4% | 0.0% | 10.4% | 0.0% | 0.0% | 0.0% | 89.6% |
| heatwave_2024 | tariff_dr | ageing | 7.4% | 0.0% | 7.4% | 0.0% | 0.0% | 0.0% | 92.6% |
| heatwave_2024 | battery_only | ageing | 14.0% | 0.0% | 14.0% | 0.0% | 0.0% | 0.0% | 86.0% |
| heatwave_2024 | dt_guardian | ageing | 6.5% | 0.0% | 6.5% | 0.0% | 0.0% | 0.0% | 93.5% |
| heatwave_2024 | oracle | ageing | 4.5% | 0.0% | 4.5% | 0.0% | 0.0% | 0.0% | 95.5% |
| heatwave_2024 | dtg_no_uncertainty | ageing | 1.8% | 0.0% | 1.8% | 0.0% | 0.0% | 0.0% | 98.2% |
| heatwave_2024 | dtg_no_fairness | ageing | 6.5% | 0.0% | 6.5% | 0.0% | 0.0% | 0.0% | 93.5% |
| heatwave_2024 | stochastic_mpc | ageing | 1.4% | 0.0% | 1.4% | 0.0% | 0.0% | 0.0% | 98.6% |
| outage_2h | no_control | ageing | 8.7% | 0.0% | 8.7% | 0.0% | 0.0% | 0.0% | 91.3% |
| outage_2h | fixed_threshold | ageing | 7.3% | 0.0% | 7.3% | 0.0% | 0.0% | 0.0% | 92.7% |
| outage_2h | tariff_dr | ageing | 4.9% | 0.0% | 4.9% | 0.0% | 0.0% | 0.0% | 95.1% |
| outage_2h | battery_only | ageing | 8.7% | 0.0% | 8.0% | 0.0% | 0.0% | 0.7% | 91.3% |
| outage_2h | dt_guardian | ageing | 1.4% | 0.0% | 1.4% | 0.0% | 0.0% | 0.0% | 98.6% |
| outage_2h | oracle | ageing | 2.1% | 0.0% | 2.1% | 0.0% | 0.0% | 0.0% | 97.9% |
| outage_2h | dtg_no_uncertainty | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| outage_2h | dtg_no_fairness | ageing | 1.4% | 0.0% | 1.4% | 0.0% | 0.0% | 0.0% | 98.6% |
| outage_2h | stochastic_mpc | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| legacy_dt | no_control | ageing | 47.2% | 0.0% | 47.2% | 0.0% | 0.0% | 0.0% | 52.8% |
| legacy_dt | fixed_threshold | ageing | 49.3% | 0.0% | 49.3% | 0.0% | 0.0% | 0.0% | 50.7% |
| legacy_dt | tariff_dr | ageing | 52.8% | 0.0% | 52.8% | 0.0% | 0.0% | 0.0% | 47.2% |
| legacy_dt | battery_only | ageing | 47.2% | 0.0% | 47.2% | 0.0% | 0.0% | 0.0% | 52.8% |
| legacy_dt | dt_guardian | ageing | 51.4% | 0.0% | 51.4% | 0.0% | 0.0% | 0.0% | 48.6% |
| legacy_dt | oracle | ageing | 49.3% | 0.0% | 49.3% | 0.0% | 0.0% | 0.0% | 50.7% |
| legacy_dt | dtg_no_uncertainty | ageing | 52.8% | 0.0% | 52.8% | 0.0% | 0.0% | 0.0% | 47.2% |
| legacy_dt | dtg_no_fairness | ageing | 52.4% | 0.0% | 52.4% | 0.0% | 0.0% | 0.0% | 47.6% |
| legacy_dt | stochastic_mpc | ageing | 50.3% | 0.0% | 50.3% | 0.0% | 0.0% | 0.0% | 49.7% |
| overloaded_1p5 | no_control | ageing | 39.9% | 0.0% | 39.9% | 0.0% | 0.0% | 0.0% | 60.1% |
| overloaded_1p5 | fixed_threshold | ageing | 36.8% | 0.0% | 36.8% | 0.0% | 0.0% | 0.0% | 63.2% |
| overloaded_1p5 | tariff_dr | ageing | 39.6% | 0.0% | 39.6% | 0.0% | 0.0% | 0.0% | 60.4% |
| overloaded_1p5 | battery_only | ageing | 39.9% | 0.0% | 39.9% | 0.0% | 0.0% | 0.0% | 60.1% |
| overloaded_1p5 | dt_guardian | ageing | 46.9% | 0.0% | 46.9% | 0.0% | 0.0% | 0.0% | 53.1% |
| overloaded_1p5 | oracle | ageing | 41.7% | 0.0% | 41.7% | 0.0% | 0.0% | 0.0% | 58.3% |
| overloaded_1p5 | dtg_no_uncertainty | ageing | 43.1% | 0.0% | 43.1% | 0.0% | 0.0% | 0.0% | 56.9% |
| overloaded_1p5 | dtg_no_fairness | ageing | 46.9% | 0.0% | 46.9% | 0.0% | 0.0% | 0.0% | 53.1% |
| overloaded_1p5 | stochastic_mpc | ageing | 42.4% | 0.0% | 42.4% | 0.0% | 0.0% | 0.0% | 57.6% |
| forecast_miss_4C | no_control | ageing | 14.2% | 0.0% | 14.2% | 0.0% | 0.0% | 0.0% | 85.8% |
| forecast_miss_4C | fixed_threshold | ageing | 10.8% | 0.0% | 10.8% | 0.0% | 0.0% | 0.0% | 89.2% |
| forecast_miss_4C | tariff_dr | ageing | 6.6% | 0.0% | 6.6% | 0.0% | 0.0% | 0.0% | 93.4% |
| forecast_miss_4C | battery_only | ageing | 14.2% | 0.0% | 14.2% | 0.0% | 0.0% | 0.0% | 85.8% |
| forecast_miss_4C | dt_guardian | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| forecast_miss_4C | oracle | ageing | 1.4% | 0.0% | 1.4% | 0.0% | 0.0% | 0.0% | 98.6% |
| forecast_miss_4C | dtg_no_uncertainty | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| forecast_miss_4C | dtg_no_fairness | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| forecast_miss_4C | stochastic_mpc | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| outage_4h | no_control | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| outage_4h | fixed_threshold | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| outage_4h | tariff_dr | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| outage_4h | battery_only | voltage_low | 0.7% | 0.0% | 0.0% | 0.0% | 0.0% | 0.7% | 99.3% |
| outage_4h | dt_guardian | ageing | 51.4% | 0.0% | 51.4% | 0.0% | 0.0% | 0.0% | 48.6% |
| outage_4h | oracle | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| outage_4h | dtg_no_uncertainty | ageing | 38.2% | 0.0% | 38.2% | 0.0% | 0.0% | 0.0% | 61.8% |
| outage_4h | dtg_no_fairness | ageing | 51.4% | 0.0% | 51.4% | 0.0% | 0.0% | 0.0% | 48.6% |
| outage_4h | stochastic_mpc | ageing | 38.2% | 0.0% | 38.2% | 0.0% | 0.0% | 0.0% | 61.8% |
| outage_2h_busbar | no_control | ageing | 8.7% | 0.0% | 8.7% | 0.0% | 0.0% | 0.0% | 91.3% |
| outage_2h_busbar | fixed_threshold | ageing | 7.3% | 0.0% | 7.3% | 0.0% | 0.0% | 0.0% | 92.7% |
| outage_2h_busbar | tariff_dr | ageing | 4.9% | 0.0% | 4.9% | 0.0% | 0.0% | 0.0% | 95.1% |
| outage_2h_busbar | battery_only | ageing | 7.6% | 0.0% | 7.6% | 0.0% | 0.0% | 0.0% | 92.4% |
| outage_2h_busbar | dt_guardian | ageing | 1.4% | 0.0% | 1.4% | 0.0% | 0.0% | 0.0% | 98.6% |
| outage_2h_busbar | oracle | ageing | 1.4% | 0.0% | 1.4% | 0.0% | 0.0% | 0.0% | 98.6% |
| outage_2h_busbar | dtg_no_uncertainty | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| outage_2h_busbar | dtg_no_fairness | ageing | 1.4% | 0.0% | 1.4% | 0.0% | 0.0% | 0.0% | 98.6% |
| outage_2h_busbar | stochastic_mpc | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| hot_evening_bess_busbar | no_control | ageing | 14.2% | 0.0% | 14.2% | 0.0% | 0.0% | 0.0% | 85.8% |
| hot_evening_bess_busbar | fixed_threshold | ageing | 10.8% | 0.0% | 10.8% | 0.0% | 0.0% | 0.0% | 89.2% |
| hot_evening_bess_busbar | tariff_dr | ageing | 6.6% | 0.0% | 6.6% | 0.0% | 0.0% | 0.0% | 93.4% |
| hot_evening_bess_busbar | battery_only | ageing | 11.5% | 0.0% | 11.5% | 0.0% | 0.0% | 0.0% | 88.5% |
| hot_evening_bess_busbar | dt_guardian | ageing | 1.0% | 0.0% | 1.0% | 0.0% | 0.0% | 0.0% | 99.0% |
| hot_evening_bess_busbar | oracle | ageing | 1.4% | 0.0% | 1.4% | 0.0% | 0.0% | 0.0% | 98.6% |
| hot_evening_bess_busbar | dtg_no_uncertainty | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| hot_evening_bess_busbar | dtg_no_fairness | ageing | 1.0% | 0.0% | 1.0% | 0.0% | 0.0% | 0.0% | 99.0% |
| hot_evening_bess_busbar | stochastic_mpc | none | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| outage_6h_30kwh_busbar | no_control | ageing | 4.9% | 0.0% | 4.9% | 0.0% | 0.0% | 0.0% | 95.1% |
| outage_6h_30kwh_busbar | fixed_threshold | ageing | 4.9% | 0.0% | 4.9% | 0.0% | 0.0% | 0.0% | 95.1% |
| outage_6h_30kwh_busbar | tariff_dr | ageing | 3.8% | 0.0% | 3.8% | 0.0% | 0.0% | 0.0% | 96.2% |
| outage_6h_30kwh_busbar | battery_only | ageing | 4.9% | 0.0% | 4.9% | 0.0% | 0.0% | 0.0% | 95.1% |
| outage_6h_30kwh_busbar | dt_guardian | ageing | 2.8% | 0.0% | 2.8% | 0.0% | 0.0% | 0.0% | 97.2% |
| outage_6h_30kwh_busbar | oracle | ageing | 2.4% | 0.0% | 2.4% | 0.0% | 0.0% | 0.0% | 97.6% |
| outage_6h_30kwh_busbar | dtg_no_uncertainty | ageing | 2.1% | 0.0% | 2.1% | 0.0% | 0.0% | 0.0% | 97.9% |
| outage_6h_30kwh_busbar | dtg_no_fairness | ageing | 2.8% | 0.0% | 2.8% | 0.0% | 0.0% | 0.0% | 97.2% |
| outage_6h_30kwh_busbar | stochastic_mpc | ageing | 0.7% | 0.0% | 0.7% | 0.0% | 0.0% | 0.0% | 99.3% |
