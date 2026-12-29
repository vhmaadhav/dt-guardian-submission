# Water delivery at collection deadlines

**dev** · synthetic loads, tanks, interruptions and limits on Lucknow reanalysis. 520 policy-weeks. Primary comparison D versus C. No battery or EV yard.

## Actual solar input

| Arm | Misses / windows | Unmet flow h | End debt h | Mean peak kVA | Mean copper loss kWh |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 2827 / 5824 | 3660.00 | 427.50 | 212.62 | 152.07 |
| B | 807 / 5824 | 1330.50 | 194.75 | 211.65 | 153.20 |
| C | 328 / 5824 | 643.25 | 252.25 | 211.59 | 153.38 |
| D | 328 / 5824 | 643.25 | 294.50 | 211.35 | 153.32 |
| E | 328 / 5824 | 643.25 | 294.50 | 211.35 | 153.32 |

A = incumbent, B = timer, C = local tank rule, D = meter, E = persistence, E_model = evaluation-only load-model ablation (causal fallback at cold start).

## Matched comparison

Positive differences favour the candidate. 95% percentile intervals resample weeks, retaining both profiles and all caps.

- actual · D versus C · +0.000 pp [+0.000, +0.000] · failed enough_events, material, paired_interval, terminal
- D_vs_B · D versus B · +8.225 pp [+6.525, +10.045] · failed terminal
- D_vs_C · D versus C · +0.000 pp [+0.000, +0.000] · failed enough_events, material, paired_interval, terminal
- E_vs_D · E versus D · +0.000 pp [+0.000, +0.000] · failed enough_events, material, paired_interval, terminal

## Interpretation

Each case has 56 lane deadlines over seven days. Volumes use equivalent pump-hours. End debt is measured against two hours per tank. Peaks include infeasible fixed loads. No controller is permitted to shed a home. Full details are in pairs.csv and scores.json.

The same weather weeks recur across arms and stress settings. These are internal simulations, not independent field trials. A service pass alone does not establish a renewable mechanism or an economic return. See docs/benchmarks/water-service-v1.md.
