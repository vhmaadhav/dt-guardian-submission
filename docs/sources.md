# 08 — Sources

External facts the strategy relies on. The research memo did not carry usable URLs, so **every row needs a
URL + access date before it goes into the deck**. Mark ✅ when verified.

Status key: ✅ = URL/DOI + access date recorded in committed files and primary/authoritative copy checked;
◐ = partial, press-only, earlier edition, or public schema only (qualification required); ☐ = not yet verified
with a URL + access date in committed files.

| # | Claim we use | Source (as described) | Verified |
|---|---|---|---|
| S1 | Challenge 3 brief, deliverables, "no hardware expected" | yuvayodhatech.com challenge page (not yet URL/date-verified in committed files) | ☐ |
| S2 | Timeline Oct 21–Dec 7, Dec 16 announcement, Jan 2027 finale | <https://www.yuvayodhatech.com> schedule (read `2026-11-06` in the project status log: Prototype & Judging Oct 21–Dec 7, Dec 16 next milestone, Jan 2027 finale; third-party `alvaar.in` Dec 6 date refuted, closing roadmap B9) | ✅ (2026-11-06) |
| S3 | Rubric 25/20/20/20/15 + common weaknesses | yuvayodhatech.com judging page (recorded in the challenge notes as Phase 1 rubric; official page unchecked) | ☐ |
| S4 | IP: teams own work, Schneider non-exclusive licence; originality / AI rules | hackathon T&Cs (not URL/date-verified in committed files) | ☐ |
| S5 | Thermal ageing, loading above nameplate | `IS 2026 (Part 7):2009 = IEC 60076-7:2005` open copy (<https://law.resource.org/pub/in/bis/S05/is.2026.7.2009.pdf>) read in `docs/PROVENANCE.md`; IEC 60076-7:2018 edition is paywalled / not checked | ◐ (2005/2009 text read; 2018 unchecked) |
| S6 | Mineral-oil DT loading, loss of life, temperature calc methods | IEEE C57.91-2025 (published Mar 2026; no URL/access date in committed files) | ☐ |
| S7 | Probabilistic dynamic thermal rating of LV DTs, 644 UK transformers, ~10–12% extra capacity with controlled overheating risk | Angus, Browell, Greenwood & Deakin, *EPSR* 262:113545, <https://doi.org/10.1016/j.epsr.2026.113545> (Crossref + OpenAlex abstract accessed 2026-10-21 in the landscape notes, S8; preprint `arXiv:2603.11905` in `docs/research/benchmarks.md` §2.15; full Elsevier paper not open) | ✅ (DOI + abstract 2026-10-21) |
| S8 | Summer load-shedding attributed to DT/feeder constraints; DTs/feeders >80% loading → summer-preparedness review (>75% power transformers); **>90% → immediate augmentation is press-reported only** (TOI 6 Jul, DT Next 7 Jul 2026) | CEA advisory 6 Jul 2026 — primary PDF returned HTTP 404; press URLs (Livemint, DT Next, TOI Chennai, Powerline, 6–7 Jul 2026) recorded in `docs/research/primary-extracts.md` §2 (2026-10-21) | ◐ press only |
| S9 | ~1.3 M DT failures/yr, ~10% failure rate, multiple causes | Economic Times Energy, 18 Nov 2025 (<https://energy.economictimes.indiatimes.com/news/power/around-1-3-million-transformer-failures-occur-in-india-annually/125401825>) citing Standardisation Cell committee minutes (`docs/research/primary-extracts.md#L109`, 2026-10-21; NOT PTI). Primary CEA guideline login-gated; 1.3 Cr vs 70 lakh denominator conflict (`docs/research/evidence-2026-10-22-weaknesses.md` F3.1) | ◐ press/minutes (Tier B) |
| S10 | UP EV charging ≈2,000 MW of 9 pm–midnight peak; >12 lakh of 15 lakh+ EVs commercial, mostly e-rickshaws | Hindustan Times, 27 Jun 2026 (<https://www.hindustantimes.com/cities/lucknow-news/rising-peak-power-demand-unregulated-e-rickshaw-charging-pushing-up-grid-to-the-brink-101782579183044.html>), hedged ("might be contributing nearly 2,000mw") by unnamed officials (`docs/research/primary-extracts.md#L107`, 2026-10-21) | ◐ press only (Tier C, unverified) |
| S11 | UP 20% tariff cut for public EV charging 9 am–4 pm solar window | News18, 4 Jul 2026 (<https://www.news18.com/india/ups-yogi-govt-offers-20-tariff-rebate-during-solar-hours-to-promote-evs-green-energy-ws-l-10190217.html>) & India Today, 5 Jul 2026 (<https://www.indiatoday.in/india/story/uttar-pradesh-ev-charging-discount-solar-hours-20-percent-tariff-cut-utrit-2941199-2026-07-05>); announced 3 Jul 2026 (not Jun), no GoUP/UPPCL/UPERC notification found, absent from FY2025-26 order (`docs/research/primary-extracts.md#L108`, 2026-10-21) | ◐ press only (Tier B, no notification) |
| S12 | ~30 burnt transformers in a day in Gaya | The Times of India, 2 Jun 2026 (<https://timesofindia.indiatimes.com/city/patna/frequent-power-cuts-add-to-summer-misery-in-gaya/articleshow/131469535.cms>), second-hand ("reportedly disclosed"); anecdote only, dropped from deck (`docs/research/primary-extracts.md#L112`, 2026-10-21) | ◐ press anecdote (Tier C) |
| S13 | EcoStruxure Transformer Expert (sensor + analytics condition monitoring) | Schneider Electric product page (<https://www.se.com/us/en/product-range/135613915-ecostruxure-transformer-expert/>), accessed 2026-10-21 in the landscape notes, S1 (datasheet/install guide returned HTTP 403) | ✅ (product page 2026-10-21; datasheet 403) |
| S14 | Schneider × Kraken 2026 demand-flexibility partnership; One Digital Grid, EcoStruxure DERMS | Schneider Electric / Kraken releases & product pages (`S2`, `S3`, `S3b`, `S4`, `S4b`), accessed 2026-10-21 in the landscape notes | ✅ (2026-10-21) |
| S15 | TPWODL: 75 substations digitised with EcoStruxure Grid, ~30% less interruption time (company-reported) | Schneider, Mar 2026 (no URL/access date in committed files; no partnership/pilot claimed) | ☐ |
| S16 | SBPDCL EcoStruxure Grid deployment | Schneider (no URL/access date in committed files; no partnership/pilot claimed) | ☐ |
| S17 | One Digital Grid as AI-driven end-to-end utility platform (India 2026 portfolio) | Schneider Electric newsroom (<https://www.se.com/ww/en/about-us/newsroom/news/press-releases/schneider-electric-debuts-one-digital-grid-platform-to-help-utilities-modernize-and-address-energy-costs-691af6851937b58c890951a3/>) & PR Newswire (`S3`/`S3b`), accessed 2026-10-21 in the landscape notes | ✅ (2026-10-21) |
| S18 | OpenDSS distribution simulator for DER integration | EPRI OpenDSS (planned post-hackathon; no direct URL/access date in committed files) | ☐ |
| S19 | CEA draft BESS independent fire-safety audit procedure (late 2025); 2026 BESS fire-safety training | CEA (no URL/access date in committed files) | ☐ |
| S20 | CEA BESS requirement projections | MNRE summary (no URL/access date in committed files) | ☐ |

---

## Audit of additional sources cited in the submission materials (2026-11-26)

Cross-check of external sources referenced in the submission materials against `docs/research/primary-extracts.md`, `docs/research/evidence-2026-10-21b-directions.md`, `docs/economics-inputs.md`, and repo provenance logs:

| Cited source | Where used in submission materials | Repo evidence file & recorded URL / access date | Status |
|---|---|---|---|
| PSPCL 200 kVA IS 1180 EEL-2/Star-2 specification (14 Jul 2025) | Deck Slide 5, 6, 12; Form Field 3, 14 | `docs/research/primary-extracts.md` §1 & `docs/PROVENANCE.md` — <https://docs.pspcl.in/docs/cemm20250714220725340.pdf> (Tier A, extracted 2026-10-21) | ✅ |
| UPERC FY2025-26 tariff order (22 Nov 2025) | `config/assumptions.yaml` tariffs/ToD proxy | `docs/research/primary-extracts.md` §3 & `docs/PROVENANCE.md` — <https://www.uperc.org/App_File/UPPCLTariffOrderFY2025-26-pdf1122202564623PM.pdf> (Tier A, extracted 2026-10-21) | ✅ |
| UPERC RSPV Regulations 2019, Reg. 6.1–6.2 (`pv_aggregate_cap_pct_of_dt`: 100% of DT capacity) | Deck Slide 7 (`placeholders.yaml`) | `docs/research/evidence-2026-10-21b-directions.md#L29` (labelled Tier A in memo). **Not in S1–S20 above; no direct URL or access date is recorded in `evidence-2026-10-21b-directions.md` or elsewhere in committed files.** | ☐ (missing URL + access date) |
| MoP Annual Report 2025-26: 12.56 lakh smart DT meters installed by Dec 2025 under RDSS (`rdss_dt_meters_installed_lakh`) | Deck Slide 10; Video Shot 8 (`placeholders.yaml`) | `docs/research/evidence-2026-10-21b-directions.md#L74` (labelled Tier A in memo). **Not in S1–S20 above; no direct URL or access date is recorded in committed files** (a separate roadmap note records an unopened search snippet citing a 30 Jun 2026 Parliament reply at 18.50 lakh). | ☐ (missing URL + access date) |
| BEE/CLASP 2024 AC ownership shares (4,321 HH) | Deck Slide 12; Form Field 3 | `docs/PROVENANCE.md#L93`, `docs/validation/household_shape.md#L8`, `config/assumptions.yaml#L63-L64` — <https://www.clasp.ngo/research/all/residential-appliance-energy-consumption-survey-india/> (CC BY-SA 4.0, accessed 2026-10-21) | ✅ (2026-10-21) |
| Prayas eMARC household data (V1, 2021) | Deck Slide 1, 12; Form Field 3, 7 | `docs/data-emarc.md` — <https://doi.org/10.7910/DVN/YJ5SP1> (CC0 1.0, accessed 2026-10-21) | ✅ |
| Prayas ESMI minute-wise voltage/outage data (V2, 2021) | Deck Slide 1, 9, 12; Form Field 7 | `docs/PROVENANCE.md#L155` — <https://doi.org/10.7910/DVN/CLLZZM> (CC0 1.0, accessed 2026-10-22) | ✅ |
| Open-Meteo / ERA5 historical weather archive (Lucknow) | Deck Slide 1, 12; Form Field 6, 7, 14; Video Shot 5 | `docs/PROVENANCE.md#L8` — <https://archive-api.open-meteo.com/v1/archive> (CC BY 4.0, non-commercial free tier, fetched 2026-10-21) | ✅ |
| Economics cost inputs (20 public tender, OEM, wage, and marketplace sources) | Form Field 16 (`econ_scale_cost_range_inr`, `docs/economics-inputs.md`) | `docs/economics-inputs.md` §"Sources opened 2026-10-21" & `docs/PROVENANCE.md#L115-L127` (20 URLs all accessed 2026-10-21; primary `uplabour.gov.in` MWA PDF & Mercom/CESL not opened) | ✅ (public references 2026-10-21; `uplabour` PDF pending) |
| Landscape comparators (EcoStruxure EV Charging Expert `S5`/`S5b`, Tata Power-DDL Behavioural DR `S7`/`S7b`) | Deck Slide 3; Form Field 13; Video Shot 3 | landscape notes (URLs + accessed 2026-10-21) | ✅ |
| Proposed protocol mappings (IEEE 2030.5 `sep.xsd`, CSIP-AUS `envoy-schema`, OCPP 2.0.1 JSON schema, OpenADR 3.0.1/3.1.0 OpenAPI) | Deck Slide 5; Form Field 4, 6 | `docs/interfaces.md` lines 68–72 (public GitHub schema URLs checked 2026-11-06; member-only normative texts marked `[unverified]`, proposed only) | ◐ (public schemas 2026-11-06; normative specs unverified) |
