# DT Guardian | Reserve scheduling evidence

**AI-assisted analysis and code.** Synthetic loads, demand, faults, outages and equipment. Weather data by [Open-Meteo.com](https://open-meteo.com/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), ERA5 reanalysis for Lucknow, India. The simulator converts irradiance to estimated rooftop power. All times are IST.

## What changes after setting aside the same reserve?

Each mean covers twelve three-day cases with two imposed 2–4 h interruptions per day, separated by 15–60 min. Each case has a 200 kVA transformer, four 3.7 kW pumps, vehicle charging, clinic and telecom loads and a 30 kWh, 15 kW battery. Each pump has a four-hour daily runtime target. Modelled runtime alone cannot establish water delivery, lane fairness or collection success.

| Policy | Critical shortfall kWh | Missed pump-hours | Unmet EV kWh | Peak kVA | Final battery kWh | Energy proxy ₹ |
|---|---:|---:|---:|---:|---:|---:|
| Reactive peak shaving · battery_only | 76.56 | 13.67 | 2.76 | 232.08 | 11.21 | 51,402.87 |
| Simple recharge · reserve_only | 47.80 | 13.67 | 2.76 | 241.21 | 28.50 | 51,779.45 |
| Recharge and tariff timing · reserve_tariff | 47.80 | 19.17 | 32.29 | 222.63 | 28.50 | 51,073.38 |
| Local scheduling · reserve_flex | 47.80 | 0.00 | 1.59 | 229.84 | 28.50 | 52,041.94 |

Local scheduling minus each comparator, calculated within cases before rounding. Brackets show descriptive 95% percentile intervals for the mean. Negative shortfall means better service.

| Measure | Versus simple recharge | Versus recharge and tariff |
|---|---:|---:|
| Critical shortfall kWh | 0 [0, 0] | 0 [0, 0] |
| Missed pump-hours | −13.67 [−15.50, −11.88] | −19.17 [−23.08, −15.33] |
| Unmet EV kWh | −1.16 [−2.70, −0.03] | −30.69 [−40.66, −20.32] |
| Peak kVA | −11.38 [−12.93, −10.12] | +7.20 [+5.79, +8.81] |
| Maximum hot spot °C | −3.82 [−4.34, −3.20] | +2.07 [+1.58, +2.63] |
| Energy proxy ₹ | +262.49 [+222.14, +306.90] | +968.56 [+824.08, +1,106.97] |

Pump deficits fell against both controls in all 12 cases. EV shortfall improved in 4 cases against simple recharge and 11 against tariff, with ties elsewhere. The tariff comparator had a lower peak in all 12 cases. Its lower energy cost also reflects reduced delivery. The proxy prices EV charging separately and applies assumed time-of-day rates to remaining net imports. It cannot establish savings or price a storage purchase.

### Checks on what the scores omit

- All three reserve policies ended each clustered case at 28.5 kWh. No extra pumping occurred. Each run scored 40 complete EV sessions and excluded 20 crossing a boundary. These excluded sessions requested a mean 100.51 kWh per run. Simple, tariff and local delivered 74.13, 58.80 and 83.06 kWh respectively within the observation window. Their eventual completion is unknown.
- Peaks exceeded the 200 kVA nameplate in 12, 10 and 11 cases respectively. All three recorded zero minutes over the combined model criterion, which checks hot spot, top oil and current at interval ends. The model does not establish field safety. Local scheduling logged seven insufficient-flexibility events, all in clustered_04.
- Solar-window flexible consumption averaged 144.92, 227.32 and 382.41 kWh respectively over 09:00–16:00. All three used the same simulated PV energy on site, 339.91 kWh per case. The two quantities overlap. No incremental solar absorption or carbon reduction follows from changing the time of demand.

## Replay two decisions in clustered_06

This example spans 20–22 June 2025. In [trace.json](trace.json), the array index starts at zero. The simulator hides future supply and replaces future PV, demand and ambient signals with current values. A connected driver declares the energy request and parking windows. Published tariff hours remain known. Local scheduling ignores the forecast. It uses current thermal state, the previous interval's meter, consent, deadlines and past interruptions. Actions expire after 15 minutes.

**Day 1, 10:00 · index 40.** Solar output was 10.11 kW. The prior meter read 144.97 kVA. Removing the previous 33.5 kVA of commands gave an approximate 111.47 kVA base. The one-hour thermal calculation capped total loading at 300 kVA, leaving an estimated 188.53 kVA before new commands. The model permits up to 1.5 times nameplate for this calculation. No field clearance follows from that estimate.

The local rule charged at 15 kW and continued pumps 1–4 at 3.7 kW each. Each still needed three hours by 22:00. Its recorded reason was “schedule within measured thermal margin (pump setpoint contribution)”. Actual loading reached 143.95 kVA. Both comparators charged at 15 kW with pumps idle and reached 125.81 kVA. On day one simple recharge missed seven pump-hours, tariff timing missed ten and local scheduling missed zero.

**Day 3, 15:30 · index 254.** Grid service returned after a cut from 13:00. A stale 0 kVA reading from the outage made the local estimate of 300 kVA available unreliable. Solar output was 11.53 kW. All three charged at 15 kW and ran no pumps or EV charging. Tariff and local had met all four daily targets. Simple recharge still had pumps 3 and 4 scheduled for evening. The battery command was “replenish critical reserve”. The 3.75 kWh input added 3.5625 kWh after charging losses, raising stored energy from 7.51 to 11.08 kWh. Actual loading reached 140.35 kVA.

Supply failed again at 15:45 until 18:00, unknown to the controllers at 15:30. The critical bus still lacked 10.28 kWh over that interruption. All three recorded 65.94 kWh of critical shortfall over this example. The respective three-day pump deficits were 13.50, 19.00 and 0.00 h. These differences cannot be attributed to the single restoration interval.

**Separate alert · clustered_04, 31 May 2024, 05:00.** The first of seven alerts flagged EV-05, EV-02 and EV-04. Remaining charging time was insufficient even with spare transformer capacity. Actual loading was 168.23 kVA. The proposed operator response is to check commitments, warn the affected drivers, and ask the utility for support if service cannot be restored locally. No message or switching command leaves the demo. In a separate communications failure case, a pump reverted to its original schedule and local scheduling ran one extra pump-hour.

## Where the result changes

Each row below reports twelve separate three-day cases per family. Each cell gives simple recharge / recharge with tariff timing / local scheduling. The legacy family has no storage or cuts, so the recharge commands have no effect.

| Family | Critical shortfall kWh | Missed pump-hours | Unmet EV kWh | Peak kVA | Cases over 120 °C |
|---|---|---|---|---|---|
| Sampled outages, 10 cases interrupted | 0.64 / 0.64 / 0.64 | 1.42 / 0 / 0 | 0 / 0 / 0 | 229.39 / 209.67 / 211.65 | 0 / 0 / 0 |
| One 4–8 h interruption daily | 73.68 / 73.68 / 73.68 | 11.29 / 17.17 / 0 | 3.13 / 35.40 / 2.43 | 235.86 / 217.33 / 225.28 | 0 / 0 / 0 |
| Legacy hot transformer | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0.36 | 260.74 / 239.93 / 231.77 | 11 / 6 / 6 |

In sampled cases local and tariff scheduling tied on both service measures. In legacy cases local scheduling left more unmet charging demand. Six legacy cases crossed the hot-spot criterion under local control. The reported counts describe designed stress cases and cannot estimate field failure rates.

## Why backup alone cannot distinguish controllers

Across the four study families and eight named checks, all three reserve policies attained the battery-model lower bound in all 36 interrupted worlds out of 56. Reactive peak shaving attained it in 14. The bound assumes charging whenever grid supply permits and ignores network constraints. It includes initial energy, power limits, losses, automatic critical-bus islanding and partial recharge opportunities.

The separate fixed schedule imposed six hours of cuts each day, 18 hours over three days. All nine archived arms had the same 30 kWh battery. Critical shortfall was 121.15 kWh with no control, 86.47 with reactive peak shaving and 56.67 with the archived optimiser, which could see 24 hours of future supply. Simple maximum recharge matched 56.67 without future supply. In another 40 matched draws of that fixed schedule, simple recharge and the historical optimiser tied on critical shortfall in all 40. None of these comparisons establishes a unique optimisation advantage or uninterrupted critical service.

## Verification and source map

From the extracted review root run the following command with Python 3.12. It needs only the standard library, no Git history or network.

```sh
python3 -I -S scripts/review_reserve.py
```

The command checks archived hashes and complete pairs, recomputes means, differences and all 108 intervals, reconciles the 40 draws and checks the 288-step traces against the study. The bootstrap uses 10,000 whole-world resamples within each family. Each line of [resamples.txt](resamples.txt) encodes twelve indices into the sorted world list as single hex digits, generated by NumPy with seed 20261219. Absolute differences below 1e−7 count as ties. Intervals quantify resampling within the design only.

| Claim | Original file and row, including CSV header | Source revision |
|---|---|---|
| Paired means, costs and omissions | results/reserve/samples.csv lines 178–225, family clustered | be0518e |
| Intervals and signs | results/reserve/paired.csv lines 92–109, local minus respective control | be0518e |
| Other families and alerts | samples.csv lines 34–177, 197 and 33 under results/reserve | be0518e |
| Restoration and pump decision | results/reserve/worlds.json case clustered_06, samples.csv lines 203–205, trace.json indices 40 and 254 | be0518e archive, 1a3e314 simulator |
| Battery lower bound | results/reserve/samples.csv lines 2–225, filter outage_min above zero | be0518e |
| Fixed schedule, 30 kWh battery | scenarios/outage_6h_30kwh_busbar.yaml, results/headline.csv lines 83–91, reserve samples lines 14–17 | afa9e2d and be0518e |
| Forty fixed-schedule draws | results/reserve/replay.csv lines 2–41 matched to results/mc/draws.csv and samples.csv by sample and seed | 83d8c30 and d7223d4 |

**Reconstruction limit.** The four archived policies share an exact input hash within each world. The three locally regenerated policies also share an exact input hash with each other. For clustered_06 the archived Linux fingerprint begins 11ecfc8f, the macOS reconstruction 38f3713f and the Windows reconstruction 0522b97b. The cause of the byte differences remains unresolved. The archive used NumPy 2.5.5 and pandas 3.1.2, while both reconstructions used NumPy 2.5.4 and pandas 3.0.6. Both matched all 25 numeric fields in each replayed row to 1e−7 absolute tolerance, including the separate alert case. The displayed actions are a reconstructed simulation. The original archive contains scores and scenarios without step-by-step actions.

For a fresh reconstruction with the project dependencies installed, run the commands below. They regenerate only the derived review files and recheck all original scores. The independent simulator audit checks commands, permissions, energy, P/Q and thermal state. The standard-library check above separately reconstructs outage timing, lagged meter readings, pump runtime, battery and critical energy balances, peaks, solar use and tariff proxy from the exported trace. It permits 1e−5 for accumulated values rounded to eight decimal places. The alert extract contains one interval only.

```sh
PYTHONPATH=src .venv/bin/python scripts/review_reserve.py --write
PYTHONPATH=src .venv/bin/python -m pytest -q tests/submission/test_review_reserve.py tests/experiments/test_reserve_report.py
```
