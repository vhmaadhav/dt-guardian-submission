# Run metrics

<!-- Generated from src/dtg/experiments/metrics.py (METRICS). Do not edit by hand; run `make metrics-docs`. -->

Every metric is computed from a finished run's outputs (`timeseries.csv`, `events.jsonl`, `manifest.json`,
`summary.json` and the per-load tables `loads_meta.csv`, `curtailment_by_load.csv`, `pump_run_by_day.csv`).
The primary reliability metrics are `essential_eens_kwh` and `essential_customer_min_lost`.
SYNTHETIC loads: values are properties of the simulator, not field data.

Conventions: a step is 15 min (0.25 h); `dt_p_kw` and `dt_kva` are net of PV; a NaN value always has a
matching `*_reason` key; the normal thermal criterion is used throughout.

## Transformer safety

| Key | Unit | Definition | Source |
|---|---|---|---|
| `max_hot_spot_c` | °C | Largest hot-spot temperature over the run. | timeseries: hot_spot_c |
| `max_top_oil_c` | °C | Largest top-oil temperature over the run. | timeseries: top_oil_c |
| `loss_of_life_h` | h | Cumulative loss of life at the end of the run (hours at 98 °C equivalent, carried across thermal blocks). | timeseries: loss_of_life_h (maximum, which is the last value) |
| `mean_relative_ageing_pu` | pu | Mean relative ageing rate V over all steps (1.0 at 98 °C hot-spot). | timeseries: rel_ageing |
| `ageing_cost_inr` | INR | Economic ageing cost of the run: replacement cost divided by design life, times loss of life (the same formula as dispatch.optimizer.economic_step_cost_inr). | config: dispatch.ageing.dt_replacement_cost_inr, dispatch.ageing.design_life_h; loss_of_life_h |
| `minutes_over_normal_criterion_min` | min | Minutes in which any normal limit is exceeded: hot-spot above 120 °C, top-oil above 105 °C or dt_kva_pu above 1.5. | timeseries: hot_spot_c, top_oil_c, dt_kva_pu; config: thermal_criterion.normal_* |
| `minutes_over_hot_spot_min` | min | Minutes with hot-spot above the normal limit (120 °C). | timeseries: hot_spot_c; config: thermal_criterion.normal_* |
| `minutes_over_top_oil_min` | min | Minutes with top-oil above the normal limit (105 °C). | timeseries: top_oil_c; config: thermal_criterion.normal_* |
| `minutes_over_current_min` | min | Minutes with dt_kva_pu above the normal current limit (1.5 pu). | timeseries: dt_kva_pu; config: thermal_criterion.normal_* |
| `insufficient_flex_events_n` | count | Number of ESCALATION events with code INSUFFICIENT_FLEX (one per step in which realised kVA exceeds the applied headroom, or a planner escalation). | events.jsonl: ESCALATION |

## Reliability (primary: essential unserved energy and customer-minutes)

| Key | Unit | Definition | Source |
|---|---|---|---|
| `essential_eens_kwh` | kWh | Essential energy not supplied: T0 critical-bus demand that is unserved, integrated over the run. | timeseries: critical_unserved_kw |
| `essential_customer_min_lost` | customer-min | T0 connections times the minutes in which their demand is unserved. A connection counts as interrupted in a step when any of its critical demand is unserved. | timeseries: critical_unserved_kw; loads_meta: critical_bus (T0 connections) |
| `essential_connections_n` | count | Number of T0 connections on the critical bus (clinic, telecom in the reference DT). | loads_meta: critical_bus |
| `critical_bus_availability_pct` | % | Share of critical-bus demand served over the run: served / (served + unserved). | timeseries: critical_served_kw, critical_unserved_kw |
| `total_unserved_kwh` | kWh | All demand not served over the run (main bus and critical bus), integrated. | timeseries: unserved_kw |
| `outage_min` | min | Minutes with upstream supply unavailable. | timeseries: supply_available |
| `customer_connections_n` | count | Main-bus customer connections: households and shops (pumps, the e-rickshaw yard and street lighting are not counted). | loads_meta: load_class |
| `customer_min_lost_all` | customer-min | Customer-minutes lost on the main bus: outage minutes times main-bus customer connections. | timeseries: supply_available; loads_meta: load_class |

## Grid

