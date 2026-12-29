# Water delivery at collection deadlines

**evaluation** · synthetic loads, tanks, interruptions and limits on Lucknow reanalysis. 1040 policy-weeks. Primary comparison D versus C. No battery or EV yard.

## Actual solar input

| Arm | Misses / windows | Unmet flow h | End debt h | Mean peak kVA | Mean copper loss kWh |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 2673 / 5824 | 3318.25 | 442.25 | 212.23 | 156.96 |
| B | 540 / 5824 | 811.25 | 161.25 | 211.27 | 158.21 |
| C | 69 / 5824 | 131.25 | 237.50 | 211.19 | 158.38 |
| D | 68 / 5824 | 131.00 | 284.25 | 211.02 | 158.30 |
| E | 68 / 5824 | 131.00 | 284.25 | 211.02 | 158.30 |
| E_model | 68 / 5824 | 131.00 | 284.25 | 211.02 | 158.30 |

A = incumbent, B = timer, C = local tank rule, D = meter, E = persistence, E_model = evaluation-only load-model ablation (causal fallback at cold start).

## Matched comparison

Positive differences favour the candidate. 95% percentile intervals resample weeks, retaining both profiles and all caps.

- actual · D versus C · +0.017 pp [+0.000, +0.052] · failed enough_events, material, paired_interval, terminal
- smooth · D versus C · +0.017 pp [+0.000, +0.052] · failed enough_events, material, paired_interval, terminal
- zero · D versus C · +0.034 pp [+0.000, +0.103] · failed enough_events, material, paired_interval, terminal
- D_vs_B · D versus B · +8.104 pp [+7.109, +9.289] · failed terminal
- D_vs_C · D versus C · +0.017 pp [+0.000, +0.052] · failed enough_events, material, paired_interval, terminal
- E_vs_D · E versus D · +0.000 pp [+0.000, +0.000] · failed enough_events, material, paired_interval, terminal
- E_model_vs_E · E_model versus E · +0.000 pp [+0.000, +0.000] · failed enough_events, material, paired_interval, terminal

## Interpretation

Each case has 56 lane deadlines over seven days. Volumes use equivalent pump-hours. End debt is measured against two hours per tank. Peaks include infeasible fixed loads. No controller is permitted to shed a home. Full details are in pairs.csv and scores.json.

The same weather weeks recur across arms and stress settings. These are internal simulations, not independent field trials. A service pass alone does not establish a renewable mechanism or an economic return. See docs/benchmarks/water-service-v1.md.
