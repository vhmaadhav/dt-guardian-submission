# Primary-source extracts, 2026-10-21

Purpose: check the facts in `evidence-2026-10-21.md` against primary documents, or the nearest credible source where no primary copy could be retrieved.

**Method.** Downloads went to a local scratch folder (one directory per document). Text was extracted with `pdftotext -layout`. Nothing from the downloads was executed. Page numbers are the PDF page numbers (for the UPERC order, the printed "Page N of 568" footer equals the physical page). Quotes are verbatim and at most 25 words.

**Status legend.** ✅ confirmed. ⚠ differs from our docs or conflicts with another source. ❌ not found in the source.

**Tier legend.** A = regulator order or utility specification (primary). B = government minutes or a national outlet quoting an official statement. C = press reporting unnamed officials or secondary accounts.

**Access notes.**
- CEA advisory PDF (`cea.nic.in/api/dashboardReports/view-pdf/en/ad9e3efc-...`): HTTP 404 from curl, the fetch tool and WebFetch. The search index still lists the URL, but no full text could be retrieved. CEA thresholds below are therefore press quotes of the advisory, not the primary text.
- UPERC order: the file downloaded in full (568 pages, dated 22 Nov 2025). Schedules were checked by rendering pages to PNG and reading them.
- PSPCL spec: 31 pages, Microsoft Word print to PDF, dated 14 Jul 2025 by filename and metadata.

---

## 1. PSPCL 200 kVA DT technical specification

Source: https://docs.pspcl.in/docs/cemm20250714220725340.pdf (31 pp.). Tier A.

| Item | Value | Exact quote | Page/URL | Tier | Status |
|---|---|---|---|---|---|
| Standard | IS 1180 (Part 1):2014 | "The transformer shall conform in all respects to IS: 1180 Part-1(2014) and IS: 2026 (with latest amendments)" | p.1, cl. 2 | A | ✅ |
| Energy-efficiency level | EEL-2 / Star-2 (New), BEE scheme | "EEL–2 (As per Amendment no. 4 to IS 1180)/Star 2 (New) as per BEE" | p.2, cl. 6.1 | A | ✅ |
| Cooling | ONAN (oil-immersed, natural air) | "oil immersed naturally cooled"; nameplate "TYPE OF COOLING ONAN" | p.1 cl. 4; p.28 (nameplate form) | A | ✅ |
| Top-oil rise | 35 K | "35° C in oil by thermometer." | p.1, cl. 5(i) | A | ✅ |
| Average-winding rise | 40 K | "40° C in winding by resistance." | p.1, cl. 5(ii) | A | ✅ |
| Hot-spot limit | 95 °C | "Hot Spot temperature not to exceed 95° C when calculated over an annual weighted average ambient" | p.1, cl. 5(iii) | A | ✅ |
| Hot-spot ambient basis | 40 °C annual weighted average | "annual weighted average ambient temperature of 40°C as per IS:2026 (Part-II Clause 4.9.4)" | p.1, cl. 5(iii) | A | ✅ |
| Hot-spot gradient | 20 K | "Hot Spot gradient 20°C" (listed under service conditions) | p.1, cl. 3(j) | A | ✅ |
| Ambient design points | Max 50 °C; daily avg max 45 °C; annual weighted 40 °C; min −5 °C | "Maximum yearly weighted average ambient temp. 40°C"; "Maximum daily average ambient air temperature. 45°C"; "Maximum ambient air temperature 50° C"; "Minimum ambient air temperature (-) 5° C" | p.1, cl. 3(a)–(d) | A | ✅ |
| Total losses at 100 % load, 75 °C (cap) | ≤ 2100 W | "At 100% loading at rated voltage, frequency and at 75°C shall not exceed 2100 Watts" | p.2, cl. 6.1(i) | A | ✅ (maximum, no plus tolerance) |
| Total losses at 50 % load, 75 °C (cap) | ≤ 670 W | "At 50% loading at rated voltage, frequency and at 75°C shall not exceed 670 Watts." | p.2, cl. 6.1(ii) | A | ✅ |
| No-tolerance statement | Caps are maxima | "The losses are maximum allowable and there would not be any plus tolerance." | p.2, cl. 6.1 | A | ✅ |
| Impedance | 4.5 % at 75 °C | "The percentage impedance at 75°C shall be 4.5% subject to tolerance as per IS: 2026 (part-1)." | p.2, cl. 6.2 | A | ✅ (new; not in our docs) |
| Heat-run test basis | Losses at 100 °C, rated current, or total losses +10 % (whichever higher) | "carrying the Heat Run test by feeding losses calculated at 100° C corresponding to the rated current" | p.2, cl. 5 | A | ✅ (new) |
| Overload capacity | Stated by bidder; no value in spec | "The safe overload capacity of the transformer and duration of over load for satisfactory operation" | p.3, cl. 10 | A | ❌ no numeric value |
| Separate no-load / load loss caps | Not stated numerically | "the bidders are also required to quote individually, No load & Full Load losses" | p.2, cl. 6.1 | A | ❌ no split values in spec |
| Thermal time constants | Not in spec | (searched "time constant", "thermal", "dynamic" in full text; none) | whole document | A | ❌ |
| Guaranteed-particulars sheet (GTP) | Blank template; no bidder values | "With annual weighted ambient temp. of 40°C, maximum temperature rise of:" (fields left blank) | pp.16–17, Annexure B | A | ❌ no bidder values |
| IS 2026 Part 7 (loading guide) | Not referenced; spec cites IS 2026 Part II cl. 4.9.4 for hot-spot | (see cl. 5(iii) quote above) | p.1 | A | ❌ Part 7 not in this document |

