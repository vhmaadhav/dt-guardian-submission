# Who would pay for one transformer?

**No purchase recommendation.** The team reports ₹0 direct prototype spending on hardware, compute and hosting. This excludes student time, existing AI subscriptions and API access, production and field work. Equipment figures below are partial installed estimates. No quote, partner, site or budget is confirmed.

## The replay needs the yard and the battery

All amounts are INR per transformer. Low and high move assumptions together. They are sensitivity cases. [Itemised costs](affordability.csv) include the following subtotals.

| Priced scope | Low | Central | High |
|---|---:|---:|---:|
| Four installed starter controls | 12,600 | 24,000 | 30,240 |
| Gateway including modem | 8,000 | 16,000 | 30,000 |
| **Pumps only, upfront** | **20,600** | **40,000** | **60,240** |
| SIM per year | 348 | 1,188 | 2,388 |
| Operator per year (0.025 / 0.05 / 0.10 full-time equivalent) | 4,074 | 9,000 | 21,336 |
| Maintenance per year | 3,600 | 12,000 | 36,000 |
| **Pumps only, annualised** | **10,082** | **26,188** | **65,748** |
| Funder cost per connected household per month | 2.67 | 6.93 | 17.39 |
| Add controls for 20 existing chargers | 322,000 | 380,000 | 560,000 |
| **Pump and yard controls, upfront** | **342,600** | **420,000** | **620,240** |
| Pump and yard controls, annualised | 42,282 | 64,188 | 121,748 |
| Add new 30 kWh DC battery system, upfront | 268,180 | 580,375 | 868,340 |
| **Mixed loads with storage, upfront** | **610,780** | **1,000,375** | **1,488,580** |
| Battery maintenance per year, rounded | 5,364 | 14,509 | 26,050 |
| Block replacements inside ten years | 0 | 1 at year 8 | 1 at year 6.67 |
| Battery alone, ten-year present cost | 301,308 | 876,465 | 1,379,005 |

Controls use upfront cost divided by ten plus recurring costs. ₹26,188 ÷ 315 households ÷ 12 months = ₹6.93. No resident fee is proposed. Both configurations assume timely access to an existing utility meter. The pump option excludes vehicle control and storage. The mixed-load estimate prices the endpoints that `reserve_flex` commands. It skips home circuits. One retrofit per vehicle and a starter capable of implementing simulated pump setpoints need site verification. The charger board reference assumes a 50-unit minimum order.

Storage is optional for the site and present in every clustered comparison. Centrally, ₹390,000 for the DC block + ₹117,000 for a 15 kW inverter + ₹10,000 isolation + ₹63,375 installation. The 10–95% charge window and 95% discharge efficiency permit at most 24.225 kWh AC from operating maximum. The storage sensitivity applies 1.5 cycles/day, 9.88% discounting, 2–3% annual maintenance and block replacement with installation, retaining the inverter and isolation. The historical second-life comparison uses different throughput. Comparing controllers on equal batteries cannot value buying storage.

**Price basis.** The register records equipment, connectivity and wage references accessed 21 Oct 2026, storage life and discount inputs reviewed 28 Nov 2026 and the payer review dated 24 Dec 2026. Staffing and upkeep are assumptions. Obtain two itemised site quotes covering meter access or retrofit and current transformers, data integration, tank sensors and level stops, compatible controls, wiring, protection, commissioning, training, cover, travel, software support, taxes, battery recharge, insurance and end-of-life costs. Unpriced items remain open in every case.

## The savings and the funding gap belong to different accounts

