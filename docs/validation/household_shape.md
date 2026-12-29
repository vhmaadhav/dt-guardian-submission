# Household shape check: measured eMARC vs synthetic generator (#94)

**MEASURED** rows are Prayas eMARC household measurements (Uttar Pradesh cohorts, 2018-2019). **SYNTHETIC** rows are `dtg.simulator.loads.generate_loads` output and are model output, not field data.

## Sources

- Prayas, Energy Group, 2021, "Processed data", https://doi.org/10.7910/DVN/YJ5SP1, Harvard Dataverse, V1, CC0 1.0, accessed 2026-10-21. 139 whole-house (mainline) deployments; Uttar Pradesh cohorts: Gonda (17 households in summer) and Kanpur rural (19).
- CLASP and Bureau of Energy Efficiency (BEE), *Residential Energy Consumption Patterns and Appliance Ownership in India: Insights from a 2024 Household Survey*, 2025/26, n = 4,321, https://www.clasp.ngo/research/all/residential-appliance-energy-consumption-survey-india/, accessed 2026-10-21 (Composite climate zone: AC 14.0 %, air cooler 19 %).
- Open-Meteo historical weather API (ERA5 reanalysis, CC BY 4.0), accessed 2026-10-21, for the night temperatures behind the cooling-threshold check.
- Design-hot summer days: committed Lucknow reanalysis weather. Winter ambient is **synthetic** (half-cosine 9-24 °C, 3 days), because the repository has no winter weather record.

## Headline comparison

| Quantity | Measured eMARC | Synthetic generator | Ratio |
|---|---:|---:|---:|
| Household night mean (21:00-05:00), summer, kW/HH | 0.268 | 0.439 | 1.64 |
| Household evening mean (19:00-23:00), summer, kW/HH | 0.266 | 0.430 | 1.62 |
| Household peak, summer, kW/HH | 0.288 (23:00) | 0.506 (22:45) | 1.75 |
| Household night mean, winter, kW/HH | 0.142 | 0.380 | 2.68 |
| Summer/winter night uplift | 1.89 | 1.16 | - |
| Normalised summer shape RMSE (96 blocks) | - | 0.100 | - |

The synthetic level is higher than the measured Uttar Pradesh level. eMARC UP households are rural and Prayas notes in its review of the data that their load pattern is affected by power cuts, so the measured level is a lower bound for a peri-urban feeder. The DT-REF calibration to the 245 kVA scenario target in `config/calibration_record.yaml` implies a household level about 1.6 times the measured UP night mean; the record also reports the design-hot peak at the measured level (178 kVA, 0.89 pu). Whether to keep the scenario stress target is a team decision recorded in `docs/decisions.md`.

## Air-conditioner and cooler assumptions

- AC ownership 14 % of all households (44 of 315), BEE/CLASP Composite climate zone.
- Cooler ownership 19 % of low-income households (37), BEE/CLASP Composite climate zone.
- Measured Pune-city AC uplift at night: 0.219 kW/HH over non-AC households; at 21:00: 0.133 kW/HH. The generator's AC unit rating (1.5 kW) is a nameplate value and its cooling load is not calibrated to this uplift, so an AC-heavy mix overstates measured cooling demand.
- `scenarios/high_ac.yaml` keeps the pre-#94 mix (38.1 % AC, all low-income households with a cooler) as a sensitivity. Its design-hot mean peak is 320 kVA at the #94 household level, against 245 kVA for the BEE mix.

## Cooling-threshold check

Single-kink fit of Pune-city AC household night load against ERA5 night-mean temperature: the load starts rising above **21.9 °C** night mean (slope 0.108 kW/K/HH, RMSE 0.098 kW, 711 days).

| Night mean temperature | Mean night load, kW/HH |
|---|---:|
| <18 °C | 0.181 |
| 18-22 °C | 0.192 |
| 22-24 °C | 0.286 |
| 24-26 °C | 0.543 |
| >26 °C | 0.591 |

The config keeps the single ambient threshold at 26 °C, inside the observed 22-28 °C transition band. The review prior of about 28 °C is not reproduced by the processed files with this definition (night-mean outdoor temperature), and the generator has one threshold for all hours, not a separate night one.

## Limitations

- eMARC Uttar Pradesh households are rural and power-cut-affected; the reference neighbourhood is peri-urban. The measured level is a lower bound, not a local measurement.
- The generator has a single annual diurnal shape and no winter base profile: the winter panel uses synthetic weather and only checks the level response, not a weather-driven winter shape.
- Households without an AC or cooler carry the base shape only; fans are implicitly inside the fitted base shape, so a fan-only household is not separately modelled.
- The AC unit rating is a nameplate placeholder; only the ownership shares come from the survey.
- The fitted base shape is fitted to the measured *total* summer household load, which already contains the measured cooling and fan use; the generator then adds its own modelled cooling on top. That double counting is why the synthetic night/day contrast is deeper than the measured one (normalised RMSE above). The level is set by the 245 kVA calibration, so the absolute comparison is not affected by it.

![Measured vs synthetic household shape](fig/household_shape.png)

Regenerate with `python scripts/compare_household_shape.py` (or `make compare-loads`).
