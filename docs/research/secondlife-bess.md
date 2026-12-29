# Second-life BESS: cost evidence for the 30 kWh critical-bus battery (#181)

Research pass for the second-life sensitivity (`src/dtg/experiments/secondlife.py`, `results/secondlife.*`).
Every number carries a URL and the date of the source. **Tier** follows `config/assumptions.yaml`:
B = credible report; C = press, search-summary, secondary or unverified; none = not sourced.
Tier C rows are **kept out of the headline** and appear only as sensitivity inputs.

Accessed 2026-11-28. Where the primary document could not be read (403, binary PDF, verification wall),
the row says so and is tier C. Exchange rate used for conversions: RBI reference rate 93.3461 INR/USD on
2026-11-19 (MSEI archive, below).

SYNTHETIC sensitivity, not field data. No second-life supplier quote was obtained.

## Evidence table

| quantity | low | central | high | unit | source | date | tier |
|---|---|---|---|---|---|---|---|
| New stationary LFP pack price (global) | 50 | 70 | 81 | USD/kWh | BloombergNEF Lithium-Ion Battery Price Survey: stationary storage pack $70/kWh in 2025, LFP average across segments $81/kWh, lowest LFP stationary pack $50/kWh. https://about.bnef.com/insights/clean-energy/lithium-ion-battery-pack-prices/ | 2025-12-09 | B |
| RBI reference rate (conversion) | - | 93.35 | - | INR per USD | RBI reference rate via MSEI historical archive, 19 Nov 2026. https://www.msei.in/markets/currency/historical-data/rbireferenceratearchives | 2026-11-19 | B |
| New LFP pack price, INR (derived) | 4,668 | 6,535 | 7,561 | INR/kWh | Derived: BNEF USD range x 93.35. Pack level only; excludes BMS, thermal, fire and PCS. | 2025-12 | B (derived) |
| New LFP DC block installed, India (repo leaf) | 6,200 | 13,000 | 19,000 | INR/kWh | CLN Energy 2026 turnkey bands and component shares, already in `economics.bess.energy_inr_kwh`. https://storage.clnenergy.in/how-much-does-a-bess-cost-in-india/ (accessed 2026-10-21) | 2026-10-21 | B |
| Installed 2-hour BESS capex, India (cross-check) | 9,500 | 10,000 | 10,500 | INR/kWh | Ember, "The age of storage", ch. 3.4.1: INR 10 million/MWh (2 h) +/-5 %. https://ember-energy.org/latest-insights/the-age-of-storage-batteries-primed-for-indias-power-markets/chapter-3-the-economics-of-merchant-bess | 2025-08-04 | B |
| India merchant BESS LCOS (cross-check) | - | 4.5 | - | INR/kWh | Ember ch. 3.1.1: "the BESS LCOS, which we estimate to be around INR 4.5/kWh" (RTE 85 %, DoD 90 %; assumptions differ from ours). Same URL as above. | 2025-08-04 | B |
| Second-life price relative to new (all-in) | 0.50 | 0.65 | 0.79 | ratio | (a) TERI stakeholders expected a 30-50 % price advantage over new systems; TERI Vol. 3 PDF was not parseable, the figure comes from a search summary of the TERI policy brief. https://teriin.org/sites/default/files/2026-10/Vol%203-Scaling%20the%20Second-life%20Battery%20Ecosystem_TERI.pdf (b) NCST/UC Davis: upfront capital of second-life systems 64.3-78.9 % of new (utility-scale, US; page returned 403, search summary only). https://ncst.ucdavis.edu/research-product/applying-levelized-cost-storage-methodology-utility-scale-second-life-lithium-ion | 2026-10 (TERI); date of NCST not stated | C |
| Repurposing, collection, test and packaging cost | 25 | 37 | 49 | USD per kWh (nameplate) | 2023 review of EV second-life economics, repurposing cost $25-49/kWh (INR 2,334-4,574 at 93.35). Link returned by search: https://pmc.ncbi.nlm.nih.gov/articles/PMC10339184 (verification wall, summary only) | 2023 | C |
| Second-life state of health at start | 70 | 75 | 80 | % of nameplate | WRI India: EV batteries degrade 20-30 %, leaving 70-80 % capacity usable for repurposing. https://wri-india.org/perspectives/second-charge-unlocking-second-life-potential-ev-batteries | 2025-07-30 | B |
| EV life before second use | 4 | - | 8 | years | CEEW figure quoted by WRI India (above) | 2025-07-30 | B |
| Second-use life | 10 | 12.5 | 15 | years | WRI India (above), citing Waste Recycling Magazine; secondary citation | 2025-07-30 | B |
| Second-life end-of-life SoH floor | 60 | 65 | 65 | % of nameplate | Warranty end-of-life thresholds moved from 70 % (older contracts) to 65 %, sometimes 60 %; 70 % is excluded from the range because it equals the start-SoH low bound (no fade room) (search summary; DNV article). https://dnv.com/article/energy-storage-capacity-warranties-beyond-the-fine-print-200339 | n.d. | C |
| New LFP end-of-life SoH | - | 80 | - | % of nameplate | Field and warranty convention; used as the new-pack end-of-life definition (search summary). | n.d. | C |
| Capacity fade, stationary LFP | 2.0 | 2.5 | 3.0 | pp of nameplate per year | Analysis of stationary LFP systems: 2-3 pp/yr, mostly residential; 20-30 % loss over 10 yr for grid-scale (secondary article). https://www.energy-storage.news/the-degradation-of-lfp-cells-in-bess/ | n.d. | C |
| LFP cycles to end of life | 6,000 | 6,000 | 8,000 | cycles | Manufacturer claims: most LFP above 6,000 cycles; one cell cited at about 8,000 cycles to 80 % SoH. Not independently verified (search summary). https://www.energy-storage.news/beyond-314ah-a-comparison-of-large-format-lfp-battery-cells-for-bess/ | n.d. | C |
| Cycles per day, grid-scale reference | 1.0 | 1.5 | 2.0 | cycles/day | Ministry of Power statement (press): tariff bids assume two full cycles per day; effective cost INR 2.8/kWh at 1.5 cycles/day. Grid-scale reference only; used as the high-throughput sensitivity, not as the critical-bus central. 1.0 is our low bound. https://www.pv-magazine.com/2025/12/15/india-sees-dramatic-plunge-in-battery-storage-costs-ministry-reports | 2025-12-15 | B (1.5-2.0) |
| Critical-bus BESS throughput, measured | 0.23 | 1.29 | - | cycles/day (30 kWh) | Local one-day synthetic simulation, DT Guardian, 30 kWh / 15 kW LV busbar: 0.23 on a normal peak-shaving day (6.9 kWh discharged), 1.29 on the committed 6-hour daily outage day (38.8 kWh discharged). `scripts/secondlife_throughput.py` -> `results/secondlife_throughput.csv`. Synthetic inputs. | 2026-11-28 | none (model output) |
| Annual O&M | 2 | 2.5 | 3 | % of capex per year | Six-state Indian standalone BESS LCOS study (2025 update), O&M about 2-3 % of capex. Re-upload on Scribd, not the original report. https://www.scribd.com/document/905561265/Revised-LCOS-for-Standalone-BESS-in-Six-Indian-States-2025-Update | 2025 | C |
| Extra second-life testing/BMS/safety O&M | - | 0 | - | % of capex | No source found. Set to 0 and excluded; a known gap. | - | none |
| Discount rate (nominal) | 8.0 | 9.88 | 9.88 | % per year | CERC bid evaluation discount rate 9.88 % (Evaluation Notification, Apr 2025). https://cercind.gov.in/2025/escalation/Evaluation_Notification_(Annual)_April_2025.pdf . Low 8 %: 2018 IEG social discount rate, as cited in NITI Aayog's 2026 reassessment (which proposes 9.23 % real, not adopted). https://www.niti.gov.in/sites/default/files/2026-10/Reassessment-of-National-Parameters-for-Appraisal-of-Public-Investment-Programmes-Projects-in-India.pdf | 2025-04 / 2026-10 | B |
| Second-life LCOS vs new (cross-check) | new 211 | - | second-life 234-278 | USD/MWh, 15-yr | UC Davis NCST: second-life LCOS above new in the same utility-scale study (summary only). https://ncst.ucdavis.edu/research-product/applying-levelized-cost-storage-methodology-utility-scale-second-life-lithium-ion | n.d. | C |