**Derived R (loss-cap-equivalent).** Assuming both caps bind and load loss scales with the square of load: P0 + Pk = 2100 W and P0 + 0.25·Pk = 670 W give Pk = 1906.7 W and P0 = 193.3 W, so R = Pk/P0 = 9.862. This is a derived proxy from the caps, not a normative IS value, and the spec gives no guaranteed split. The arithmetic matches the evidence doc.

**Consistency check.** 35 K (oil) + 20 K (gradient) = 55 K hot-spot rise above 40 °C = 95 °C, which matches the spec.

---

## 2. CEA advisory, 6 Jul 2026 (summer preparedness, distribution utilities)

Primary PDF: https://cea.nic.in/api/dashboardReports/view-pdf/en/ad9e3efc-24b4-4440-8c8b-f455724f7272. **HTTP 404 (curl, fetch tool, WebFetch). Not retrieved.** Everything below is press coverage quoting the advisory, Tier C/B. Treat as unverified against the primary text until the PDF is obtained.

| Item | Value | Exact quote | Page/URL | Tier | Status |
|---|---|---|---|---|---|
| Review trigger, DTs and feeders | Above 80 % loaded | "identification of distribution transformers loaded above 80%, feeders loaded above 80%, power transformers loaded above 75%" | Livemint, 6 Jul 2026, https://www.livemint.com/news/india/cea-issues-advisory-to-states-for-avoiding-load-shedding-during-peak-power-demand-11783349918786.html; TOI Chennai 6 Jul 2026 and DT Next 7 Jul 2026 report the same 80 %/75 % | C (press) | ✅ press-confirmed (primary not retrieved) |
| Power transformer trigger | Above 75 % | (as above) | (as above) | C | ✅ press-confirmed |
| Immediate DT augmentation threshold | "above 90 %" | "Distribution transformers operating above 90% capacity should be upgraded immediately" (DT Next, 7 Jul 2026); "Distribution transformers with more than 90% load will be immediately augmented on priority" (TOI Chennai, 6 Jul 2026) | DT Next https://www.dtnext.in/news/tamilnadu/cea-asks-discoms-to-gear-up-for-summer-prevent-power-cuts ; TOI https://timesofindia.indiatimes.com/city/chennai/micro-level-audit-planned-for-uninterrupted-power-supply-during-summer/articleshow/132221290.cms | C (press, two outlets) | ⚠ conflicts with evidence doc ("augment above 90 % NOT supported, remove"). Two press outlets say the advisory contains it. Do not remove until the primary PDF is checked. |
| Forecasting | Scientific short and medium-term load forecasting | "scientific short- and medium-term load forecasting using consumer demand trends, weather conditions, urban development and smart meter data" | Powerline, 7 Jul 2026, https://powerline.net.in/2026/07/07/cea-issues-advisory-on-minimising-summer-load-shedding-by-discoms/ | C | ✅ press |
| Demand response | Voluntary DR for large consumers | "voluntary demand response programmes for large consumers" | DT Next, 7 Jul 2026 | C | ✅ press |
| Time-of-day tariffs | Wider implementation of ToD | "wider implementation of time-of-day tariffs" | DT Next, 7 Jul 2026 | C | ✅ press |
| Smart meters | Wider use, smart meter data for forecasting | "wider use of smart meters, GIS-based dashboards and data analytics" | Powerline, 7 Jul 2026 | C | ✅ press |
| DT and feeder augmentation | Prioritise heavily loaded feeders; plan on 80 % loading | "heavily loaded feeders should be prioritised for augmentation before the onset of summer" | DT Next, 7 Jul 2026 | C | ✅ press |
| EV charging | Include EV charging in load assessments and forecasting | "agricultural feeder growth and EV charging stations"; "electric vehicle charging growth" | DT Next, 7 Jul 2026; TOI, 6 Jul 2026 | C | ✅ press |
| Failure or load-shedding cause (qualitative) | Distribution-network constraints, not generation | "a significant portion of summer load shedding is not caused by generation shortage but due to distribution network constraints, transformer failures, overloaded feeders" | Livemint, 6 Jul 2026 | C | ✅ press (qualitative) |
| Failure or load-shedding statistic | Numeric share | (none found in any press account) | — | — | ❌ no numeric share |
| Lead-time guidance | Assets at 80 % identified six months ahead | "most summer load shedding could be avoided if utilities identify assets approaching 80% loading at least six months in advance" | DT Next, 7 Jul 2026 | C | ✅ press |

