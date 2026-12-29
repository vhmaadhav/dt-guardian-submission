# Which pump controller deserves a trial?

**Start with a local tank-level rule in a read-only trial. Keep the timer as the reference.** With 5,824 scheduled collections per policy, the timer missed 540. The local rule missed 69. Adding a meter prevented just one more miss. Forecasting prevented none beyond the meter. The meter also left less water for the next week. There is no case here for charging a premium or promising reliable water delivery.

[Open the offline Hindi and English replay](../results/service_v1/water-replay.html) · [Protocol](benchmarks/water-service-v1.md) · [All cases](../results/service_v1/pairs.csv) · [Scores](../results/service_v1/scores.json) · [Who pays](../results/service_v1/payer/summary.md)

## The first replay day explains the problem

On 1 April both controllers met all eight collections. Each pumped eight hours in total. The other eight hours of water came from opening inventory. All four tanks ended empty. Switch to 2 April and both controllers pump the maximum 16 hours, meet every draw and still finish empty.

**Why recovery is hard.** Each lane can pump at most four hours daily and faces two draws of two hours each. Once a lane spends its reserve, pumping alone cannot restore it while meeting every subsequent draw. This is a limit of the designed assumptions. Check actual flow, demand and permitted recovery time before changing the control algorithm. A starter cannot manufacture extra capacity.

## What the comparison measures

Every 15 minutes the simulator takes the water due at that moment, records a miss for any short delivery, then adds only water actually pumped. The unit is one hour at full pump flow. The model carries stock across midnight. It checks each tank against its opening two hours at week end. A tank can meet today's deadline by spending tomorrow's water.

Four pumps serve four lanes. Each lane has two daily deadlines. The 13 weeks of 2025 Lucknow reanalysis each appear under eight alternatives, two tank sizes crossed with four import allowances. That makes 104 seven-day cases and 5,824 deadlines per policy. These are **synthetic stress cases** with common fixed demand and a common electrical interlock. They represent 91 calendar days. No customer records, field measurements, household control, battery or EV yard enter this comparison.

| Policy | Missed deadlines | Worst lane misses out of 1,456 | Unmet flow hours | Cases ending short out of 104 |
|---|---:|---:|---:|---:|
| Incumbent time blocks | 2,673 | 1,004 | 3,318.25 | 97 |
| Day timer B | 540 | 184 | 811.25 | 32 |
| Local tank rule C | 69 | 18 | 131.25 | 44 |
| Meter-aware D | 68 | 17 | 131.00 | 61 |
| Persistence E | 68 | 17 | 131.00 | 61 |
| Load model variant | 68 | 17 | 131.00 | 61 |

**Primary finding.** The [2024 development run](../results/service_v1/development/scorecard.md) selected C and D before evaluation. D improved the miss rate by 0.017 percentage points, 1.45% relative. The paired 95% interval was 0.000 to 0.052 points. Only three weeks had any C misses. Remove week 4 and the advantage disappears. The only extra fill was in the short-tank, 90% limit case. Both arms still had 48 misses in week 13. D ended 284.25 flow hours below target across cases against 237.50 for C. It failed the minimum event spread, material benefit, uncertainty and end-stock checks.

**Secondary comparison.** C recorded 471 fewer misses than B, an 87.2% reduction and 8.09 percentage points with a paired 95% interval of 7.09 to 9.27 points. But C ended below opening stock in 12 more cases than B. No arm should be sold as a proven service improvement. Prioritise understanding the short tanks, where 37 of C's 44 end-stock failures occurred. Check whether permitted pump hours allow recovery after a late interruption. A simulation that resets every week cannot answer how deficits accumulate over a season.

**Electrical and solar checks.** Each arm retained 5,972 intervals of infeasible fixed demand across the alternatives. None caused an additional recorded hard-limit breach. D's mean weekly peak was 211.02 kVA against 211.19 for C on a 200 kVA transformer. The controller cannot solve overload from fixed demand alone. The [actual-minus-smooth advantage](../results/service_v1/solar_contrast.json) was zero. With PV removed D prevented two misses versus C. The study offers no evidence of a special advantage during renewable variability. D and C consumed the same total PV locally despite different clock-window profiles versus the timer.

## Price the decision

