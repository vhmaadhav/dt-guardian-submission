# Assumptions register

Status: PROPOSED — needs sign-off by Maadhav and Sachin

Issue #12. Every simulator parameter lives in [`config/assumptions.yaml`](../config/assumptions.yaml).
This page explains the schema and shows the table generated from that file. Do not edit the table by hand.

## Schema

Sections are nested mappings. Every leaf parameter is a mapping with exactly five keys:

| Key | Meaning |
|---|---|
| `value` | The point value used by the simulator. Where only a range is given, the value is the range midpoint, a placeholder until calibration (#25). |
| `range` | `[lo, hi]` for Monte Carlo parameter uncertainty, or `null`. A numeric `value` must lie inside its `range`. Generators never sample from `range` (enforced by a test): a draw bound is its own leaf with a `value`, for example `ev_yard.charger_kw_lo` and `_hi`. |
| `unit` | Unit string, `"-"` if dimensionless. |
| `source` | Where the number comes from: a standard clause or table, a regulator order or spec with its page, `calibration variable — no validated source (evidence 2026-10-21)`, `scenario definition`, `calibration target (not an input)`, or `design choice`. |
| `tier` | Evidence tier: `A` (standard, regulator order or utility spec), `A-derived` (computed from A values, not a normative value), `B` (credible report), `C` (press), `none` (no validated source). Every leaf carries a tier. The table below opens with the count per tier. |
| `calibrated` | `false` until the parameter is tuned and the tuning is recorded below. |
| `note` | Optional sixth key. Explains a placeholder, for example `midpoint placeholder until calibration (#25)`. |

Sections: `transformer`, `neighbourhood`, `ev_yard`, `pumps`, `critical`, `pv`, `tariff`, `load_model`,
`thermal_criterion`, `thermal_profiles`, `dispatch`, `curtailment_limits`, `weather`, `events`, `bess`,
`economics`.

`economics` is the cost bill of materials for the buyer-side model (#67). Its leaves are cost inputs
only: point values are public tender/list/marketplace prices (2026 INR, pre-GST unless stated), and the
evidence, per-item arithmetic and exclusions are in [`docs/economics-inputs.md`](economics-inputs.md).
No tariff, benefit or savings leaf lives in that section (#68 consumes it).

## Rules

1. Only numbers from the S1 scope decisions and coordinator decisions are used. Placeholders carry a `note`.
2. Tier `none` marks values with no validated source. They are calibration variables or scenario definitions, and they
   carry widened ranges (at least ±50 % of the value, within physical bounds). Do not present them as sourced.
   The thermal asset profiles (`thermal_profiles`) have sources in the PSPCL 2025 specification and IS 2026-7 Table 5.
   The IEC 60076-7 Annex E example profile is a sensitivity case. The tariffs are from the UPERC FY2025-26 order (tier A),
   except the EV solar-hour discount, which is press-reported (tier C). Page references are in
   `docs/research/primary-extracts.md`.
3. `calibration target` entries are outcomes the simulator must reproduce. They are not inputs.
4. Nothing is marked `calibrated: true` until the tuning record below is filled in.

## Access from code

```python
from dtg.config import load_assumptions, value

cfg = load_assumptions()              # defaults to config/assumptions.yaml
value(cfg, "transformer.rating_kva")  # 200
```

## Regenerating the table

Edit `config/assumptions.yaml`, then run:

```bash
make assumptions          # rewrites the table below
```

`tests/test_config.py` fails if this table is out of date.

## Tuning record

The class kW values in `config/assumptions.yaml` (for example low-income 0.5 kW, middle-income base 0.6 kW)
are pre-diversity placeholders: each is the per-customer evening demand before diversity. The tuned
`neighbourhood.household_scale` acts as the diversity factor. It multiplies household base and cooling
load alike, so it also scales the per-unit AC and cooler ratings. Read the tuned value that way: 0.7173
means the diversified household load at the peak is about 72 % of the placeholder kW. Whether the
placeholders are high or the diversity is low is a decision for #25.

Since #94 the household shape, the summer level and the appliance ownership shares come from measured
sources: the Prayas eMARC processed data for the shape and the Uttar Pradesh summer/winter level, and the
CLASP/BEE 2024 household survey for AC and cooler ownership in the Composite climate zone. The loads
themselves remain synthetic.

Since #95 the outage profile comes from the Prayas ESMI minute-wise voltage data (2014-10-22 to
2015-12-31, 190 sites, tier B; `docs/data-esmi.md`). The four active `events.outage_*` leaves are the
urban (State Capital) start-hour and duration shape, with the Poisson rate set so the generator
reproduces the FY2024-25 urban supply anchor of 23.4 h/day (36 min/day of outage). The
`outage_rural_*` and `outage_municipal_*` leaves carry the class profiles (84 and 36 min/day), and
`events.outage_legacy_rate_per_day` carries the unscaled urban level used by `scenarios/legacy_esmi.yaml`.
The outage generator remains synthetic and ESMI is a voltage-monitoring proxy, not a DISCOM outage log.

`make calibrate` runs `scripts/calibrate_loads.py`, which writes `config/calibration_record.yaml`. The
block below is rendered from that file by `make assumptions`. Do not edit it by hand.
`calibrated` stays `false` until Maadhav signs off.

<!-- BEGIN TUNING -->
Generated from `config/calibration_record.yaml` by `make calibrate`. Synthetic loads on 26 design-hot days (ambient at or above 43 °C, observed Lucknow weather), seed `20261207`.

| Parameter | Placeholder | Tuned value | Calibrated |
|---|---|---|---|
| `neighbourhood.household_scale` | 1.0000 | 0.7304 | false |
| `neighbourhood.dt_light_scale` | 1.0000 | 0.8892 | false |

Target: DT-REF mean daily peak 245 kVA. DT-LIGHT peak 0.65 pu (band 0.6 to 0.7).

Achieved: DT-REF 244.99 kVA (1.225 pu); DT-LIGHT 0.650 pu.

Peak time of day, DT-REF (local time; days on which the daily peak falls in each 15-minute slot):

| Time | Days |
|---|---|
| 21:45 | 26 |

Share of gross kW at the daily peak step, mean over design-hot days (kVA is not additive; the kVA column allocates the mean peak in proportion to kW):

| Class | DT-REF kW | DT-REF share % | DT-REF kVA share | DT-LIGHT kW | DT-LIGHT share % |
|---|---|---|---|---|---|
| household_low_income | 68.5 | 31.2 | 76.4 | 41.0 | 35.3 |
| household_middle_income | 42.5 | 19.3 | 47.4 | 19.7 | 16.9 |
| shop | 25.7 | 11.7 | 28.7 | 21.3 | 18.4 |
| household_ac_opt_in | 25.0 | 11.4 | 27.9 | 10.7 | 9.2 |
| household_higher_use | 19.4 | 8.8 | 21.7 | 7.7 | 6.7 |
| ev_charger | 19.1 | 8.7 | 21.3 | - | - |
| critical | 8.0 | 3.6 | 8.9 | 8.0 | 6.9 |
| pump | 7.4 | 3.4 | 8.2 | 3.7 | 3.2 |
| street_lighting | 4.0 | 1.8 | 4.5 | 4.0 | 3.4 |

PV netted at the peak: DT-REF 0.0 kW, DT-LIGHT 0.0 kW.

### Measured-data check (#94)

Household shape fitted to the measured Prayas eMARC data (Prayas eMARC processed data, https://doi.org/10.7910/DVN/YJ5SP1, CC0 1.0, accessed 2026-10-21) by `scripts/fit_household_shape.py`. The generator remains synthetic; the measured column is the eMARC Uttar Pradesh summer/winter aggregate.

| Quantity | Measured (eMARC) | Generator | Ratio |
|---|---|---|---|
| Household night mean, kW/HH (21:00-05:00, summer) | 0.269 | 0.439 | 1.64 |
| Household at the DT peak step, kW/HH | - | 0.493 | - |
| Summer/winter mean uplift | 1.714 | no winter base profile | - |
| Normalised summer shape RMSE | - | 0.0462 | - |

AC ownership 14 % (44 of 315 households), coolers 19 % (37 low-income households): CLASP/BEE 2024 household survey, Composite climate zone.

Cooling threshold: point value 26 °C; measured single-kink fit 21.9 °C night mean (slope 0.108 kW/K/HH, 711 days). The point value stays inside the measured 22-28 °C transition band; the generator has one ambient threshold, not a separate night threshold.

Target decision: the 245 kVA target is kept as the scenario stress level. At the measured household level (`neighbourhood.household_scale` 0.45) the design-hot peak would be 178.0 kVA (0.890 pu).
<!-- END TUNING -->

## Open items

- Placeholders (midpoints and coordinator values) are listed in the table `Note` column. All are replaced at calibration (#25).
- Household split across feeders: `TBD`.
- Street lighting in DT-LIGHT: not stated; to confirm.

## Table

<!-- BEGIN TABLE -->
Leaves by evidence tier (326 in total): A 69, A-derived 3, B 26, C 15, none 213.

| Parameter | Value | Range | Unit | Source | Tier | Calibrated | Note |
|---|---|---|---|---|---|---|---|
| `transformer.id` | DT-REF | - | - | scenario definition | none | false | - |
| `transformer.rating_kva` | 200 | - | kVA | PSPCL 200 kVA spec 2025 (IS 1180-1:2014, EEL-2) https://docs.pspcl.in/docs/cemm20250714220725340.pdf | A | false | - |
| `transformer.hv_kv` | 11 | - | kV | PSPCL 200 kVA spec 2025 (11/0.433 kV) https://docs.pspcl.in/docs/cemm20250714220725340.pdf | A | false | - |
| `transformer.lv_kv` | 0.433 | - | kV | PSPCL 200 kVA spec 2025 (11/0.433 kV) https://docs.pspcl.in/docs/cemm20250714220725340.pdf | A | false | - |
| `transformer.cooling` | ONAN, mineral oil | - | - | PSPCL 200 kVA spec 2025, cl. 4 and nameplate https://docs.pspcl.in/docs/cemm20250714220725340.pdf | A | false | - |
| `transformer.vector_group` | Dyn11 | - | - | assumption — not extracted from the PSPCL spec | none | false | - |
| `transformer.phases` | 3-phase 4-wire | - | - | scenario definition | none | false | - |
| `transformer.lv_feeders` | 3 | - | count | scenario definition | none | false | - |
| `transformer.thermal_profile` | is1180_eel2_200kva | - | - | design choice (decision 2026-10-21): Indian DT spec profile as default; the IEC example is a sensitivity | none | false | selects the asset profile in thermal_profiles; the profile leaves carry their own sources |
| `neighbourhood.customers_total` | 340 | - | customers | scenario definition | none | false | - |
| `neighbourhood.design_ambient_max_c` | 44 | - | °C | calibration variable — no validated source (evidence 2026-10-21) | none | false | site design hot day; PSPCL design points are 40 °C annual weighted and 50 °C maximum (not a site value) |
| `neighbourhood.design_ambient_evening_c` | 36 | - | °C | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.low_income_count` | 195 | - | households | scenario definition | none | false | - |
| `neighbourhood.low_income_load_kw` | 0.5 | [0.25, 0.75] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | midpoint placeholder until calibration (#25) |
| `neighbourhood.low_income_pf` | 0.9 | [0.45, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.low_income_tier` | T2 | - | tier | scenario definition | none | false | - |
| `neighbourhood.low_income_opt_in_share_pct` | 10 | [5, 15] | % | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.middle_income_count` | 90 | - | households | scenario definition | none | false | - |
| `neighbourhood.middle_income_ac_kw` | 1.5 | [0.75, 2.25] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | one split AC; rating not validated |
| `neighbourhood.middle_income_base_kw` | 0.6 | [0.3, 0.9] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | midpoint placeholder until calibration (#25) |
| `neighbourhood.middle_income_pf` | 0.9 | [0.45, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.middle_income_ac_pf` | 0.85 | [0.425, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.middle_income_tier` | T2 | - | tier | scenario definition | none | false | - |
| `neighbourhood.middle_income_opt_in_share_pct` | 25 | [12.5, 37.5] | % | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.higher_use_count` | 30 | - | households | scenario definition | none | false | - |
| `neighbourhood.higher_use_ac_units` | 2 | - | count | scenario definition | none | false | - |
| `neighbourhood.higher_use_ac_kw` | 1.5 | [0.75, 2.25] | kW per AC | calibration variable — no validated source (evidence 2026-10-21) | none | false | midpoint placeholder until calibration (#25) |
| `neighbourhood.higher_use_base_kw` | 0.9 | [0.45, 1.35] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | midpoint placeholder until calibration (#25) |
| `neighbourhood.higher_use_pf` | 0.9 | [0.45, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.higher_use_ac_pf` | 0.85 | [0.425, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.higher_use_tier` | T2 | - | tier | scenario definition | none | false | - |
| `neighbourhood.higher_use_opt_in_share_pct` | 40 | [20, 60] | % | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.shops_count` | 25 | - | shops | scenario definition | none | false | - |
| `neighbourhood.shops_load_kw` | 1.0 | [0.5, 1.5] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | midpoint placeholder until calibration (#25) |
| `neighbourhood.shops_pf` | 0.9 | [0.45, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.shops_tier` | T1 | - | tier | scenario definition | none | false | - |
| `neighbourhood.shops_close_time` | 22:00 | - | HH:MM | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.household_scale` | 0.7304 | - | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | tuned by scripts/calibrate_loads.py to calibration target; range removed (#115): the Monte Carlo samples loads.mc_load_multiplier instead, so the calibrated scale is not drawn independently |
| `neighbourhood.dt_light_scale` | 0.8892 | - | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | tuned by scripts/calibrate_loads.py to calibration target; range removed (#115): the Monte Carlo samples loads.mc_load_multiplier instead, so the calibrated scale is not drawn independently |
| `neighbourhood.per_customer_scale_sd` | 0.3 | [0.15, 0.45] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | lognormal sigma of the per-household and per-shop scale (mean 1) |
| `neighbourhood.low_income_cooling_kw` | 0.25 | [0.125, 0.375] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | cooler or fan; midpoint placeholder until calibration (#25) |
| `neighbourhood.ac_ownership_pct` | 14 | [4, 21] | % of households | CLASP/BEE 2024 household survey, Composite climate zone 14.0 % (urban 17 %, rural 4 %), n=4,321; https://www.clasp.ngo/research/all/residential-appliance-energy-consumption-survey-india/ accessed 2026-10-21 | A | false | share of ALL households owning at least one AC; allocated across the middle and higher-use classes (low-income is modelled with coolers); scenarios/high_ac.yaml restores the old 38.1 % mix |
| `neighbourhood.cooler_ownership_pct` | 19 | [9.5, 28.5] | % of households | CLASP/BEE 2024 household survey, Composite climate zone 19 % (all-India 11 %; urban 13 %, rural 8 %); https://www.clasp.ngo/research/all/residential-appliance-energy-consumption-survey-india/ accessed 2026-10-21 | A | false | share of low-income households with an air cooler; the other low-income households carry only the base load |
| `neighbourhood.middle_income_ac_units` | 1 | - | count | scenario definition | none | false | - |
| `neighbourhood.shops_open_time` | 09:00 | - | HH:MM | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.shops_refrigeration_kw` | 0.2 | [0.1, 0.3] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | constant, 24 h; never curtailed |
| `neighbourhood.shops_refrigeration_share_pct` | 40 | [20, 60] | % | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.lighting_on_time` | 18:30 | - | HH:MM | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.lighting_off_time` | 05:30 | - | HH:MM | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `neighbourhood.lighting_load_kw` | 4 | [2, 6] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | aggregate, dusk to dawn |
| `neighbourhood.lighting_tier` | T1 | - | tier | scenario definition | none | false | - |
| `neighbourhood.lighting_pf` | 0.95 | [0.475, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | placeholder set by coordinator until calibration (#25) |
| `neighbourhood.lighting_feeder` | F3 | - | - | scenario definition | none | false | - |
| `neighbourhood.calib_peak_p50_kva` | 245 | [240, 250] | kVA | calibration target (not an input) | none | false | midpoint placeholder until calibration (#25) |
| `neighbourhood.calib_peak_pu` | 1.225 | [1.2, 1.25] | pu of 200 kVA | calibration target (not an input) | none | false | midpoint placeholder until calibration (#25) |
| `neighbourhood.calib_peak_window` | 21:00-22:00 | - | HH:MM | calibration target (not an input) | none | false | - |
| `neighbourhood.dt_light_customers` | 200 | - | customers | scenario definition | none | false | - |
| `neighbourhood.dt_light_uncontrolled_peak_pu` | 0.65 | [0.6, 0.7] | pu of 200 kVA | calibration target (not an input) | none | false | midpoint placeholder until calibration (#25) |
| `neighbourhood.dt_light_low_income_count` | 130 | - | households | scenario definition | none | false | - |
| `neighbourhood.dt_light_middle_income_count` | 40 | - | households | scenario definition | none | false | - |
| `neighbourhood.dt_light_higher_use_count` | 10 | - | households | scenario definition | none | false | - |
| `neighbourhood.dt_light_shops_count` | 20 | - | shops | scenario definition | none | false | - |
| `neighbourhood.dt_light_pumps_count` | 2 | - | pumps | scenario definition | none | false | - |
| `neighbourhood.dt_light_yard_count` | 0 | - | yards | scenario definition | none | false | DT-LIGHT has no e-rickshaw yard |
| `ev_yard.midday_dwell_share` | 0.4 | [0, 0.8] | - | calibration variable — no validated source | none | false | - |
| `ev_yard.midday_dwell_window` | 12:30–15:30 | - | - | design choice — team approval pending | none | false | - |
| `ev_yard.vehicles` | 20 | - | vehicles | scenario definition | none | false | - |
| `ev_yard.charger_kw` | 1.25 | [0.625, 1.875] | kW per vehicle | calibration variable — no validated source (evidence 2026-10-21) | none | false | midpoint placeholder until calibration (#25) |
| `ev_yard.charger_kw_lo` | 1.0 | [0.5, 1.5] | kW per vehicle | calibration variable — no validated source (evidence 2026-10-21) | none | false | lower bound of the uniform charger-power draw; nominal bound, range is Monte Carlo uncertainty only |
| `ev_yard.charger_kw_hi` | 1.5 | [0.75, 2.25] | kW per vehicle | calibration variable — no validated source (evidence 2026-10-21) | none | false | upper bound of the uniform charger-power draw; nominal bound, range is Monte Carlo uncertainty only |
| `ev_yard.battery_usable_kwh` | 6 | [3, 9] | kWh per vehicle | calibration variable — no validated source (evidence 2026-10-21) | none | false | midpoint placeholder until calibration (#25) |
| `ev_yard.daily_need_kwh` | 5 | [2.5, 7.5] | kWh per vehicle | calibration variable — no validated source (evidence 2026-10-21) | none | false | midpoint placeholder until calibration (#25) |
| `ev_yard.daily_need_kwh_lo` | 4 | [2, 6] | kWh per vehicle | calibration variable — no validated source (evidence 2026-10-21) | none | false | lower bound of the uniform energy-need draw; nominal bound, range is Monte Carlo uncertainty only |
| `ev_yard.daily_need_kwh_hi` | 6 | [3, 9] | kWh per vehicle | calibration variable — no validated source (evidence 2026-10-21) | none | false | upper bound of the uniform energy-need draw; nominal bound, range is Monte Carlo uncertainty only |
| `ev_yard.arrival_window` | 19:00-22:30 | - | HH:MM | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `ev_yard.departure_window` | 06:00-08:00 | - | HH:MM | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `ev_yard.pf` | 0.95 | [0.475, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `ev_yard.tier` | T3 | - | tier | scenario definition | none | false | - |
| `ev_yard.control_level` | Direct | - | - | scenario definition | none | false | - |
| `pumps.count` | 4 | - | pumps | scenario definition | none | false | - |
| `pumps.rating_kw` | 3.7 | [1.85, 5.55] | kW per pump (5 HP) | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `pumps.daily_run_h` | 4 | [2, 6] | h per pump per day | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `pumps.window` | 05:00-22:00 | - | HH:MM-HH:MM | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `pumps.bau_windows` | 05:00-09:00,18:00-22:00 | - | HH:MM-HH:MM list | calibration variable — no validated source (evidence 2026-10-21) | none | false | business-as-usual run windows; pumps are assigned to windows in order and each runs daily_run_h from its window start |
| `pumps.pf` | 0.8 | [0.4, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `pumps.tier` | T3 | - | tier | scenario definition | none | false | - |
| `pumps.control_level` | Direct | - | - | scenario definition | none | false | - |
| `critical.clinic_load_kw` | 5 | [2.5, 7.5] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | primary health clinic; connected load not validated |
| `critical.clinic_pf` | 0.9 | [0.45, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | placeholder set by coordinator until calibration (#25) |
| `critical.clinic_tier` | T0 | - | tier | scenario definition | none | false | - |
| `critical.telecom_load_kw` | 3 | [1.5, 4.5] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | telecom tower; connected load not validated |
| `critical.telecom_pf` | 0.95 | [0.475, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | placeholder set by coordinator until calibration (#25) |
| `critical.telecom_tier` | T0 | - | tier | scenario definition | none | false | - |
| `critical.clinic_noise_sd_kw` | 0.1 | [0.05, 0.15] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | per-step noise on the 5 kW clinic load |
| `critical.control_level` | Critical bus (not curtailed) | - | - | scenario definition | none | false | - |
| `pv.aggregate_kwp` | 40 | - | kWp | scenario definition | none | false | - |
| `pv.households_approx` | 20 | - | households | scenario definition | none | false | - |
| `pv.pf` | 1.0 | - | - | assumption (simple PV model) | none | false | - |
| `pv.metering` | net-metered | - | - | scenario definition | none | false | - |
| `pv.feeder_split_f1_pct` | 50 | - | % | scenario definition | none | false | - |
| `pv.feeder_split_f3_pct` | 50 | - | % | scenario definition | none | false | - |
| `pv.derate` | 0.8 | [0.75, 0.85] | - | assumption (simple PV model, no validated source) | none | false | system performance ratio; midpoint placeholder until calibration (#25) |
| `pv.temp_coeff_per_c` | -0.004 | [-0.005, -0.003] | per °C | assumption (simple PV model, no validated source) | none | false | power temperature coefficient, relative to 25 °C cell temperature |
| `pv.cell_temp_coeff` | 0.03 | [0.0275, 0.035] | °C per W/m² | assumption (simple PV model, no validated source) | none | false | NOCT approximation (NOCT - 20)/800 with NOCT about 45 °C; T_cell = T_amb + value * G |
| `tariff.grid_base_inr_kwh` | 6.5 | - | INR/kWh | UPERC FY2025-26 order, 22 Nov 2025, p.501 (LMV-1 urban, metered, energy above 300 kWh/month) | A | false | marginal base for the grid ToD proxy (top domestic slab). A proxy for the marginal price, not the cost of supply |
| `tariff.grid_tod_summer_months` | [4, 5, 6, 7, 8, 9] | - | month number | UPERC FY2025-26 order, 22 Nov 2025, p.513 (LMV-6 ToD, summer = April to September) | A | false | - |
| `tariff.grid_tod_summer_bands` | [['05:00', '10:00', -15], ['19:00', '03:00', 15]] | - | HH:MM start, HH:MM end, % of base | UPERC FY2025-26 order, 22 Nov 2025, p.513 (LMV-6 ToD, summer) | A | false | 19:00-03:00 wraps past midnight. Hours not listed (03-05, 10-19) carry 0 % |
| `tariff.grid_tod_winter_bands` | [['17:00', '23:00', 15], ['23:00', '05:00', -15]] | - | HH:MM start, HH:MM end, % of base | UPERC FY2025-26 order, 22 Nov 2025, p.513 (LMV-6 ToD, winter = October to March) | A | false | 23:00-05:00 wraps past midnight. Hours not listed carry 0 % |
| `tariff.lmv1_urban_energy_inr_kwh` | [5.5, 5.5, 6.0, 6.5] | - | INR/kWh per slab | UPERC FY2025-26 order, 22 Nov 2025, p.501 (LMV-1 urban, metered 'Others') | A | false | slabs: up to 100, 101-150, 151-300, above 300 kWh/month (see lmv1_urban_slab_upper_kwh) |
| `tariff.lmv1_urban_slab_upper_kwh` | [100, 150, 300] | - | kWh/month | UPERC FY2025-26 order, 22 Nov 2025, p.501 (LMV-1 urban slabs) | A | false | - |
| `tariff.lmv1_urban_fixed_inr_kw_month` | 110 | - | INR/kW/month | UPERC FY2025-26 order, 22 Nov 2025, p.501 (LMV-1 urban, metered 'Others') | A | false | - |
| `tariff.lmv1_rural_energy_inr_kwh` | [3.35, 3.85, 5.0, 5.5] | - | INR/kWh per slab | UPERC FY2025-26 order, 22 Nov 2025, p.498 (LMV-1 rural, metered 'Others') | A | false | slabs: up to 100, 101-150, 151-300, above 300 kWh/month (see lmv1_rural_slab_upper_kwh) |
| `tariff.lmv1_rural_slab_upper_kwh` | [100, 150, 300] | - | kWh/month | UPERC FY2025-26 order, 22 Nov 2025, p.498 (LMV-1 rural slabs) | A | false | - |
| `tariff.lmv1_rural_fixed_inr_kw_month` | 90 | - | INR/kW/month | UPERC FY2025-26 order, 22 Nov 2025, p.498 (LMV-1 rural, metered 'Others') | A | false | - |
| `tariff.lmv2_urban_upto4kw_fixed_inr_kw_month` | 330 | - | INR/kW/month | UPERC FY2025-26 order, 22 Nov 2025, p.504 (LMV-2 urban, contracted load up to 4 kW) | A | false | - |
| `tariff.lmv2_urban_upto4kw_energy_inr_kwh` | [7.5, 8.4] | - | INR/kWh per slab | UPERC FY2025-26 order, 22 Nov 2025, p.504 (LMV-2 urban, up to 4 kW) | A | false | slabs: up to 300 and above 300 kWh/month (see lmv2_urban_upto4kw_slab_upper_kwh) |
| `tariff.lmv2_urban_upto4kw_slab_upper_kwh` | 300 | - | kWh/month | UPERC FY2025-26 order, 22 Nov 2025, p.504 (LMV-2 urban, up to 4 kW) | A | false | - |
| `tariff.lmv11_ev_public_lt_inr_kwh` | 7.7 | - | INR/kWh | UPERC FY2025-26 order, 22 Nov 2025, p.520 (LMV-11, EV charging station LT, no demand charge) | A | false | the order has no EV time-of-day or solar-hour rate (pp.519-521) |
| `tariff.solar_window_start` | 09:00 | - | HH:MM | press-reported: UP EV solar hours 9 am to 4 pm, News18 4 Jul 2026 and India Today 5 Jul 2026, citing a UP government statement; not in UPERC order | C | false | - |
| `tariff.solar_window_end` | 16:00 | - | HH:MM | press-reported: UP EV solar hours 9 am to 4 pm, News18 4 Jul 2026 and India Today 5 Jul 2026, citing a UP government statement; not in UPERC order | C | false | - |
| `tariff.public_ev_discount_pct` | 20 | - | % | press-reported: India Today 5 Jul 2026 / News18 4 Jul 2026 citing UP govt statement; not in UPERC order | C | false | illustrative until official notification (GoUP, UPPCL or UPERC); applies to EV charging only, not to the grid signal |
| `weather.design_hot_tmax_c` | 43 | - | °C | assumption (design hot day threshold) | none | false | - |
| `weather.heatwave_tmax_c` | 42 | - | °C | assumption (heatwave run threshold) | none | false | - |
| `weather.tmin_time` | 05:30 | - | HH:MM | assumption (diurnal profile) | none | false | - |
| `weather.tmax_time` | 15:00 | - | HH:MM | assumption (diurnal profile) | none | false | - |
| `weather.ar1_phi` | 0.95 | [0.9, 0.99] | - | assumption (AR(1) coefficient per 15-min step) | none | false | placeholder until calibration (#25) |
| `weather.synth_noise_sd_c` | 0.4 | [0.2, 0.8] | °C | assumption (synthetic day noise) | none | false | placeholder until calibration (#25) |
| `weather.forecast_error_sd_c` | 1.0 | [0.5, 2.0] | °C | assumption (day-ahead forecast error placeholder) | none | false | placeholder until calibration (#25) |
| `weather.forecast_miss_bias_c` | -4 | - | °C | scenario definition (forecast-miss scenario: forecast too cool) | none | false | - |
| `thermal_criterion.standard` | IEC 60076-7 (IEEE C57.91-2025 cross-check) | - | - | IS 2026-7:2009 (=IEC 60076-7:2005), read in full | A | false | - |
| `thermal_criterion.asset_profile` | ONAN distribution transformer | - | - | IS 2026-7:2009 Table 4 (distribution, cellulosic winding); asset profile in thermal_profiles | A | false | - |
| `thermal_criterion.normal_hot_spot_max_c` | 120 | - | °C | IS 2026-7:2009 Table 4 (=IEC 60076-7:2005) | A | false | - |
| `thermal_criterion.normal_top_oil_max_c` | 105 | - | °C | IS 2026-7:2009 Table 4 (=IEC 60076-7:2005) | A | false | - |
| `thermal_criterion.normal_current_max_pu` | 1.5 | - | pu of rated | IS 2026-7:2009 Table 4 (=IEC 60076-7:2005) | A | false | - |
| `thermal_criterion.emergency_hot_spot_max_c` | 140 | - | °C | IS 2026-7:2009 Table 4 (=IEC 60076-7:2005) | A | false | - |
| `thermal_criterion.emergency_top_oil_max_c` | 115 | - | °C | IS 2026-7:2009 Table 4 (=IEC 60076-7:2005) | A | false | - |
| `thermal_criterion.emergency_current_max_pu` | 1.8 | - | pu of rated | IS 2026-7:2009 Table 4 (=IEC 60076-7:2005) | A | false | - |
| `thermal_criterion.ageing_budget_24h_max` | 1.0 | - | relative ageing, rolling 24 h mean | repo choice (docs/thermal-method.md, Limits), not an IS value | none | false | - |
| `thermal_profiles.is1180_eel2_200kva.delta_theta_or_k` | 35 | - | K | PSPCL 200 kVA spec 2025 (IS 1180-1:2014, EEL-2) https://docs.pspcl.in/docs/cemm20250714220725340.pdf | A | false | top-oil rise at rated losses, cl. 5(i), p.1 |
| `thermal_profiles.is1180_eel2_200kva.delta_theta_hr_k` | 20 | - | K | PSPCL 200 kVA spec 2025 (IS 1180-1:2014, EEL-2) https://docs.pspcl.in/docs/cemm20250714220725340.pdf | A | false | hot-spot to top-oil gradient, cl. 3(j), p.1 |
| `thermal_profiles.is1180_eel2_200kva.r_loss_ratio` | 9.862 | [5, 12] | - | PSPCL 200 kVA spec 2025 (IS 1180-1:2014, EEL-2) https://docs.pspcl.in/docs/cemm20250714220725340.pdf | A-derived | false | loss-cap-equivalent R derived from PSPCL total-loss caps 670 W @0.5 pu / 2100 W @1.0 pu; not a normative IS value |
| `thermal_profiles.is1180_eel2_200kva.p_ll_rated_w` | 1906.7 | - | W | PSPCL 200 kVA spec 2025 (IS 1180-1:2014, EEL-2) https://docs.pspcl.in/docs/cemm20250714220725340.pdf total-loss caps 670 W @0.5 pu and 2100 W @1.0 pu; P_LL = (2100 - 670) / (1 - 0.5^2) | A-derived | false | copper (load) loss at rated current, P_LL = P_total(1.0 pu) - P_NL; P_NL = 2100 - 1906.7 = 193.3 W is the no-load loss (cancels between controllers); the same caps give r_loss_ratio = 1906.7 / 193.3 = 9.862; load loss scales as K^2 (losses_kwh in metrics); not a normative IS value |
| `thermal_profiles.is1180_eel2_200kva.reference_ambient_c` | 40 | - | °C | PSPCL 200 kVA spec 2025 (IS 1180-1:2014, EEL-2) https://docs.pspcl.in/docs/cemm20250714220725340.pdf | A | false | annual weighted average ambient, cl. 5(iii), p.1 |
| `thermal_profiles.is1180_eel2_200kva.rated_hot_spot_c` | 95 | - | °C | PSPCL 200 kVA spec 2025 (IS 1180-1:2014, EEL-2) https://docs.pspcl.in/docs/cemm20250714220725340.pdf | A | false | hot-spot limit over the annual weighted ambient, cl. 5(iii), p.1; equals 40 + 35 + 20 |
| `thermal_profiles.is1180_eel2_200kva.impedance_pct` | 4.5 | - | % | PSPCL 200 kVA spec 2025 (IS 1180-1:2014, EEL-2) https://docs.pspcl.in/docs/cemm20250714220725340.pdf | A | false | at 75 °C, cl. 6.2, p.2; documentation only (not used by the model) |
| `thermal_profiles.is1180_eel2_200kva.cooling` | ONAN | - | - | PSPCL 200 kVA spec 2025 (IS 1180-1:2014, EEL-2) https://docs.pspcl.in/docs/cemm20250714220725340.pdf | A | false | cl. 4, p.1; nameplate p.28 |
| `thermal_profiles.is1180_eel2_200kva.x` | 0.8 | - | - | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.is1180_eel2_200kva.y` | 1.6 | - | - | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.is1180_eel2_200kva.k11` | 1.0 | - | - | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.is1180_eel2_200kva.k21` | 1.0 | - | - | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.is1180_eel2_200kva.k22` | 2.0 | - | - | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.is1180_eel2_200kva.tau_o` | 180 | - | min | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.is1180_eel2_200kva.tau_w` | 4 | - | min | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.is1180_eel2_200kva.paper` | non_upgraded | - | - | assumption — paper type of Indian DTs not established | none | false | paper type of Indian DTs not established — non-upgraded is conservative |
| `thermal_profiles.iec_example_onan.delta_theta_or_k` | 55 | - | K | IS 2026-7:2009 Annex E Table E.1 (=IEC 60076-7:2005), example characteristics | A | false | standard's example, not design data for a 200 kVA DT; sensitivity case only |
| `thermal_profiles.iec_example_onan.delta_theta_hr_k` | 23 | - | K | IS 2026-7:2009 Annex E Table E.1 (=IEC 60076-7:2005), example characteristics | A | false | standard's example, not design data; sensitivity case only |
| `thermal_profiles.iec_example_onan.r_loss_ratio` | 5 | - | - | IS 2026-7:2009 Annex E Table E.1 (=IEC 60076-7:2005), example characteristics | A | false | standard's example, not design data; sensitivity case only |
| `thermal_profiles.iec_example_onan.reference_ambient_c` | 20 | - | °C | IS 2026-7:2009 Annex E (=IEC 60076-7:2005), reference ambient | A | false | - |
| `thermal_profiles.iec_example_onan.rated_hot_spot_c` | 98 | - | °C | 20 + 55 + 23 (IS 2026-7:2009 Annex E example) | A-derived | false | rated hot spot of the example profile; the ageing reference for non-upgraded paper |
| `thermal_profiles.iec_example_onan.cooling` | ONAN | - | - | IS 2026-7:2009 Annex E (=IEC 60076-7:2005), ONAN distribution | A | false | - |
| `thermal_profiles.iec_example_onan.x` | 0.8 | - | - | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.iec_example_onan.y` | 1.6 | - | - | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.iec_example_onan.k11` | 1.0 | - | - | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.iec_example_onan.k21` | 1.0 | - | - | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.iec_example_onan.k22` | 2.0 | - | - | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.iec_example_onan.tau_o` | 180 | - | min | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.iec_example_onan.tau_w` | 4 | - | min | IS 2026-7:2009 Table 5 (distribution ONAN; =IEC 60076-7:2005) | A | false | - |
| `thermal_profiles.iec_example_onan.paper` | non_upgraded | - | - | assumption — repo default for the example profile | none | false | - |
| `thermal_profiles.iec_example_onan.hot_spot_factor_h` | 1.1 | - | - | IS 2026-7:2009 cl. 8.1.4 (=IEC 60076-7:2005), distribution, short-circuit impedance up to 8 % | A | false | documentation only; the model uses delta_theta_hr_k directly, H·gr is not recomputed |
| `loads.base_source` | synthetic | - | source selector | design choice — opt-in real_fleet uses pinned London household shapes; synthetic remains the default | none | false | - |
| `loads.real_fleet_profiles` | data/real_optional/fleet/profiles.csv.gz | - | path | generated by scripts/prepare_real_fleet.py from pinned Hub Arrow; SHA-256 manifest required | none | false | - |
| `loads.real_fleet_member` | dt0 | - | cohort id | scenario selector for a seeded disjoint London-household cohort; no Indian field-data claim | none | false | - |
| `loads.mc_load_multiplier` | 1.0 | [0.85, 1.15] | - | design choice — joint load-level uncertainty applied to the calibrated scales (scripts/calibrate_loads.py); independent draws of the calibrated scales broke the calibration (MC smoke sample 1: 1.89 pu / 168 °C); no Indian DT load-uncertainty source found yet | none | false | - |
| `load_model.diurnal_base` | 0.6224 | [0.2, 0.9] | - | fitted to the Prayas eMARC Uttar Pradesh summer shape (mainline households, 2018-2019), https://doi.org/10.7910/DVN/YJ5SP1 accessed 2026-10-21 | A | false | floor of the normalised diurnal shape; the evening peak is 1.0 |
| `load_model.diurnal_morning_centre_h` | 5.0 | [4.0, 10.0] | h | fitted to the Prayas eMARC Uttar Pradesh summer shape, https://doi.org/10.7910/DVN/YJ5SP1 accessed 2026-10-21 | A | false | early-morning shoulder; the measured UP rural shape has no separate morning peak |
| `load_model.diurnal_morning_amp` | 0.0693 | [0.0, 0.3] | - | fitted to the Prayas eMARC Uttar Pradesh summer shape, https://doi.org/10.7910/DVN/YJ5SP1 accessed 2026-10-21 | A | false | the measured UP rural morning has no separate peak; the fit keeps a small shoulder |
| `load_model.diurnal_morning_sd_h` | 0.5 | [0.5, 2.5] | h | fitted to the Prayas eMARC Uttar Pradesh summer shape, https://doi.org/10.7910/DVN/YJ5SP1 accessed 2026-10-21 | A | false | fitted by scripts/fit_household_shape.py |
| `load_model.diurnal_evening_centre_h` | 23.5 | [20.0, 24.0] | h | fitted to the Prayas eMARC Uttar Pradesh summer shape, https://doi.org/10.7910/DVN/YJ5SP1 accessed 2026-10-21 | A | false | the measured UP summer night plateau peaks around 23:00, later than the old 21:00 placeholder |
| `load_model.diurnal_evening_amp` | 0.373 | [0.1, 0.7] | - | fitted to the Prayas eMARC Uttar Pradesh summer shape, https://doi.org/10.7910/DVN/YJ5SP1 accessed 2026-10-21 | A | false | fitted by scripts/fit_household_shape.py |
| `load_model.diurnal_evening_sd_h` | 3.75 | [1.0, 5.0] | h | fitted to the Prayas eMARC Uttar Pradesh summer shape, https://doi.org/10.7910/DVN/YJ5SP1 accessed 2026-10-21 | A | false | fitted by scripts/fit_household_shape.py |
| `load_model.household_summer_night_kw` | 0.2685 | [0.14, 0.42] | kW per household | measured Prayas eMARC Uttar Pradesh summer 21:00-05:00 mean (Gonda and Kanpur rural mainline households), https://doi.org/10.7910/DVN/YJ5SP1 accessed 2026-10-21 | A | false | measured level; the generator does not read it, scripts/calibrate_loads.py prints the implied generator level against it |
| `load_model.household_summer_winter_uplift` | 1.7145 | [1.2, 2.4] | - | measured Prayas eMARC Uttar Pradesh 24 h mean summer/winter ratio (Mar-Jun vs Nov-Feb), https://doi.org/10.7910/DVN/YJ5SP1 accessed 2026-10-21 | A | false | documentation only: the design-hot-day generator has no winter base profile |
| `load_model.cooling_t_threshold_c` | 26 | [20, 30] | °C | transition band from Prayas eMARC Pune AC households against Open-Meteo ERA5 night temperature (https://doi.org/10.7910/DVN/YJ5SP1 accessed 2026-10-21); point value kept at the pre-existing 26 °C placeholder inside the measured 22-28 °C band | B | false | f(T) = clip((T - threshold) / (saturation - threshold), 0, 1); the measured single-kink fit is reported by scripts/fit_household_shape.py, not used to move this point value |
| `load_model.cooling_t_saturation_c` | 40 | [20, 60] | °C | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `load_model.cooling_high_window` | 21:00-02:00 | - | HH:MM | calibration variable — no validated source (evidence 2026-10-21) | none | false | sleep cooling; wraps midnight |
| `load_model.cooling_medium_window` | 13:00-18:00 | - | HH:MM | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `load_model.cooling_usage_high` | 1.0 | [0.5, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `load_model.cooling_usage_medium` | 0.5 | [0.25, 0.75] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `load_model.cooling_usage_low` | 0.1 | [0.05, 0.15] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | outside the high and medium windows |
| `load_model.cooling_usage_smoothing_h` | 1.5 | [0.5, 3.0] | h | model choice — smooths the usage windows so the aggregate shape has no step edges | none | false | circular Hann kernel half width; 0 disables the smoothing |
| `load_model.cooling_unit_on_probability` | 0.85 | [0.425, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | Bernoulli probability that one AC unit runs on a given day |
| `dispatch.replan_every_steps` | 1 | [1, 4] | steps | design choice — team approval pending | none | false | - |
| `dispatch.solver_timeout_s` | 120 | - | s | design choice — wall-clock safety net only; the deterministic budget is solver_mip_max_nodes (M1, 2026-11-06) | none | false | backstop for a stalled solve; not the budget that decides plans. Was 5 s, which made solver outcomes depend on CPU load and worker count |
| `dispatch.solver_mip_max_nodes` | 1000 | - | nodes | design choice — deterministic replacement for the wall-clock budget (M1, 2026-11-06) | none | false | HiGHS mip_max_nodes. Measured: 9 of 30 FAST-grid MILP cells (smoke and outage_2h_1day; dt_guardian, oracle, dtg_no_uncertainty, dtg_no_fairness, stochastic_mpc), serial, 88-96 solves per cell, all Optimal, max HiGHS node count 1, max solve wall time 0.9 s. Budget = max(10 x 1, 1000). Measurement stopped early (CPU temperature), so the remaining 21 cells are not measured |
| `dispatch.pf_default` | 0.9 | [0.8, 1] | - | design choice — team approval pending | none | false | - |
| `dispatch.verify_iterations` | 3 | - | solves | design choice — team approval pending | none | false | - |
| `dispatch.tighten_fraction` | 0.05 | - | fraction | design choice — team approval pending | none | false | - |
| `dispatch.reverse_flow_k` | 1.0 | - | x rated kVA (read as kW at unity pf) | UPERC RSPV Regulations 2019, Reg. 6.1-6.2 (p. 7): aggregate rooftop PV on a DT allowed up to 100 % of DT capacity (docs/research/evidence-2026-10-21b-directions.md, H2). Used as the reverse-flow cap proxy; the regulation limits installed PV, not reverse flow | A | false | net import >= -k x rating is a soft constraint in the optimiser; k = 1.0 is a proxy mapping, team to confirm |
| `dispatch.binding_tolerance` | 0.05 | - | fraction of allowed excursion | design choice — binding-constraint label threshold | none | false | a step is labelled with the constraint of smallest normalised slack only when that slack is below this fraction; otherwise none |
| `dispatch.ageing_knots` | [0.8, 0.9, 1.0] | - | - | design choice — team approval pending | none | false | - |
| `dispatch.ageing_slopes` | [1, 3, 8] | - | - | design choice — team approval pending | none | false | - |
| `dispatch.solver_seed` | 20261207 | - | - | design choice — team approval pending | none | false | - |
| `dispatch.fairness_min_curtailment_kwh` | 5 | - | kWh per run (all opt-in circuits together) | design choice — fairness is undefined below this total curtailment (metrics only; no control effect) | none | false | below it the Jain and Gini indices over per-circuit curtailment are set by a few 15-minute steps on one or two circuits, so the metric reports NaN with fairness_reason instead of a value. 5 kWh is about seven maximal 30-minute episodes (t2_opt_in_max_continuous_min) of one 1.5 kW opt-in AC circuit (0.75 kWh each). In results-v1 the sub-threshold cells curtail 0.1 and 1.4 kWh (one to a few steps); the next value is 5.7 kWh. |
| `dispatch.reserve_base` | 0.25 | [0.1, 0.5] | SoC | design choice — team approval pending | none | false | - |
| `dispatch.reserve_risk_gain` | 0.5 | [0.25, 0.75] | SoC per risk fraction | design choice — team approval pending | none | false | - |
| `dispatch.reserve_width_gain` | 0.2 | [0.1, 0.3] | SoC per relative width | design choice — team approval pending | none | false | - |
| `dispatch.weights.step_hours` | 0.25 | - | h per dispatch step | design choice — fixed 15-minute grid conversion | none | false | - |
| `dispatch.weights.step_minutes` | 15 | - | min per dispatch step | design choice — fixed 15-minute grid conversion | none | false | - |
| `dispatch.weights.energy` | 1 | - | INR-equivalent per INR | unit conversion — the ToD price is already INR/kWh, so the energy term enters at face value | none | false | - |
| `dispatch.weights.discomfort` | 20 | [10, 20] | INR-equivalent per curtailed kWh | UPERC (Standards of Performance) Regulations 2019, Schedule-III, printed p.26 of 37: 'If Consumer gets lesser supply than scheduled supply on monthly basis ... Urban: Rs. 20/kW/hr; Rural: Rs. 10/kW/hr' (Rs/kW/hr = Rs/kWh); https://cer.iitk.ac.in/cer_docs_uploaded/UP_OTH_REG_GZT-FIN_2019-12-16_Original_3006.pdf accessed 2026-10-22 | A | false | the regulation compensates involuntary shortfall, capped at 30% of fixed charges in a financial year; we read it as the value of a curtailed comfort kWh (upper bound). Superseded design value 25 is recorded in docs/objective-weights.md |
| `dispatch.weights.fairness` | 0.02 | - | INR-equivalent per minute above median per curtailed minute | design choice — no regulator or literature value for within-tier burden fairness exists; see docs/objective-weights.md | none | false | - |
| `dispatch.weights.degradation` | 1 | - | INR per kWh throughput | design choice — LFP throughput cost; the #67 BESS capex leaves imply Rs 2-3/kWh only with an unverified cycle life, so the conservative 1 is kept | none | false | - |
| `dispatch.weights.ageing` | 5 | - | INR-equivalent per excess kW-step | design choice — hinge-mode penalty only; the default economic mode prices ageing through dispatch.ageing.dt_replacement_cost_inr | none | false | - |
| `dispatch.weights.slack` | 10000 | - | INR-equivalent per kW-step | design choice — soft penalty for exceeding the thermal envelope; a numerical dominance term, not a welfare price (at 0.25 h/step it is Rs 40,000 per kWh-equivalent of overload) | none | false | - |
| `dispatch.weights.unmet` | 140 | [20, 280] | INR-equivalent per missing kWh | Ministry of Power, Guidelines for Resource Adequacy Planning Framework for India, 28 June 2023, Annexure D, printed p.18 of 23 (PDF p.22): 'Assuming a Value of Lost Load (VoLL) of INR 140/kWh, the optimal PRM would be around 8%'; https://static.pib.gov.in/WriteReadData/specificdocs/documents/2023/jun/doc2023628218801.pdf accessed 2026-10-22 | A | false | the guidelines state the method and leave VoLL to the licensee (printed p.14 of 23); Rs 140/kWh is an illustrative value for total system unserved energy, not a prescribed parameter. Range: lower bound = UPERC SoP shortfall compensation (regulated floor, Rs 20/kWh), upper = 2x the CEA value. Superseded design value 100000; results-v2 must be regenerated |
| `dispatch.weights.unmet_essential` | 100000 | - | INR-equivalent per missing essential kWh | design choice — dominance term: essential (T0, critical-bus) unserved energy must outrank the thermal slack (10,000 INR/kW-step = 40,000 INR/kWh) and every welfare term; MoP VoLL 140 INR/kWh undervalues a clinic/telecom kWh (see docs/objective-weights.md) | none | false | two-tier value of lost load, 2026-10-22 team decision. Prices only the critical-bus (T0) energy the battery cannot serve during an outage (optimizer critical_missing, inside the BESS block). Non-essential shortfalls (EV departure energy, pump run-hours) stay on dispatch.weights.unmet = 140. With 140 for both tiers (#137) the optimiser sheds essential load rather than incur thermal slack (40,000 INR/kWh), which inverts the intended ordering |
| `dispatch.weights.voltage_slack` | 1000000 | - | INR-equivalent per pu-step of voltage-proxy excursion | design choice — team approval pending (penalty for the voltage soft constraint, scaled so 0.01 pu-step costs as much as a 1 kW-step of thermal slack) | none | false | - |
| `dispatch.stochastic.scenarios` | 10 | [1, 30] | scenarios per plan | design choice — compute budget for the #120 competitor; S=1 reproduces the deterministic MILP at the P50 level (tests) | none | false | scenario count of the stochastic_mpc controller only; DT Guardian does not read it |
| `dispatch.stochastic.recourse_steps` | 24 | [4, 96] | steps | design choice — compute budget for the #120 competitor: scenario-specific decisions for the first 6 h, shared open-loop tail afterwards | none | false | stochastic_mpc only; thermal, ageing and voltage constraints still hold per scenario over all 96 steps |
| `dispatch.ageing.mode` | economic | - | - | design choice — team decision | none | false | economic: per-step cost = replacement cost / design life x relative ageing V(loading) x step hours, with V from a convex piecewise-linear fit. hinge: the earlier heuristic penalty (ageing_knots, ageing_slopes), kept for comparison |
| `dispatch.ageing.dt_replacement_cost_inr` | 600000 | [300000, 1200000] | INR | design choice — the UPERC Cost Data Book (approved 31.12.2025) has no 200 kVA installed-cost row; Annexure-26, printed p.61 brackets the transformer at Rs 224544 (100 kVA Al) to Rs 651984 (250 kVA Cu), and Annexure-1, printed p.20 prices a complete 25 kVA substation at Rs 144543; https://www.uperc.org/App_File/CostDataBook-2025-PDF1231202551248PM.pdf accessed 2026-10-22 | none | false | range kept as the sensitivity bracket: low = an aluminium 200 kVA unit plus civil works this book does not price, high = copper 200 kVA plus plinth/fencing and an 11 kV bay (Annexure-30, printed p.65: Rs 660984). The book prices charges to prospective consumers, not a DISCOM installed replacement cost, so it cannot replace the point value; see docs/objective-weights.md |
| `dispatch.ageing.design_life_h` | 180000 | - | h | design choice — normal insulation life of 180 000 h (about 20.5 years) as commonly cited for IEC 60076-7 / IS 2026-7; not stated in the repo docs, verify before use | none | false | - |
| `dispatch.ageing.breakpoints_pu` | [0.5, 0.8, 1.0, 1.2, 1.4, 1.6] | - | pu of rated kVA | design choice — convex fit breakpoints for the economic ageing cost | none | false | - |
| `dispatch.step_min` | 15 | - | min | design choice (repo) | none | false | - |
| `dispatch.horizon_h` | 24 | - | h, rolling | design choice (repo) | none | false | - |
| `dispatch.steps` | 96 | - | steps | design choice (repo) | none | false | - |
| `dispatch.replan_min` | 15 | - | min | design choice (repo) | none | false | - |
| `dispatch.optimiser_timeout_s` | 5 | - | s | design choice (repo) | none | false | - |
| `dispatch.fallback_cap_pu` | 0.9 | - | pu of rated, applied to direct loads | design choice (repo) | none | false | - |
| `dispatch.headroom_hold_steps` | 4 | [2, 8] | steps | design choice (repo) | none | false | - |
| `curtailment_limits.t0_curtailment` | never | - | - | design choice (technical contract) | none | false | - |
| `curtailment_limits.t1_normal_mode` | not curtailed | - | - | design choice (technical contract) | none | false | - |
| `curtailment_limits.t1_emergency_max_continuous_min` | 15 | - | min | design choice (technical contract) | none | false | - |
| `curtailment_limits.t2_opt_in_max_continuous_min` | 30 | - | min | design choice (technical contract) | none | false | - |
| `curtailment_limits.t2_opt_in_max_daily_min` | 90 | - | min per day, per circuit | design choice (technical contract) | none | false | - |
| `curtailment_limits.t3_departure_and_pump_hours` | must be met when physically feasible | - | - | design choice (technical contract) | none | false | - |
| `curtailment_limits.behavioural_counts_as_control` | false | - | - | design choice (technical contract) | none | false | - |
| `events.outage_profile` | scaled_urban | - | - | fitted outage profiles for #95 (docs/data-esmi.md), window 2014-10-22 to 2015-12-31 | B | false | active profile: scaled_urban uses the four fitted leaves below; legacy_esmi reuses their shape at the unscaled level; scaled_rural and scaled_municipal select the outage_rural_* and outage_municipal_* leaves |
| `events.outage_rate_per_day` | 0.704 | [0.45, 1.0] | events per day | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 55 State Capital sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | scaled to the FY2024-25 urban supply anchor 23.4 h/day = 36 min/day; Poisson mean per calendar day |
| `events.outage_start_weights` | [0.017178, 0.013099, 0.010307, 0.01181, 0.009233, 0.014816, 0.042087, 0.046811, 0.05175, 0.06356, 0.080955, 0.077947, 0.065922, 0.061413, 0.057977, 0.058836, 0.059051, 0.058407, 0.05218, 0.04359, 0.029418, 0.028989, 0.023406, 0.021258] | - | relative weight per local hour, 00 to 23 | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 55 State Capital sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | fitted start-hour distribution of ESMI urban events lasting 5 min to 24 h; normalised to sum 1 |
| `events.outage_median_min` | 25 | [15, 35] | min | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 55 State Capital sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | lognormal median of the raw ESMI urban durations; the 15-minute grid rounds the model to a 30-minute median |
| `events.outage_sigma` | 1.161 | [0.8, 1.5] | - | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 55 State Capital sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | lognormal sigma from mean/median; predicts 3.6 % of events over 3 h against 3.4 % measured |
| `events.outage_legacy_rate_per_day` | 1.059 | - | events per day | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 55 State Capital sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | unscaled ESMI urban level 54.1 min/day (0 V counts as an outage, including 25.8 min/day of 24 h-or-longer monitoring-downtime blocks) spread over event-equivalents; stress case, not a current estimate |
| `events.outage_rural_rate_per_day` | 0.761 | [0.5, 1.1] | events per day | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 46 Gram Panchayat sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | scaled to the FY2024-25 rural supply anchor 22.6 h/day = 84 min/day; Poisson mean per calendar day |
| `events.outage_rural_start_weights` | [0.011537, 0.016069, 0.012155, 0.012515, 0.011588, 0.019417, 0.039297, 0.049186, 0.044139, 0.073805, 0.074372, 0.073187, 0.061959, 0.052276, 0.057427, 0.065358, 0.06814, 0.089722, 0.056191, 0.038988, 0.0274, 0.019365, 0.014988, 0.010919] | - | relative weight per local hour, 00 to 23 | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 46 Gram Panchayat sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | fitted start-hour distribution of ESMI rural events lasting 5 min to 24 h; normalised to sum 1 |
| `events.outage_rural_median_min` | 22 | [15, 32] | min | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 46 Gram Panchayat sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | lognormal median of the raw ESMI rural durations; the 15-minute grid rounds the model to a 15-minute median |
| `events.outage_rural_sigma` | 1.778 | [1.2, 2.4] | - | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 46 Gram Panchayat sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | lognormal sigma from mean/median; predicts 10.6 % of events over 3 h against 16.1 % measured |
| `events.outage_municipal_rate_per_day` | 0.568 | [0.35, 0.85] | events per day | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 89 District Headquarters and Other Municipal Area sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | scaled to the FY2024-25 urban supply anchor 23.4 h/day = 36 min/day; Poisson mean per calendar day |
| `events.outage_municipal_start_weights` | [0.01722, 0.013003, 0.014467, 0.011949, 0.012886, 0.0164, 0.03034, 0.043753, 0.043519, 0.063082, 0.069466, 0.069994, 0.067944, 0.062613, 0.066128, 0.060505, 0.064019, 0.066362, 0.055175, 0.040005, 0.039712, 0.028525, 0.024717, 0.018216] | - | relative weight per local hour, 00 to 23 | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 89 District Headquarters and Other Municipal Area sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | fitted start-hour distribution of ESMI municipal events lasting 5 min to 24 h; normalised to sum 1 |
| `events.outage_municipal_median_min` | 23 | [15, 32] | min | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 89 District Headquarters and Other Municipal Area sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | lognormal median of the raw ESMI municipal durations; the 15-minute grid rounds the model to a 30-minute median |
| `events.outage_municipal_sigma` | 1.391 | [0.9, 1.9] | - | Prayas ESMI minute-wise voltage, 2014-10-22 to 2015-12-31, 89 District Headquarters and Other Municipal Area sites; DOI 10.7910/DVN/CLLZZM accessed 2026-10-22 | B | false | lognormal sigma from mean/median; predicts 5.9 % of events over 3 h against 5.8 % measured |
| `events.comms_uplink_rate_per_day` | 0.3 | [0.15, 0.45] | events per day | calibration variable — no validated source (evidence 2026-10-21) | none | false | DISCOM uplink loss windows; Poisson mean per calendar day |
| `events.comms_uplink_median_min` | 45 | [22.5, 67.5] | min | calibration variable — no validated source (evidence 2026-10-21) | none | false | median of the lognormal uplink-loss duration |
| `events.comms_endpoint_rate_per_day` | 0.05 | [0.025, 0.075] | events per day per endpoint | calibration variable — no validated source (evidence 2026-10-21) | none | false | per controllable endpoint, independent |
| `events.comms_endpoint_median_min` | 60 | [30, 90] | min | calibration variable — no validated source (evidence 2026-10-21) | none | false | median of the lognormal endpoint-link-loss duration |
| `events.comms_sigma` | 0.7 | [0.35, 1.05] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | lognormal sigma for both comms-loss kinds; placeholder equal to outage_sigma |
| `events.meter_missing_prob` | 0.005 | [0.0025, 0.0075] | per step | calibration variable — no validated source (evidence 2026-10-21) | none | false | probability that a meter sample starts a missing burst |
| `events.meter_burst_mean_steps` | 2 | [1, 3] | steps | calibration variable — no validated source (evidence 2026-10-21) | none | false | mean of the geometric missing-burst length |
| `events.meter_noise_sd_frac` | 0.01 | [0.005, 0.015] | fraction of reading | calibration variable — no validated source (evidence 2026-10-21) | none | false | Gaussian noise sd as a fraction of the reading, on DT kW and kvar |
| `events.optimiser_timeout_prob` | 0.002 | - | per planning step | design choice (fallback test injection) | none | false | optimiser timeout probability, used to exercise the fallback path |
| `events.roster_max_stretch_h` | 2 | [1, 2] | h | DERC Delhi Electricity Supply Code and Performance Standards (Fourth Amendment) Regulations 2016, Schedule-I item (ix): roster load shedding affecting more than 100 consumers shall not exceed two hours in a stretch (https://www.derc.gov.in/sites/default/files/4th-Amendment-SOP.pdf, opened 2026-10-22; evidence F1.3 and F4.5) | A | false | Delhi rule, used as the stretch limit of the rotation baseline. Not a UP rule (UPERC load-shedding norms were not found). The per-circuit technical limits (curtailment_limits: 30 min continuous, 90 min per day) are stricter and bind first. |
| `bess.energy_kwh` | 0 | [0, 100] | kWh | scenario definition (scenarios set 30/50/100) | none | false | 0 = no battery |
| `bess.p_max_kw` | 50 | [25, 100] | kW | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `bess.soc_min` | 0.1 | [0.05, 0.15] | 0-1 | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `bess.soc_max` | 0.95 | [0.475, 1.0] | 0-1 | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `bess.eta_charge` | 0.95 | [0.475, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `bess.eta_discharge` | 0.95 | [0.475, 1.0] | - | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `bess.soc_init` | 0.9 | [0.45, 1.0] | 0-1 | calibration variable — no validated source (evidence 2026-10-21) | none | false | - |
| `bess.topology` | critical_bus | - | - | design choice — team decision | none | false | critical_bus: the battery serves the critical bus only (discharge up to critical demand). lv_busbar: the battery sits on the LV busbar and can offset any DT load (discharge up to the net DT load, unless allow_export). Precedent for lv_busbar: TPDDL Rani Bagh 150 kW / 528 kWh DT-level storage (docs/research/evidence-2026-10-21b-directions.md, tier B) |
| `bess.allow_export` | false | - | - | design choice — team decision | none | false | lv_busbar only. false: battery discharge never takes net DT import below zero. true: discharge limited only by p_max |
| `heat_resilience.headroom_factor` | 0.9 | [0.8, 1.0] | factor on thermal headroom on alert steps | design choice — heat-resilience margin | none | false | applied only on heat-alert steps, always <= 1, so the thermal envelope can only shrink. Not a physical limit: it buys thermal margin for forecast error and heat-driven demand recovery. |
| `heat_resilience.bess_reserve_extra` | 0.15 | [0.0, 0.3] | SoC (0-1) | design choice — heat-resilience reserve | none | false | added to the critical-bus reserve SoC on heat-alert steps; clipped to the battery SoC limits. Bigger reserve for cooling-centre/clinic continuity during heat-driven outages. |
| `heat_resilience.cooling_centre_kw` | 0 | [0.0, 10.0] | kW | scenario assumption — cooling-centre electrical load (NDMA Guidelines for Cooling Centers); no field measurement | none | false | 0 = no cooling-centre load. A positive value requires a heat_alert input: the load exists only on alert days and is a T0 critical-bus load. |
| `heat_resilience.cooling_centre_pf` | 0.9 | [0.8, 1.0] | - | scenario assumption — cooling-centre power factor | none | false | - |
| `baselines.fixed_threshold.limit_pu` | 1.0 | - | pu of rated kVA | design choice (baseline definition) | none | false | measured DT kVA above this limit triggers EV deferral, then opt-in AC curtailment |
| `baselines.tariff_dr.pump_window` | 05:00-10:00 | - | HH:MM-HH:MM | design choice (baseline definition) | none | false | summer off-peak band of the grid ToD tariff; pumps run here until their daily run-minutes are met |
| `baselines.battery_only.peak_pu` | 1.0 | - | pu of rated kVA | design choice (baseline definition) | none | false | measured DT kVA above this limit is discharged from the battery |
| `baselines.battery_only.recharge_below_pu` | 0.8 | - | pu of rated kVA | design choice (baseline definition) | none | false | battery charges only below this kVA and in an off-peak or solar window, up to the peak limit |
| `baselines.battery_only.reserve_soc` | 0.5 | - | SoC (0-1) | design choice (baseline definition) | none | false | discharge stops at this SoC so the outage reserve is kept |
| `baselines.rotation.limit_pu` | 1.0 | - | pu of rated kVA | design choice (baseline definition): same trigger as fixed_threshold | none | false | measured DT kVA above this limit starts the roster; only opt-in AC circuits are shed, EVs and pumps run BAU |
| `baselines.rotation.groups` | 4 | - | roster groups | design choice (baseline definition): opt-in AC circuits are split round-robin into this many fixed groups; empty groups are dropped | none | false | no source for a utility roster size; a sensitivity lever, not tuned against DT Guardian results |
| `forecasting.seed` | 20261207 | - | - | design choice — deterministic synthetic training | none | false | - |
| `forecasting.num_boost_round` | 180 | [90, 360] | trees | design choice — training budget | none | false | - |
| `forecasting.num_leaves` | 31 | [15, 63] | leaves | design choice — model capacity | none | false | - |
| `forecasting.learning_rate` | 0.05 | [0.025, 0.1] | - | design choice — model training | none | false | - |
| `forecasting.origin_stride` | 24 | [12, 96] | steps | design choice — training origin spacing | none | false | - |
| `forecasting.train_fraction` | 0.6 | [0.4, 0.8] | fraction | design choice — chronological split | none | false | - |
| `forecasting.calibration_fraction` | 0.2 | [0.1, 0.3] | fraction | design choice — chronological split | none | false | - |
| `forecasting.calibration_window_steps` | 2880 | [1440, 5760] | steps | design choice — rolling CQR window | none | false | - |
| `forecasting.interval_alpha` | 0.2 | - | fraction | design choice — nominal 80 percent interval | none | false | - |
| `forecasting.headline_forecaster` | quantile_gbm | - | - | design choice — production forecaster (quantile LightGBM + rolling CQR) that the deployed DT Guardian dispatcher uses | none | false | forecaster of the dt_guardian row and its two ablations in the headline grid. quantile_gbm: fitted only on synthetic history before each scenario start (src/dtg/forecasting/evaluation.py fitted_before). scenario: each scenario's own forecaster, which is what results-v1 used. The oracle row is always perfect foresight; the baselines keep the scenario forecaster because they read only the forecast horizon, not its values. |
| `forecasting.heatwave_declaration_lag_days` | 1 | [0, 1] | days | IMD FAQ 'What is heat wave?' (https://mausam.imd.gov.in/pdfs/heatcolduser/Definition.pdf, opened 2026-10-22; evidence docs/research/evidence-2026-10-22-weaknesses.md F2.3, on branch research/weaknesses): criteria must hold at 2 or more stations in a sub-division for two consecutive days, and the heat wave is declared on the second day | A | false | used by the onset-lag heat-alert scenarios: the alert input starts on onset day plus this lag. The forecaster itself is not changed by the lag (the lag acts on the alert input only). |
| `network.voltage.v_nominal_ll_v` | 433 | - | V (line-to-line) | PSPCL 200 kVA spec 2025 (0.433 kV LV side), as transformer.lv_kv | A | false | - |
| `network.voltage.source_pu` | 1.0 | - | pu | design choice (LV side voltage before the feeder drop; no tap or regulation modelled) | none | false | - |
| `network.voltage.r_ohm_per_km` | 0.32 | [0.25, 0.5] | ohm per km | calibration variable — typical LV aluminium ABC 95 mm2 resistance (about 0.32 ohm/km at 20 degC, from memory of IEC 60228 values; not checked in this repo) | none | false | placeholder; overhead open-wire feeders are roughly 0.4 to 0.5 ohm/km |
| `network.voltage.x_ohm_per_km` | 0.08 | [0.06, 0.1] | ohm per km | calibration variable — typical LV ABC reactance (about 0.08 ohm/km); not checked in this repo | none | false | - |
| `network.voltage.feeder_length_km_f1` | 0.35 | [0.2, 0.6] | km | scenario definition (DT-REF feeder length placeholder, residential-heavy F1) | none | false | - |
| `network.voltage.feeder_length_km_f2` | 0.25 | [0.15, 0.45] | km | scenario definition (DT-REF feeder length placeholder, mixed F2) | none | false | - |
| `network.voltage.feeder_length_km_f3` | 0.3 | [0.2, 0.5] | km | scenario definition (DT-REF feeder length placeholder, F3 with pumps and critical bus) | none | false | - |
| `network.voltage.v_max_pu` | 1.06 | - | pu | design choice: +6 % band around 1.0 pu; the CEA or IS 12360 limit is recalled but not verified in this repo | none | false | - |
| `network.voltage.v_min_pu` | 0.94 | - | pu | design choice: -6 % band around 1.0 pu; the CEA or IS 12360 limit is recalled but not verified in this repo | none | false | - |
| `economics.capex.edge_gateway_inr` | 16000 | [8000, 30000] | INR per DT, installed | marketplace list prices, greenfield: headless 4G LTE IIoT gateway ₹7,850 (Technode, IndiaMART) with enclosure, PSU, antenna and commissioning added; upper envelope an industrial dual-SIM cellular router ₹21,000 (Smanex SR402) https://www.indiamart.com/proddetail/iot-data-logger-2853160837112.html https://www.indiamart.com/proddetail/smanex-sr402-industrial-4g-lte-router-2858972783788.html accessed 2026-10-21 | C | false | compute + enclosure + installation per DT; the gateway module alone is ₹7,850. The RDSS grant cap for a DT meter is ₹3,450 (Ministry of Power, Rajya Sabha USQ 1586, 09.12.2024, https://www.sansad.in/getFile/annex/266/AU1586_SkpYJr.pdf?source=pqars), so the local-compute increment above a metering device has to be justified on its own |
| `economics.capex.smart_relay_inr` | 6000 | [3150, 7560] | INR per controllable circuit, installed | marketplace list prices, retrofit: Schneider Zelio SR3 programmable relay ₹2,550 https://www.indiamart.com/proddetail/schneider-zelio-logic-sr3-compact-smart-relay-programmable-controller-2856513802962.html and 63 A three-pole contactor ₹600 https://www.indiamart.com/proddetail/schneider-triple-pole-contactor-23910899291.html; high anchor a complete 5-7.5 HP GSM DOL pump starter panel ₹7,560 https://www.indiamart.com/proddetail/dol-starter-control-panel-5hp-7-5hp-20666371755.html accessed 2026-10-21 | C | false | composite of contactor ₹600 + relay ₹2,550 + enclosure, MCB and installation; a circuit already switched by an RDSS smart meter (IS 16444 load-limit relay) needs integration, not a relay, so this is an upper bound for that path |
| `economics.capex.evse_controller_inr` | 19000 | [16100, 28000] | INR per charger, installed | manufacturer list price: OCPP 1.6J/2.0.1 AC charge controller OEM board ₹16,100 single-phase and ₹23,000 three-phase, + GST, MOQ 50 https://www.techovn.com/ev-charger-manufacturer-india/ev-charger-controller-oem accessed 2026-10-21 | B | false | board plus retrofit labour; keeps the existing charge cable and connector. This is the OEM board price at MOQ 50, not a single-unit quote |
| `economics.capex.comms_modem_inr` | 10000 | [7850, 21000] | INR per DT, installed | marketplace list prices: 4G LTE IIoT gateway with dual-SIM cellular modem ₹7,850 (Technode) to an industrial cellular router ₹21,000 (Smanex SR402) https://www.indiamart.com/proddetail/iot-data-logger-2853160837112.html https://www.indiamart.com/proddetail/smanex-sr402-industrial-4g-lte-router-2858972783788.html accessed 2026-10-21 | C | false | only additive where the edge gateway has no integrated modem: #68 must add comms_modem_inr or the cellular part of edge_gateway_inr, never both |
| `economics.capex.bess_isolation_inr` | 10000 | [4180, 15500] | INR per BESS, installed | marketplace list prices, greenfield: 63 A three-phase automatic changeover ₹4,180 https://www.indiamart.com/proddetail/63-amp-3-phase-automatic-changeover-20566594012.html and 63 A three-phase ATS panel ₹15,500 https://www.indiamart.com/proddetail/63-amp-ats-panel-2859247105891.html accessed 2026-10-21 | C | false | isolation/transfer switch, breaker, enclosure and installation for the critical bus; the point adds the breaker and enclosure to the ₹4,180 changeover. Excludes the approved electrical design (#50) |
| `economics.opex.sim_inr_month` | 99 | [29, 199] | INR per month per SIM | reseller round-up of Indian M2M/IoT data plans: Airtel from ₹29/month, plan bands ₹15-199/month by operator https://zbotic.in/gsm-sim-card-for-iot-projects-best-operators-plans-india-2025/ accessed 2026-10-21 | C | false | point assumes a 1-2 GB telemetry bundle (15-min payloads plus status); operator M2M tariffs are quoted per enterprise and are not published as a price list. Excludes VPN/APN fees |
| `economics.opex.operator_inr_month` | 15000 | [13580, 17780] | INR per month per operator FTE | statutory floor: Uttar Pradesh skilled minimum wage ₹13,580/month, notification dated 26.09.2025, w.e.f. 01.10.2025 https://www.sgcms.com/regulatory-updates/minimum-rate-of-wages-uttar-pradesh-october-2025/; market check: Indeed India electrician average ₹17,780/month https://in.indeed.com/career/electrician/salaries accessed 2026-10-21 | B | false | gross wage only: excludes EPF/ESI, travel, tools and supervision. Divide by operator_fte_per_dt for the per-DT share |
| `economics.opex.operator_fte_per_dt` | 0.05 | [0.025, 0.1] | operator FTE per DT | assumption - no public source; one field operator for about 20 DTs (range 40 to 10 DTs per operator). Staffing ratio for field O&M is a project decision, see docs/economics-inputs.md | none | false | 0.05 FTE x ₹15,000/month = about ₹750 per DT per month at the point values; this is the part #68 must treat as a design choice |
| `economics.opex.maintenance_inr_month_per_dt` | 1000 | [300, 3000] | INR per month per DT | assumption - labour-time proxy from the UP skilled wage ₹522.30/day https://www.sgcms.com/regulatory-updates/minimum-rate-of-wages-uttar-pradesh-october-2025/ at 0.5-2 person-days per DT per month plus consumables; no public AMC rate for DT-level controllers was found, see docs/economics-inputs.md | none | false | brackets a labour-only floor (about ₹300/month) and a small AMC contract (about ₹3,000/month); not a quoted rate |
| `economics.bess.energy_inr_kwh` | 13000 | [6200, 19000] | INR per kWh of storage energy, DC block installed | derived from CLN Energy 2026 turnkey bands and component shares: industrial 64-480 kWh ₹10,000-20,000/kWh, commercial 20-60 kWh ₹13,000-26,000/kWh; DC-side share (battery+BMS 50-55 %, thermal 7-10 %, fire 5-8 %) = 62-73 % https://storage.clnenergy.in/how-much-does-a-bess-cost-in-india/ accessed 2026-10-21; cross-checks: CTUIL benchmark ₹0.80 crore/MWh https://www.ctuil.in/uploads/assets/178843860888Advisory%20related%20to%20Benchmark%20Project%20Cost%20and%20Land%20Requirement%20for%20RE%20Projects.pdf and NTPC Solapur EPC ₹11,904/kWh https://www.business-standard.com/markets/capital-market-news/solarworld-energy-solutions-bags-rs-314-cr-bess-epc-order-from-ntpc-126033000359_1.html | B | false | LFP, DC block only (battery, BMS, thermal management, fire suppression). The 30 kWh case follows the commercial band and the 100 kWh case the industrial band, so the bracket spans both. Excludes PCS, isolation, civil and GST treatment the source does not state |
| `economics.bess.pcs_inr_kw` | 7800 | [3600, 11440] | INR per kW of PCS | derived: PCS is 18-22 % of turnkey BESS capex (CLN Energy 2026 component shares) and a 2-hour system costs 2 h x ₹10,000-26,000/kWh https://storage.clnenergy.in/how-much-does-a-bess-cost-in-india/ accessed 2026-10-21; the 2018 LBNL/Prayas India bottom-up put the inverter at $70/kW https://energy.prayaspune.org/images/pdf/lbnl-2001314.pdf | B | false | no Indian PCS-only price list was found; this is a share-based estimate for a 2-hour system. Excludes the isolation/transfer switch (bess_isolation_inr) |
| `economics.bess.installation_frac` | 0.125 | [0.1, 0.15] | fraction of (energy + PCS) hardware | civil foundations, interconnection and commissioning are 10-15 % of turnkey BESS capex (CLN Energy 2026 component shares) https://storage.clnenergy.in/how-much-does-a-bess-cost-in-india/ accessed 2026-10-21 | B | false | sourced as a share of the turnkey total and applied here to hardware only, so the implied total is within about 15 % of the source's total; excludes HT connection, DISCOM metering and land |
| `bess_secondlife.new_pack_usd_kwh` | 70 | [50, 81] | USD per kWh (stationary LFP pack) | BloombergNEF Lithium-Ion Battery Price Survey, 9 Dec 2025: stationary storage pack $70/kWh, LFP average $81/kWh, lowest LFP stationary $50/kWh; https://about.bnef.com/insights/clean-energy/lithium-ion-battery-pack-prices/ accessed 2026-11-28 | B | false | cross-check only; the model prices the new arm with economics.bess.energy_inr_kwh (installed DC block), not this pack price |
| `bess_secondlife.fx_inr_per_usd` | 93.35 | - | INR per USD | RBI reference rate 93.3461 on 19 Nov 2026, MSEI historical archive https://www.msei.in/markets/currency/historical-data/rbireferenceratearchives accessed 2026-11-28 | B | false | used only to convert USD-quoted second-life costs |
| `bess_secondlife.secondlife_price_ratio` | 0.65 | [0.5, 0.79] | fraction of new DC-block energy price (acquisition) | TERI stakeholders expect a 30-50 % price advantage over new systems (policy brief, Oct 2026, search summary; PDF not parseable) https://teriin.org/sites/default/files/2026-10/Vol%203-Scaling%20the%20Second-life%20Battery%20Ecosystem_TERI.pdf ; NCST/UC Davis: second-life upfront capital 64.3-78.9 % of new (summary; page 403) https://ncst.ucdavis.edu/research-product/applying-levelized-cost-storage-methodology-utility-scale-second-life-lithium-ion accessed 2026-11-28 | C | false | acquisition price of a used pack as a fraction of the new DC-block energy price. Central and high add repurposing on top; the low case takes this ratio as all-in (already includes repurposing). Weak: no Indian quote found. The break-even ratio is in results/secondlife.md |
| `bess_secondlife.repurposing_usd_kwh` | 37 | [25, 49] | USD per kWh nameplate | 2023 review of EV second-life economics: repurposing (collection, test, packaging) $25-49/kWh; https://pmc.ncbi.nlm.nih.gov/articles/PMC10339184 accessed 2026-11-28 (verification wall, search summary only) | C | false | added on top of the price ratio (conservative; may double count if the ratio already includes repurposing, flagged in docs/research/secondlife-bess.md) |
| `bess_secondlife.soh_start` | 0.75 | [0.7, 0.8] | SoH fraction of nameplate | WRI India, 30 Jul 2025: EV batteries degrade 20-30 %, leaving 70-80 % usable for repurposing; https://wri-india.org/perspectives/second-charge-unlocking-second-life-potential-ev-batteries accessed 2026-11-28 | B | false | second-life nameplate is sized as 30 kWh usable / soh_start |
| `bess_secondlife.eol_soh_secondlife` | 0.65 | [0.6, 0.65] | SoH fraction of nameplate | warranty end-of-life thresholds moved from 70 % to 65 %, sometimes 60 % (70 % excluded from the range: it equals the start-SoH floor of the second-life range, leaving no fade room) (DNV warranty article, search summary) https://dnv.com/article/energy-storage-capacity-warranties-beyond-the-fine-print-200339 accessed 2026-11-28 | C | false | replacement threshold for second-life packs |
| `bess_secondlife.eol_soh_new` | 0.8 | - | SoH fraction of nameplate | field and warranty convention of 80 % end of life (search summary, energy-storage.news LFP degradation article) https://www.energy-storage.news/the-degradation-of-lfp-cells-in-bess/ accessed 2026-11-28 | C | false | replacement threshold for new LFP packs |
| `bess_secondlife.capacity_fade_pp_per_yr` | 2.5 | [2.0, 3.0] | percentage points of nameplate per year | stationary LFP field analysis: 2-3 pp/yr, mostly residential (secondary summary) https://www.energy-storage.news/the-degradation-of-lfp-cells-in-bess/ accessed 2026-11-28 | C | false | applied to both arms; second-life fade may differ (no source) |
| `bess_secondlife.cycle_life_new` | 6000 | [6000, 8000] | cycles to end of life | manufacturer claims: most LFP above 6,000 cycles; one cell cited at about 8,000 cycles to 80 % SoH (search summary) https://www.energy-storage.news/beyond-314ah-a-comparison-of-large-format-lfp-battery-cells-for-bess/ accessed 2026-11-28 | C | false | not independently verified; applies to the new arm only |
| `bess_secondlife.cycles_per_day` | 1.5 | [1.0, 2.0] | full cycles per day | Ministry of Power statement, reported 15 Dec 2025: tariff bids assume two cycles/day; effective cost INR 2.8/kWh at 1.5 cycles/day https://www.pv-magazine.com/2025/12/15/india-sees-dramatic-plunge-in-battery-storage-costs-ministry-reports accessed 2026-11-28 | B | false | grid-scale reference only (MoP). The critical-bus central throughput is measured by scripts/secondlife_throughput.py into results/secondlife_throughput.csv (about 1.29 cycles/day on the outage day, 0.23 on a normal day); this 1.5 is the high-throughput sensitivity |
| `bess_secondlife.secondlife_life_cap_years` | 12.5 | [10, 15] | years | WRI India, 30 Jul 2025: 10-15 years of life with second use (citing Waste Recycling Magazine) https://wri-india.org/perspectives/second-charge-unlocking-second-life-potential-ev-batteries accessed 2026-11-28 | B | false | calendar cap on second-life pack age; no sourced remaining cycle budget |
| `bess_secondlife.om_frac_per_yr` | 0.025 | [0.02, 0.03] | fraction of capex per year | six-state Indian standalone BESS LCOS study, 2025 update, O&M about 2-3 % of capex (Scribd re-upload) https://www.scribd.com/document/905561265/Revised-LCOS-for-Standalone-BESS-in-Six-Indian-States-2025-Update accessed 2026-11-28 | C | false | applied equally to both arms; no second-life testing, BMS or insurance premium sourced, so the second-life arm is likely understated in cost |
| `bess_secondlife.discount_rate` | 0.0988 | [0.08, 0.0988] | nominal per year | CERC bid evaluation discount rate 9.88 % (Evaluation Notification, Apr 2025) https://cercind.gov.in/2025/escalation/Evaluation_Notification_(Annual)_April_2025.pdf ; low 8 % = 2018 IEG social discount rate as cited in NITI Aayog 2026 reassessment https://www.niti.gov.in/sites/default/files/2026-10/Reassessment-of-National-Parameters-for-Appraisal-of-Public-Investment-Programmes-Projects-in-India.pdf accessed 2026-11-28 | B | false | the config had no discount rate before this leaf (economics.py is straight-line, no discount); this is a new sourced sensitivity input, not a team decision |
<!-- END TABLE -->