---

## 3. UPERC FY2025-26 tariff order (UPPCL)

Source: https://www.uperc.org/App_File/UPPCLTariffOrderFY2025-26-pdf1122202564623PM.pdf (568 pp.). Order under Sections 62 and 64, Electricity Act 2003, dated "November 22, 2025" (p.1), Petitions 2162–2176/2024. Title: "APPROVAL OF AGGREGATE REVENUE REQUIREMENT AND TARIFF FOR FY 2025-26". Tier A. Values are the rates after GoUP subsidy where noted; the bill is in the "Tariff Payable" column.

Note: the LMV-6 ToD and EV rows are on separate pages from the LMV-1 and LMV-2 tables.

| Item | Value | Exact quote | Page/URL | Tier | Status |
|---|---|---|---|---|---|
| LMV-1 domestic, Rural, lifeline (≤100 kWh/month, 1 kW) | Fixed Rs 50.00/kW/month; energy Rs 3.00/kWh payable (6.50 excl. subsidy, 3.50 subsidy) | "Load of 1 kW and for consumption up to 100 kWh / month" (energy payable "Rs. 3.00 / kWh") | p.497 | A | ✅ values read from rendered page |
| LMV-1 domestic, Rural, metered "Others" | Fixed Rs 90.00/kW/month; energy payable Rs 3.35 (≤100 kWh), 3.85 (101–150), 5.00 (151–300), 5.50 (>300) per kWh | "Rs. 90.00/ kW / month"; "Rs. 3.35 / kWh"; "Rs. 5.50 / kWh" | p.498 | A | ✅ |
| LMV-1 domestic, Urban, lifeline | Same as rural lifeline: Rs 50.00/kW/month; Rs 3.00/kWh payable | "Rs. 3.00 / kWh" (lifeline, urban table) | p.501 | A | ✅ |
| LMV-1 domestic, Urban, metered "Others" | Fixed Rs 110.00/kW/month; energy payable Rs 5.50 (≤100 kWh), 5.50 (101–150), 6.00 (151–300), 6.50 (>300) | "Rs. 110.00/ kW / month"; "Rs. 6.50 / kWh" | p.501 | A | ✅ |
| LMV-1 single-point bulk supply (≥50 kW, ≥70 % domestic) | Fixed Rs 110.00/kW/month; energy Rs 7.00/kWh | "Rs. 110.00 / kW / Month"; "Rs. 7.00 / kWh" | p.498 | A | ✅ |
| LMV-2 non-domestic, Rural schedule | Fixed Rs 110.00/kW/month; energy Rs 5.50/kWh | "Rs. 110.00 / kW / month" ; "Rs. 5.50 / kWh" | p.503 | A | ✅ |
| LMV-2 non-domestic, Urban, contracted load up to 4 kW | Fixed Rs 330.00/kW/month; energy Rs 7.50/kWh (≤300 kWh/month), Rs 8.40/kWh (>300) | "Up to 4 kW"; "Rs. 330.00 / kW / month"; "Above 300 kWh / month Rs. 8.40 / kWh" | p.504 | A | ✅ |
| LMV-2 non-domestic, Urban, above 4 kW | Fixed Rs 450.00/kW/month; energy Rs 7.50/kWh (≤1000 kWh), Rs 8.75/kWh (>1000) | "Above 4 kW Rs. 450.00 / kW / month"; "Above 1000 kWh / month Rs. 8.75 / kWh" | p.504 | A | ✅ |
| LMV-2 minimum charge (urban, other cases) | Rs 600/kW/month (Apr–Sep), Rs 475/kW/month (Oct–Mar) | "Rs. 600.00/ kW / month (From April to September) and Rs. 475.00/ kW / month" | p.504 | A | ✅ |
| LMV-11 EV, public charging stations (LT) | Energy Rs 7.70/kWh, no demand charge | "EV Charging Station (LT) - Rs. 7.70 / kWh" | p.520 | A | ✅ |
| LMV-11 EV, public charging stations (HT) | Energy Rs 7.30/kWh | "EV Charging Station (HT) - Rs. 7.30 / kWh" | p.520 | A | ✅ |
| LMV-11 EV, multi-storey common charging | LT Rs 6.20/kWh; HT Rs 5.90/kWh | "Multistoried Buildings (LT) - Rs. 6.20 / kWh" | p.520 | A | ✅ |
| LMV-11 EV, penalty for exceeding contracted demand | Rs 150/kVA/month (LT), Rs 250/kVA/month (HT) | "Rs. 150.00 / kVA / month for LT and Rs. 250.00 / kVA / month for HT" | p.521 | A | ✅ |
| LMV-11 EV, solar-hour or ToD discount | None in the FY2025-26 order | (no time-of-day or solar-window EV rate found in LMV-11) | pp.519–521 | A | ❌ not in this order |
| ToD, LMV-6 (base) | Base fixed Rs 290/kW/month; energy Rs 7.30/kWh | "Rs. 290.00 / kW / month"; "Rs. 7.30 / kWh" | p.513 | A | ✅ |
| ToD, LMV-6 summer (Apr–Sep) | 05–10 h −15 %; 10–19 h 0 %; 19–03 h +15 %; 03–05 h 0 % | "05:00 hrs – 10:00 hrs (-) 15%"; "19:00 hrs – 03:00 hrs (+) 15%" | p.513 | A | ✅ |
| ToD, LMV-6 winter (Oct–Mar) | 05–11 h 0 %; 11–17 h 0 %; 17–23 h +15 %; 23–05 h −15 % | "17:00 hrs – 23:00 hrs (+) 15%"; "23:00 hrs – 05:00 hrs (-) 15%" | p.513 | A | ✅ |
| ToD, HV-2 urban (summer) | Same hour bands as LMV-6 | "TOD Structure and Rates" with summer table | p.527 | A | ✅ (winter not extracted) |
| ToD for LMV-1 domestic and LMV-2 | None | (no ToD table in rate schedules LMV-1 or LMV-2) | pp.496–504 | A | ❌ |
| Rural rebate, LMV-6 and HV-2 | 7.5 % rebate on base rate, no TOD rate | "entitled to a rebate of 7.5% on 'BASE RATE" | p.514 | A | ✅ |
| UPPCL statement on daytime rates | "rates would fall by 20%" (UPPCL submission quoted in order; not an EV discount) | "a large portion of consumption occurs in daytime when rates would fall by 20%" | p.68 (UPPCL submission, public hearing section) | A (quoted submission) | ⚠ this "20 %" is a daytime-rate argument by UPPCL, not the EV discount |

