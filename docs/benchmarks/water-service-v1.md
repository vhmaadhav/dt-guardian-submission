# Water service v1 · protocol fixed before evaluation

**Question.** Can a meter or forecast reduce missed water collections compared with the stronger of a timer and a local level rule? This internal simulation uses previously available Lucknow weather. It cannot establish field performance or market prevalence. No sealed outage or dispatch data enter this study.

## Design

Use 13 contiguous seven-day blocks beginning 1 April 2024 for development and the corresponding blocks beginning 1 April 2025 for internal evaluation. Seeds are 20261224 + 100 × (year − 2024) + one-based week. Use the existing Lean Core pump-only configuration, existing PV and fixed demand generators, four identical 3.7 kW starters and scaled rural interruptions. No communications or meter failures, timeouts, manual interventions, discretionary household loads, battery or EVs. Critical service is identical by construction because the grid sequence and fixed loads are common, and there is no island supply. The mixed site is outside this comparison.

Every week has eight equally weighted alternatives from [the assumptions](../../config/water_service.yaml). Test 80%, 90%, 100% of transformer rating and no upstream limit, each with two or six full-flow hours of capacity per tank. These settings describe designed stress cases. Neither the import instruction nor the draw schedule comes from a field operator. The 13 blocks are the resampling units. Adjacent weeks may remain correlated.

- Start each lane with two full-flow hours. At the start of each interval, draw two hours if due. Morning deadlines are 07:30, 08:00, 08:30 and 09:00 IST by lane, then ten hours later. Count any short delivery immediately. Add only realised pumping, log spill, carry stock across midnight and reset daily runtime. No conversion to litres.
- Pump only 05:00–22:00, at most four hours per lane per day, with a full-tank stop. Interruption or operator veto blocks delivery. Resolve conflicting requests by fixed lane ID under a common electrical interlock. Keep fixed-load violations, report them separately and never shed homes. Limit apparent forward import, check reverse flow thermally and update the same transformer thermal model at three-minute substeps. Initialise at steady state with the opening fixed net power.
- Report realised PV, direct consumption, export, grid import and offline PV separately. Charging and discharge are zero. Clock-window kWh between 09:00 and 16:00 measure timing. Copper losses use squared apparent load. Timestamp, weather, gross P and Q, PV, tariff, supply, seed and assumptions enter the matched-world digest.

## Frozen alternatives

| ID | Policy |
|---|---|
| A | Incumbent blocks, lanes 1–2 at 05:00–09:00 and lanes 3–4 at 18:00–22:00. |
| B | Resumable daytime timer, eligible from 09:00 to closing. |
| C | Start on a draw or low tank, continue refilling until full, daily runtime is used or remaining needs are covered. No meter input. |
| D | Same service rule, restrict starts by measured P and Q to the lower of the import allowance and 90% of rating. |
| E | Same restrictions as D. Estimate future feasible starter slots, divided across four lanes. Defer a discretionary start when fewer than four fit now and projected slack exceeds one hour. |
| E_model | Evaluation-only ablation of E replacing gross kW persistence with the median neighbourhood model prediction. |

C–E rank by remaining deadline slack, then higher cumulative unmet flow in this week, then ID. C requests all eligible lanes. Only metered policies truncate this queue before the common interlock. Forecasts are issued at midnight. Use previous-day observed gross demand, retaining the prior forecast for missing readings, with a cold start of 75% of rating. Carry that history between weeks. Reactive demand and PV restart each week at 35% of rating and zero respectively and use yesterday's observations where supplied. E_model trains on 2024 only. Its adapter restricts observations to times before issue and uses a causal fallback with insufficient history. No future outages or realised future solar are available to the policies.

Choose B or C and independently D or E by least total misses on development, breaking ties by lower pump tariff bill then ID. Freeze this pair and input hashes before evaluation. Retain all eight settings in the primary comparison. No exclusions. Actual PV gives 520 evaluation policy-weeks plus 104 model cases. The frozen pair receives another 416 cases under zero PV and a smooth 06:00–18:00 half-sine with the same potential daily energy. Equal energy is an offline intervention only. Save a detailed illustrative trace for week 1, short tanks, 80% allowance, actual solar, both frozen arms.

## Decision

Count misses over all scheduled windows, 56 per policy-week. Require all of the following for a premium.

1. At least 20 rival misses across at least six weeks. An empty baseline gives no relative estimate.
2. At least 20% fewer misses and at least two percentage points improvement.
3. Positive lower endpoint of the two-sided 95% percentile interval of rival minus candidate rates. Resample 13 paired weeks 10,000 times with seed 20261224. Keep all settings together. Publish leave-one-week-out differences.
4. Zero controller-caused violations, no worse aggregate unmet volume or worst lane, and no candidate tank ending below opening inventory in any case. Publish terminal failures on both sides, even on ties.

For a solar variability claim also require the lower endpoint of the paired actual-minus-smooth advantage interval to exceed zero using the same week draws. Zero PV tests general scheduling. Other comparisons are diagnostic. Any execution error invalidates the run. Retain failure logs. No reranking on evaluation.

## Reproduction

The initial one-week prototype took 2.53 s for 40 cases locally. Budget roughly two minutes plus model training and contention for the full comparison. Use Python 3.12 and a clean checkout at the evaluation manifest commit. Use fresh output paths. The development selection must match the tracked lock.

```bash
.venv/bin/python scripts/eval_service.py --split dev --out outputs/water-dev
cmp outputs/water-dev/selection.json config/service_lock.json
.venv/bin/python scripts/eval_service.py --split evaluation --out outputs/water-evaluation
.venv/bin/python scripts/build_water_dashboard.py --study outputs/water-evaluation --out outputs/water.html
```

The runner stores versions, Git revision, input and output hashes in each manifest. Decisions and scores are deterministic for the recorded environment. Runtime and Git metadata may vary.
