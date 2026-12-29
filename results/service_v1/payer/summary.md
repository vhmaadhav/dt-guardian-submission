# Payer checks for one transformer

Synthetic sensitivities in INR. No contracted payer, subsidy, price quote or payback estimate.
The model assumes a DISCOM pays for equipment and support. A pump account retains any
bill change except the assumed share transferred to the funder. A positive gap needs funding.

## Pump controls

Installed programmable starters, maintenance and staffing are common. D and E add an
integrated gateway and SIM. See costs.csv for the unpriced equipment and labour.
Unpriced items common to both arms cancel only under an equal-cost assumption.

| Arm | Annual priced subtotal, low | Central | High |
|---|---:|---:|---:|
| B | 8,934 | 23,400 | 60,360 |
| C | 8,934 | 23,400 | 60,360 |
| D | 10,082 | 26,188 | 65,748 |
| E | 10,082 | 26,188 | 65,748 |

Actual-PV replay over 91 calendar days. Each week averages alternative site profiles
and allowances. A star marks the supplied frozen rival. These figures use central
costs and zero persistence beyond the replay. Each gap covers a full year of priced
costs, with only the observed period's estimated credits. Gap per gain uses the
funder gap. A tie or reversal has no ratio. Complete incremental prices remain unknown.

| Change | Extra fills | Share | Pump keeps | Funder gap | Gap per gain | Gap/hh/month¹ |
|---|---:|---:|---:|---:|---:|---:|
| C → D ★ | 0.125 | 0% | 374.39 | 2,781.55 | 22,252.37 | 0.74 |
| C → D ★ | 0.125 | 50% | 187.20 | 2,594.35 | 20,754.81 | 0.69 |
| C → D ★ | 0.125 | 100% | 0.00 | 2,407.16 | 19,257.24 | 0.64 |
| B → D | 59.000 | 0% | 1,127.01 | 2,796.05 | 47.39 | 0.74 |
| B → D | 59.000 | 50% | 563.50 | 2,232.54 | 37.84 | 0.59 |
| B → D | 59.000 | 100% | 0.00 | 1,669.04 | 28.29 | 0.44 |

¹ Positive shortfall spread across connected households for scale only.
No resident fee is proposed. The pump tariff uses realised pump energy. Changes
may include different delivered quantities. Loss credits use the grid tariff proxy.
See service.csv for all three price cases and 0%, 50%, 100% persistence of daily
energy and service differences outside the observed period. No service gate or
funding decision follows from this table alone.

## Archived check against no control

Repeating one hot day 365 times gives the following historical funding gaps.
The proxy energy denominator does not measure additional water service.

- At 0% transfer, INR 25,697.51/year or INR 7.61/proxy kWh.
- At 50% transfer, INR 16,480.34/year or INR 4.88/proxy kWh.
- At 100% transfer, INR 7,263.18/year or INR 2.15/proxy kWh.

## Separate clinic and telecom storage sensitivity

New LFP at 30 kWh nameplate and 15 kW inverter
delivers up to 24.225 kWh AC before recharge from maximum charge.
Central installed cost is INR 580,375. See storage_costs.csv for
the ten-year sensitivity including replacements and maintenance. Throughput comes
from the assumptions register. Site wiring, design, insurance and inspection are unpriced.

Three synthetic days at 28–40 °C with unannounced 00:00–06:00 outages.
All storage arms begin at maximum charge. Compare none with reserve_only for equipment
with basic recharge. Compare reserve_only with reserve_flex for incremental control.
The passive arm cannot recharge. Withhold paired gains if final charge falls short.

| Policy | Critical shortfall kWh | End kWh DC | Grid kWh to restore | Peak kVA |
|---|---:|---:|---:|---:|
| none | 144.30 | 0.00 | 0.00 | 250.81 |
| passive | 120.07 | 3.00 | 26.84 | 250.81 |
| battery_only | 97.27 | 15.00 | 14.21 | 243.64 |
| reserve_only | 71.62 | 28.50 | 0.00 | 250.81 |
| reserve_tariff | 71.62 | 28.50 | 0.00 | 229.63 |
| reserve_flex | 71.62 | 28.50 | 0.00 | 238.01 |

Storage with basic recharge avoided 72.675 kWh of critical shortfall.
Adaptive control avoided a further 0.000 kWh relative to that recharge rule.
These figures cover this stress case only. No payment for avoided shortfall is assumed.