## Repo leaves used by the model (not re-sourced here)

- `economics.bess.energy_inr_kwh` (13,000; 6,200-19,000), `economics.bess.pcs_inr_kw` (7,800; 3,600-11,440),
  `economics.bess.installation_frac` (0.125; 0.10-0.15), `economics.capex.bess_isolation_inr` (10,000): tier B/C leaves, unchanged.
- `dispatch.weights.unmet` (140 INR/kWh, CEA VoLL, tier A) and `dispatch.weights.discomfort` (20, UPERC): unchanged.
- Committed resilience pair: `results/headline.csv`, scenario `outage_6h_30kwh_busbar` (3 days, 30 kWh, 15 kW, LV busbar).

## Gaps (not found; not invented)

- No Indian second-life pack price in INR/kWh or USD/kWh. Lohum, Battrixx, Nunam and LICO publish
  product pages but no $/kWh or LCOS figure in the sources reached. The second-life price row is a
  ratio to new, not a quote.
- No sourced BMS testing or repurposing cost in India; the 2023 USD range is the only figure, and it is tier C.
- No insurance or fire-safety premium for Indian BESS.
- No NITI Aayog second-life cost figures found; the NITI-linked figure in the secondary material could not be verified.
- `results/headline.csv` carries no BESS throughput column (kWh discharged). Daily throughput is therefore
  measured separately by `scripts/secondlife_throughput.py` into `results/secondlife_throughput.csv` using
  two one-day synthetic simulations (0.23 cycles/day normal, 1.29 outage day); the MoP `cycles_per_day`
  reference (1.5) is kept as a separate sensitivity only.