| Key | Unit | Definition | Source |
|---|---|---|---|
| `peak_kva` | kVA | Largest DT apparent power (net of PV). | timeseries: dt_kva |
| `peak_pu` | pu | Largest DT apparent power per unit of rating. | timeseries: dt_kva_pu |
| `losses_kwh` | kWh | DT copper (load) loss over the run: P_LL,rated x sum of K^2 x 0.25 h, with K = dt_kva_pu (IEC 60076-7 per-unit loading). The no-load loss is excluded: it is the same for every controller. Synthetic-load estimate; LV feeder line losses are not included (deferred to OpenDSS). NaN when the active thermal profile has no p_ll_rated_w. | timeseries: dt_kva_pu; config: thermal_profiles.<active profile>.p_ll_rated_w |
| `peak_import_kw` | kW | Largest net real-power import from the DT (net of PV). | timeseries: dt_p_kw |
| `hours_above_1pu_h` | h | Hours in which DT apparent power exceeds 1.0 pu. | timeseries: dt_kva_pu |
| `load_shifted_kwh` | kWh | Energy moved by SHIFT actions: sum of |consumption - BAU| over the run. | timeseries: shifted_kw |
| `flex_kwh_solar_window_kwh` | kWh | Energy consumed by controlled loads (EV sessions, pumps and opt-in circuits) between 09:00 and 16:00. | timeseries: flex_kw in renewable_window; config: tariff.solar_window_start/end |
| `pv_self_consumption_kwh` | kWh | PV energy used on site: PV output minus the reverse flow (PV exported when net import is negative). | timeseries: pv_kw, dt_p_kw |
| `renewable_aligned_kwh` | kWh | Renewable-aligned energy: flexible kWh in the solar window plus PV self-consumption over the run. | flex_kwh_solar_window_kwh + pv_self_consumption_kwh |
| `tod_energy_cost_inr` | INR | Time-of-day energy cost, grid and EV categories. Per step: EV kW at the EV price; the rest of net import (floored at zero) at the grid ToD price. Proxy, not a bill. | timeseries: dt_p_kw, ev_kw, tod_price_inr_kwh; tod_price(category=grid, ev) |
| `reverse_flow_h` | h | Hours with net real power below zero (PV export from the DT). | timeseries: dt_p_kw |
| `min_net_kw` | kW | Smallest net real power (most negative reverse flow). | timeseries: dt_p_kw |

## Network (LV feeder proxy, reverse flow, binding constraint)

| Key | Unit | Definition | Source |
|---|---|---|---|
| `reverse_flow_hours` | h | Hours with reverse flow: net export from the DT (reverse_flow_kw > 0). Same as reverse_flow_h, kept under the reverse-flow name used by the PV scenarios. | timeseries: reverse_flow_kw |
| `max_reverse_flow_kw` | kW | Largest net export from the DT (magnitude of the reverse flow). | timeseries: reverse_flow_kw |
| `voltage_violation_minutes` | min | Minutes in which the worst feeder voltage proxy is above network.voltage.v_max_pu or below network.voltage.v_min_pu. | timeseries: v_proxy_max_pu, v_proxy_min_pu; config: network.voltage.v_max_pu, v_min_pu |
| `pv_curtailed_kwh` | kWh | PV energy curtailed. Always 0 in v1: PV curtailment is not a control lever, and no run writes a curtailment column. | by construction (no PV curtailment action in v1) |
| `binding_constraint_share_thermal` | fraction | Fraction of steps in which 'thermal' is the binding constraint (smallest slack below dispatch.binding_tolerance). Steps are counted over the whole run; outage steps are 'none'. | timeseries: binding_constraint; config: dispatch.binding_tolerance |
| `binding_constraint_share_ageing` | fraction | Fraction of steps in which 'ageing' is the binding constraint (smallest slack below dispatch.binding_tolerance). Steps are counted over the whole run; outage steps are 'none'. | timeseries: binding_constraint; config: dispatch.binding_tolerance |
| `binding_constraint_share_reverse_flow` | fraction | Fraction of steps in which 'reverse_flow' is the binding constraint (smallest slack below dispatch.binding_tolerance). Steps are counted over the whole run; outage steps are 'none'. | timeseries: binding_constraint; config: dispatch.binding_tolerance |
| `binding_constraint_share_voltage_high` | fraction | Fraction of steps in which 'voltage_high' is the binding constraint (smallest slack below dispatch.binding_tolerance). Steps are counted over the whole run; outage steps are 'none'. | timeseries: binding_constraint; config: dispatch.binding_tolerance |
| `binding_constraint_share_voltage_low` | fraction | Fraction of steps in which 'voltage_low' is the binding constraint (smallest slack below dispatch.binding_tolerance). Steps are counted over the whole run; outage steps are 'none'. | timeseries: binding_constraint; config: dispatch.binding_tolerance |
| `binding_constraint_share_none` | fraction | Fraction of steps in which 'none' is the binding constraint (smallest slack below dispatch.binding_tolerance). Steps are counted over the whole run; outage steps are 'none'. | timeseries: binding_constraint; config: dispatch.binding_tolerance |

## Customer