* **Pumps only.** In the historical one-day synthetic heat stress comparison against no control, repeating that day 365 times gives ₹18,434.33 in tariff proxy and ₹490.49 in loss value at ₹6.50/kWh. Even pooling both leaves **₹7,263.18 unfunded** centrally. With zero transfer, the proposed utility funder still needs **₹25,697.51** after the hypothetical loss credit. The tariff proxy covers aggregate imports. It cannot establish an actual pump bill. This exercise forecasts no annual savings.
* **Separate tank study.** Adding metering to local tank sensing costs ₹2,788/year centrally. Over 91 synthetic days, averaging eight alternative sites each week, the pump account keeps ₹374.39 and the utility receives ₹6.45 in modelled loss value. With no further benefit assumed, the incremental utility gap is **₹2,781.55/year** plus unpriced items. Keep the local rule as the cheaper comparator.
* **Proposed responsibilities.** The water operator keeps pump authority. The distribution utility (DISCOM) would fund shared controls, monitoring and upkeep. The yard owner would fund charger retrofits and retain any yard bill savings. A separately approved utility or energy-service owner would fund battery servicing and replacement for clinic and telecom users. No transfers, flexibility payments or peak credits are contracted. [Funding sensitivities](funding.csv) use positive gaps for unfunded cost.

## Proposed eight-week trial at one transformer

1. **Weeks 1–2.** Obtain written DISCOM permission, name a utility duty engineer and a water operator, agree retention and deletion dates, and record informed consent for collection logs. Use lane totals without resident names. Confirm an audited read-only feed of timestamped per-phase power and voltage, meter latency, pump flow, tank levels, interruptions and battery charge where fitted. Disable writes. The existing timer and operator stay in charge. Agree collection deadlines and reserve floors with residents.
2. **Weeks 3–8.** Compare shadow schedules with the existing timer and local tank rule on the same inputs. Log actual volumes and missed promises by lane separately from simulated outcomes. Carry tank stock across days. Record reserve breaches, peak kVA, missing or late readings, overrides and complaints. Residents can withdraw or report a missed collection at the pump desk or by voice call. The operator can veto any recommendation, stop logging and call the duty engineer about overloads or unavailable capacity.
3. **Stop or review.** Pause for withdrawn permission, a write attempt, unsafe conditions or a privacy incident. Withhold utility comparisons on missing or older-than-15-minute readings. After every outage or restoration, wait for a new reading that confirms the current supply state, even if the preceding reading is just 15 minutes old. Without timely access, retain only consented local logs and seek a retrofit price. Require at least 95% usable intervals, fewer modelled misses without worsening any lane, reserve or peak, and independent utility review before considering a further trial. Require quotes, a payer, fresh consent and engineering approval before any switching proposal.

[Access test](access.csv) exercises this proposed rule on 4,032 synthetic quarter-hours. No access and a 30-minute lag each block all comparisons. Six simulated restorations with 15-minute-old readings withhold six comparisons. A week missing leaves 83.33% coverage. Passing coverage alone never enables control. This tests the trial protocol only.

## Reproduce

From the source root with Python 3.12 and PyYAML, run `python scripts/review_economics.py`. Use `--write` to regenerate these CSVs. Inputs at `b243785e100ee3ce030410e0061bdbd8d81b9499` follow.

| Claim | Source and row selector |
|---|---|
| Prototype cash and roles | `docs/submission/build-cost.md` opening and `docs/ownership-and-fairness.md` owner table |
| Equipment match | `src/dtg/dispatch/reserve.py` ReserveFlex._requests and plan, `results/reserve/worlds.json` family clustered |
| Installed INR and operation | `config/assumptions.yaml` economics, pumps, ev_yard, neighbourhood, bess and bess_secondlife, `config/payer.yaml` lines |
| Storage INR | `results/service_v1/payer/storage_costs.csv` all three new-pack cases |
| Pump deficit | `results/lean_core_runs.csv` lean_core_pumps pair, `results/lean_core.csv` pumps and yard rows |
| Incremental funding | `results/service_v1/pairs.csv` actual solar C and D, `results/service_v1/payer/service.csv` zero share and zero offseason |
| Proposed data rule | `scripts/review_economics.py` meter_gate and access_cases, `tests/submission/test_review_economics.py` |