---

## 4. Search claims (Items 4a–4d)

| Item | Value | Exact quote | Page/URL | Tier | Status |
|---|---|---|---|---|---|
| (a) UP EV charging adds ~2,000 MW to the 9 pm–midnight peak | "nearly 2,000 MW" (officials' estimate) | "Officials estimate that EV charging alone now might be contributing nearly 2,000mw to peak load that is often experienced between 9pm and midnight." | Hindustan Times, 27 Jun 2026, https://www.hindustantimes.com/cities/lucknow-news/rising-peak-power-demand-unregulated-e-rickshaw-charging-pushing-up-grid-to-the-brink-101782579183044.html | C | ✅ found, but hedged ("might be contributing") and attributed to unnamed officials. Same article gives EV sanctioned load of 76,376 kW (2024-25), 123,009 kW (2025-26) and 183,779 kW (printed "2006-27"), citing UPPCL's ARR filing to UPERC. |
| (b) UP 20 % discount on public EV charging, 9 am–4 pm | 20 % tariff rebate during "Solar Hours" 9:00 AM–4:00 PM for public EV charging | "a 20 per cent tariff rebate during designated Solar Hours, from 9:00 AM to 4:00 PM, for public EV charging infrastructure" (News18); "The concession will be available for public EV charging infrastructure between 9 am and 4 pm" (India Today) | News18, 4 Jul 2026, https://www.news18.com/india/ups-yogi-govt-offers-20-tariff-rebate-during-solar-hours-to-promote-evs-green-energy-ws-l-10190217.html ; India Today, 5 Jul 2026, https://www.indiatoday.in/india/story/uttar-pradesh-ev-charging-discount-solar-hours-20-percent-tariff-cut-utrit-2941199-2026-07-05 | B (national outlets citing a state government statement and Energy Minister's press conference) | ✅ found. ⚠ Date differs: announced at a press conference on a Friday (3 Jul 2026), reported 4–5 Jul 2026, not June 2026. No GoUP, UPPCL or UPERC notification found. Not in the FY2025-26 UPERC order. |
| (c) National DT failure count and rate (~1.3 M, ~10 %) | "around 10 per cent, amounting to nearly 1.3 million transformer failures annually" | "national distribution transformer failure rate averages around 10 per cent, amounting to nearly 1.3 million transformer failures annually" | Economic Times Energy, 18 Nov 2025, https://energy.economictimes.indiatimes.com/news/power/around-1-3-million-transformer-failures-occur-in-india-annually/125401825 (minutes of the Standardisation Cell meeting, a government committee) | B | ✅ wording found. ⚠ Attribution: article says "a government committee has said", not PTI; date is Nov 2025. |
| (c) cause breakdown | Qualitative only, no percentages | "overloading, poor earthing, and improper fuse coordination, among others, emerged as major reasons for transformer failures" | same ET article | B | ❌ no quantified cause breakdown. State-level range also given: Kerala 1.9 %, "some northern states exceed 20 per cent". |
| (c) PTI wire copy | Not found | (no PTI-attributed report located) | — | — | ❌ |
| (d) Gaya, about 30 transformers burnt in one day | "nearly 30" | "nearly 30 transformers had burnt out on a single day" | The Times of India, 2 Jun 2026, https://timesofindia.indiatimes.com/city/patna/frequent-power-cuts-add-to-summer-misery-in-gaya/articleshow/131469535.cms | C | ✅ found, but second-hand: "electricity officials reportedly disclosed" at a meeting with the district magistrate. Gaya urban division has "around 1,600 transformers". |

---

## Changes needed in our docs

- Keep the PSPCL Indian asset values (35 K top-oil, 40 K winding, 20 K gradient, 95 °C hot-spot at 40 °C annual weighted ambient, ambient points, 2100 W and 670 W caps). Cite PSPCL cl. 3, 5, 6.1 (pp.1–2). These are confirmed.
- Add the impedance (4.5 % at 75 °C, cl. 6.2, p.2), ONAN cooling (p.1 cl. 4; p.28), and the heat-run basis (p.2 cl. 5) as new facts.
- State that 9.862 is a derived proxy from the caps (assumes both caps bind, load loss scales as I²). The spec gives no numeric no-load/load split and no thermal time constants. Keep both as calibration variables.
- Do not remove the ">90 %" DT augmentation trigger yet. Two press outlets (DT Next 7 Jul 2026; TOI 6 Jul 2026) report that the advisory directs immediate upgrade of DTs above 90 %. The primary PDF could not be retrieved to settle it. The evidence doc's removal instruction should wait for the primary text. Keep the >80 % DT/feeder and >75 % power-transformer review triggers.
- Remove or qualify the IS 2026 (Part 7):2009 loading-guide claim. PSPCL cites IS 2026 Part II cl. 4.9.4 for hot-spot, not Part 7. Part 7 remains unverified.
- UP EV ~2,000 MW: change from fact to "press-reported official estimate (hedged, 'might be')", Tier C, HT 27 Jun 2026. The same article's EV sanctioned-load series (76,376 → 123,009 → 183,779 kW) is a useful, cite-able figure if retrieved from the UPERC ARR filing.
- UP 20 % EV solar-hour discount: change "June 2026" to "announced around 3 Jul 2026, reported 4–5 Jul 2026". Mark as a state announcement with no notification located. Do not use as a tariff input until a GoUP/UPPCL notification is found. It is not in the FY2025-26 UPERC order.
- Replace the "solar-window EV tariff" framing. The FY2025-26 order has no EV ToD or solar discount (LMV-11 is flat Rs 7.70/kWh LT, Rs 7.30/kWh HT). The only ToD in the order is LMV-6 and HV-2 (summer 05–10 h −15 %, 19–03 h +15 %). Label the scenario "illustrative ToD" as the evidence doc already advises.
- National DT failures: change the attribution from "PTI" to "government committee minutes (Standardisation Cell), reported by ET Energyworld, 18 Nov 2025". Keep "~10 % / ~1.3 M annual" as the committee's figure. Do not assign percentages to causes: the source gives none.
- Gaya "~30 transformers": downgrade to an anecdote (TOI 2 Jun 2026, "reportedly", Tier C). Do not use it as a rate or statistic.
- CEA load-shedding cause statistic: none found in any source. State the cause qualitatively, citing the Livemint and Powerline quotes, and mark the statistic as not found.
- UPERC tariffs: replace "values not extracted" with the values in section 3. Cite the FY2025-26 order dated 22 Nov 2025. Note the rural/urban split, the 90 vs 110 Rs/kW fixed charge, and the LMV-2 urban above-4-kW tier.
- Add the CEA DT technical specification (notified 15 May 2026) to the source list as unverified in this pass.