| Key | Unit | Definition | Source |
|---|---|---|---|
| `curtailed_kwh` | kWh | Energy reduced below BAU by CURTAIL actions, integrated. | timeseries: curtailed_kw |
| `max_consecutive_interruption_min` | min | Longest continuous curtailment of any opt-in circuit (plant counter, carried across the run). | curtailment_by_load: max_continuous_min |
| `ev_completion_pct` | % | Share of eligible EV sessions (observed arrival to departure, not truncated) that received their full energy requirement. | summary.json: ev_completion_pct (session_metrics.ev_summary) |
| `ev_eligible_sessions_n` | count | Eligible EV sessions in the completion denominator. | summary.json: ev_eligible_sessions |
| `ev_unmet_kwh` | kWh | EV energy requirement not delivered by eligible sessions: requested minus delivered. | summary.json: ev_requested_kwh, ev_delivered_kwh |
| `pump_shortfall_h` | h | Pump run-hours missing against the daily target, summed over pump-days (days with a target). | pump_run_by_day: run_h, target_run_h |

## Fairness (opt-in circuits)

| Key | Unit | Definition | Source |
|---|---|---|---|
| `fairness_spread_min` | min | Largest minus smallest total curtailment minutes across opt-in circuits. | curtailment_by_load: curtailed_min; dispatch.fairness.indices |
| `fairness_worst_served_min` | min | Total curtailment minutes of the most-curtailed opt-in circuit. | curtailment_by_load: curtailed_min; dispatch.fairness.indices |
| `fairness_jain_index` | - | Jain fairness index of per-circuit curtailment minutes: 1 is equal, 1/n is one circuit taking everything. NaN when total opt-in curtailment is below dispatch.fairness_min_curtailment_kwh (see fairness_reason). | curtailment_by_load: curtailed_min, curtailed_kwh; dispatch.fairness.indices |
| `fairness_gini_index` | - | Gini coefficient of per-circuit curtailment minutes: 0 is equal. | curtailment_by_load: curtailed_min; dispatch.fairness.indices |

## Forecast

| Key | Unit | Definition | Source |
|---|---|---|---|
| `forecast_coverage_pct` | % | Share of steps where the realised BAU net kVA lies inside the controller's p10 to p90 band for that step. | timeseries: fc_p10_kva, fc_p90_kva, bau_kva |
| `forecast_coverage_gap_pp` | pp | Achieved coverage minus the nominal 80 % of the p10 to p90 band (percentage points). | forecast_coverage_pct |
| `forecast_mean_width_kva` | kVA | Mean width of the p10 to p90 band. | timeseries: fc_p90_kva - fc_p10_kva |

## Commercial

| Key | Unit | Definition | Source |
|---|---|---|---|
| `verified_flex_kwh` | kWh | Verified flexibility energy: BAU minus actual load-side net demand (BESS excluded), summed over the supplied steps in the top 10 % of BAU kVA. Can be negative: after an outage the plant delivers EV energy deferred by the outage at charger power, which the BAU profile does not model (seen in no_control outage runs). | timeseries: bau_p_kw, dt_p_kw, bess_p_kw, bau_kva, supply_available |
| `verified_flex_mean_kw` | kW | Mean BAU-minus-actual load-side demand over the same top-10 % steps. | as verified_flex_kwh |
| `verified_flex_steps_n` | count | Steps in the top-10 % BAU set. | as verified_flex_kwh |

## Reasons for NaN values

| Key | Unit | Definition | Source |
|---|---|---|---|
| `network_reason` | text | Why network and binding-constraint metrics are NaN, or 'available'. | timeseries |
| `forecast_reason` | text | Why forecast metrics are NaN, or 'available'. | timeseries |
| `circuit_reason` | text | Why max-interruption metrics are NaN, or 'available'. | curtailment_by_load |
| `fairness_reason` | text | Why fairness metrics are NaN, or 'available'. Below dispatch.fairness_min_curtailment_kwh total curtailment the indices are undefined and the reason states the threshold. | curtailment_by_load: curtailed_kwh |
| `ev_reason` | text | Why EV completion metrics are NaN, or 'available'. | summary.json |
| `losses_reason` | text | Why losses_kwh is NaN, or 'available'. | config: thermal_profiles.<active profile>.p_ll_rated_w; timeseries: dt_kva_pu |
| `pump_reason` | text | Why pump shortfall is NaN, or 'available'. | pump_run_by_day |
| `connection_reason` | text | Why connection-based reliability metrics are NaN, or 'available'. | loads_meta |

## Comparison (`compare(run, baseline)`)

For each numeric metric above: `<key>_delta` (run minus baseline, same unit) and `<key>_pct`
(100 x delta / |baseline|). `peak_import_reduction_kw` is baseline peak import minus run peak import.

## Not computed