- With no transfer of pump-account savings and no extrapolation beyond the 91 days, D adds ₹2,788 in annual priced costs versus C. Modelled loss savings reduce that by ₹6.45. The proposed utility funder still needs **₹2,781.55 per transformer**, plus unpriced items. The pump account retains ₹374.39. D pumped 5.81 fewer hours on average per site over the period, so a lower bill cannot all be credited to efficiency.
- The single extra fill over eight alternative sites is 0.125 per average site. The resulting ₹22,252 per extra fill is an unstable sensitivity. With the service checks failed it cannot support a procurement decision. The [payer table](../results/service_v1/payer/service.csv) includes sharing and off-season alternatives. No subsidy is committed.
- B and C each have a ₹23,400 annual **priced subtotal**. C's stock sensing is unpriced. C reduced the modelled pump bill by ₹752.61 per average site versus B, while copper losses rose 2.23 kWh. Obtain two installed estimates before comparing full costs. The [cost register](../results/service_v1/payer/costs.csv) marks missing items.
- [Separate storage stress test](../results/service_v1/payer/storage_replay.csv) using three synthetic days with 18 hours of interruptions. No storage left 144.30 kWh of critical demand unmet. A 30 kWh battery with simple maximum recharge left 71.62 kWh. The adaptive rule left the same 71.62 kWh. Both finished at their initial 28.5 kWh DC. The central ₹580,375 installed sensitivity covers 15 kW and 24.225 kWh deliverable AC per full discharge. Local site work and revenue remain unknown.

## Inspect the evidence

The replay shows the predetermined first week, short tanks and 80% allowance. Select **All weeks** for the timer and all five other policy outcomes. Change dates and policies for the recorded pair. Compare delivered hours, shortfalls, starting stock and operator exceptions. Log a simulated SMS, switch days and return to record an operator decision. These are temporary rehearsal notes. The recorded deliveries never change and no messages leave the browser. The simulator separately tests a real veto in the action path.

Run the following in this branch with project dependencies installed.

```bash
.venv/bin/python -m pytest -q tests/experiments/test_service_bundle.py
.venv/bin/python scripts/build_water_dashboard.py --study results/service_v1 --out outputs/water.html
.venv/bin/python scripts/payer_report.py --pairs results/service_v1/pairs.csv --rival C --candidate D --storage --out outputs/payer-check
```

Use a fresh output path for the payer command. To regenerate the study, follow the [protocol](benchmarks/water-service-v1.md) in a clean checkout of **8e039af**, the exact [evaluation revision](../results/service_v1/manifest.json). The lock covers Python sources beyond this experiment. Subsequent fixes to reserve draws and empty forecast windows change those hashes, so the runner intentionally rejects evaluation at later revisions. The saved bundle remains verifiable here. The optional model emitted warnings about empty observation windows during outages. Issued forecasts passed the finite-value guard. The updated mean keeps empty windows missing without emitting warnings. A comparison of 645 synthetic cases preserved every feature, reference and scale value. No evaluation was repeated. All 1,040 policy-weeks are present. The primary comparison needs no forecast.

## What remains before a stronger claim

1. Measure pump flow, tank volume, opening stock, permit hours and actual missed draws with operator permission. Agree the minimum end reserve and cancellation contact with residents.
2. Price the level sensors, installation, protection, metering, integration, training and recurring support. Identify the paying account in writing. No quotes or endorsements have been obtained.
3. Design a new prospective comparison with continuous stock, including a recovery period and an early timer. Freeze it before testing on different dates. Keep the v1 loss visible.
4. Verify hosting for the replacement film and the source repository. No prior submission was altered and no physical switching was attempted.

## P0 implementation record

| Plan item | Delivered | Remaining boundary |
|---|---|---|
| T01 | Corrected claims, figures, 14-slide deck, solution brief, film, captions and regression checks | Film and source links still need signed-out verification. |
| T02–03 | Per-lane water balance, missed draws, bilingual schedule, operator exceptions, simulated request and decision log | Uncalibrated flow and offline rehearsal only. |
| T04 | Common electrical interlock, fixed-demand exceptions and separate realised energy flows | No independent phase or field validation. |
| T05–07 | Five policies, a forecast ablation, frozen development selection, one evaluation, weekly uncertainty and solar controls | Pump-only scope. The mixed EV study was optional and excluded. The service claim failed. |
| T08–09 | Itemised cost ranges, beneficiary and payer ledgers, competing controls and sharing sensitivities | Missing local quotes prevent a complete cost comparison. |
| T10 | No-storage and maximum-recharge controls, usable energy and final charge checks | One synthetic stress case cannot establish annual savings. |