- Second-life packs have no sourced remaining cycle budget; the model caps them by calendar life
  (10-15 years) and fade only.

## Not used

- Ministry of Power per-kWh tariff figures (INR 2.1/kWh, 2.8/kWh): per-cycle tariff metrics, not capex.
- India 2026 BESS auction tariffs (INR 2.32-2.40 lakh/MW/month for two-hour systems): capacity tariffs, not comparable to capex per kWh.
- NREL/Neubauer ($72/kWh second-life vs $232/kWh new, 2017) via secondary review: pre-2020 and not
  used in the table; kept only as context.

## Price definition and break-even (used in results/secondlife.md)

- System basis: both arms carry the same PCS, isolation and installation fraction (`economics.*`). The new
  arm's price is the installed DC block (`economics.bess.energy_inr_kwh`, incl. BMS, thermal and fire, tier B).
  The BNEF $70/kWh pack price is a cross-check only; no separate pack-only price enters the model.
- Second-life price per nameplate kWh, defined once: DC-block price x acquisition ratio + repurposing. Central
  and high add repurposing (USD/kWh x 93.35); low takes the ratio as all-in.
- Break-even: the acquisition ratio at which second-life LCOS equals new LCOS (measured central throughput).
  Central: 0.276 acquisition + 3,454 INR/kWh repurposing = 0.54 of the new DC-block price all-in. Sourced
  central is 0.65 acquisition + repurposing, about 0.92 all-in, so second-life does not break even there.
  Low: 0.78 all-in breaks even against a sourced all-in of 0.50. Second-life wins only in the low case.

## For the O&M section

Our second-life sensitivity compares a new LFP 30 kWh critical-bus battery with a second-life pack sized
to deliver the same 30 kWh usable, over 10 years at the CERC 9.88 % discount rate. The battery block
is the largest capex line, so the price of second-life cells matters most, and its evidence is weak: the
30-50 % price advantage over new is a stakeholder expectation (TERI, tier C), not a quote. Replacements
dominate the cost difference: at a 2.5 pp/yr fade, a second-life pack hits a 65 % floor after about four
years, which the model turns into two replacements over the horizon, against one for a new pack. Annual
O&M (2-3 % of capex, tier C) is applied equally to both arms, and no second-life testing, BMS or
insurance premium is sourced, so the second-life arm is likely understated in cost. Treat every output
as a synthetic sensitivity; no field data, supplier quote or measured fade supports it.

