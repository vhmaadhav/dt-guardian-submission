# Evidence review — results-v1 weaknesses (2026-10-22)

Scope: the five weaknesses listed against `results-v1` (issue #113 SOTA programme). For each one: what the
evidence says, what it changes, and a concrete test. **No code, config or yaml was edited.** Numbers that would
enter `config/assumptions.yaml` are listed in the "Proposed parameters" table only, and enter through a reviewed PR.

**Evidence rules used here.** Each source is tagged with a tier: **A** = regulator, standard, government or
peer-reviewed; **B** = utility, agency or credible dataset; **C** = press, vendor or blog. The column *Opened* says
whether the page or PDF was actually read in this pass (WebFetch / Exa fetch / browser). Anything marked
**unverified** came only from a search snippet or a search summary and must not be cited in the deck until it is
opened. The search tool's summaries were not treated as sources on their own.

## 0. Repo facts this review relies on (read, not re-derived)

- `results/headline.md`: essential EENS is 0 in every controller in 8 of 10 scenarios. Only
  `outage_4h` (19.98 → 0) and `outage_6h_30kwh_busbar` (121.2 / 82.2 / 56.7 kWh) discriminate.
- `scenarios/outage_6h_30kwh_busbar.yaml`: the stress case is a **fixed** daily outage window (22:00–24:00 plus
  00:00–04:00, i.e. one 6 h block split at midnight), `bess_kwh: 30`, `bess.p_max_kw: 15`, `days: hottest_contiguous, n: 3`,
  and its own description says the duration is "not a calibrated duration" (the ESMI 2014–15 detection gives 16.1 %
  of rural outages above 3 h, not the 37 % quoted from UP 2016–19). **This confirms the "cherry-picked" critique
  for W1**: the one scenario that separates controllers is hand-built, not sampled.
- `docs/data-esmi.md`: Poisson outage arrivals with per-class durations (rate fitted from supply minutes/day);
  no inter-arrival dependence, so back-to-back outages are not generated.
- `docs/objective-weights.md`: `unmet_essential` = 100 000 ₹/kWh (team design choice, dominance term). `unmet` 140 ₹/kWh
  (CEA VoLL, illustrative). `discomfort` 20 ₹/kWh (UPERC SoP urban). `dt_replacement_cost_inr` 600 000 (kept, UPERC
  Cost Data Book bracket ₹2.2–6.5 lakh).
- Economic ageing arithmetic (my calculation from those leaves): 600 000 ₹ / 180 000 h design life = **₹3.33 per
  hour of loss of life**. The ageing saving in results-v1 (₹14 → ₹8 per scenario) is therefore small in absolute
  terms, as weakness (3) says.
- `docs/research/evidence-2026-10-21b-directions.md` already has the DT-level BESS precedent, UP ESMI shape, eMARC
  and BEE AC share. Those are not repeated here except where a new source changes them.

---

## W1 — Essential EENS discriminates only in a hand-built case

### Findings

**F1.1 Reliability measurement in India is patchy and state-specific (A/B).** The Electricity (Rights of Consumers)
Rules 2020 require State Commissions to set SAIFI/SAIDI trajectories for towns above one lakh population. Andhra
Pradesh is the first state example found (APERC practice direction; a 2026 press report gives DISCOM targets such as
SAIDI 25 h 15 min → 24 h 30 min and SAIFI 49 → 33 for FY26-27 on 33/11 kV feeders, excluding industrial). The
Ministry of Power wrote to SERCs on 9 Oct 2025 asking for compliance. Calculation rules differ by state (Delhi
excludes planned outages and outages under 5 min; Haryana includes planned outages and excludes outages under 3 min).
**Source status:** the Rights of Consumers Rules and the APERC direction were **unverified** (search summaries only).
Delhi's rule is verified (F1.3 below).

**F1.2 No Indian DT-level SAIFI/SAIDI or ENS series is public (A/B, gap).** No state DT-level reliability dataset
was found. CEA reliability reporting is described as voluntary and uneven (17 of 36 DISCOMs report SAIFI/SAIDI, per a
2025 review; **unverified**). The RDSS smart-metering status reports (CEA, 2025) say DT and feeder meter data
"can be used" to compute SAIDI/SAIFI at DT level, but no published DT-level series was found (**unverified**: CEA
PDF not opened).

**F1.3 Delhi's regulatory outage rules give concrete durations (A, opened).** DERC Delhi Electricity Supply Code and
Performance Standards (Fourth Amendment) Regulations 2016, notification F.17(85)/Engg./DERC/2013-14/4074, Schedule-I:
- DT failed/burnt, >100 consumers: temporary restoration by mobile or backup transformer **within 2 h**;
  replacement of the failed transformer **within 48 h**.
- Roster load shedding affecting >100 consumers: "the load shedding in a particular area shall not exceed **two hours
  in a stretch**."
- Scheduled outages: "shall not exceed **12 hours**" and restore by 6 pm.
- Grid (33/66 kV) and power-transformer failure: alternate supply within 2 h; "roster load shedding may be carried out
  to avoid overloading of alternate source"; power-transformer replacement within 15 days.

Internal inconsistency to flag: the Schedule-III compensation table (art. 6(iv)) in the same document reads
"Replacement of failed transformer within **eight** hours", which contradicts the 48 h in Schedule-I. Treat 48 h as
the standard and 8 h as a probable typo until the gazette is checked (**unresolved**).

**F1.4 Indian DT-level storage precedent is larger than our 100 kWh (B, opened).** Tata Power / ADB press release
(Apr 2023): ADB debentures ₹1.5 billion plus a US$2 m grant for "a pilot battery energy storage system", described as
**10 MWh**, "South Asia's first grid-scaled energy storage project at the distribution transformer level", with a
planned further 50 MWh. The press release does not say how many DTs the 10 MWh spans; it is a network pilot, not one
transformer. The repo's earlier note of a "Rani Bagh 150 kW / 528 kWh" TPDDL precedent was **not** opened in this pass
and conflicts in scale with the 10 MWh figure; reconcile before the deck (**unresolved**). BRPL's 20 MW / 40 MWh
Kilokari project is substation-level (search summary; **unverified**), not DT-level.

**F1.5 Critical-load definitions are not codified in India (A/C, gap).** A Meghalaya High Court PIL record (search
summary, **unverified**) says hospitals are "by and large" exempt from power cuts only if on a high-tension feeder, and
that the state's own civil hospital lacked a full HT feeder: exemption depends on feeder configuration, not a legal
category. Punjab's PSERC (2011 petition, **unverified**) lists hospitals, railway stations, P&T, defence, AIR/TV, water
and sewerage as essential services during peak-load restrictions. No UPERC or CEA definition of "critical load" was
found. Pakistan's NEPRA (2024, **unverified**) and South Africa's Eskom (exempts 25 health establishments; **unverified**)
show rule-based examples.

**F1.6 Heat and outage coincide (C).** UP in May 2026: peak demand 30 476 MW on 22 May, daily generation shortfalls
of 2 638–4 529 MW between 15 and 22 May, and rural supply of 8–10 h/day against an 18 h target (KNN, UNI, Dynamite News;
all press, **unverified** because only snippets were read). This supports a "heat + supply-shortfall" outage scenario
driven by evening demand, not by random Poisson outages.

**F1.7 Back-to-back outages and low SoC at outage start (gap in our model).** No source gives inter-arrival or
SoC-at-start distributions for Indian outages. The ESMI data could in principle give the inter-arrival distribution
(outage starts per site, from the 2014–15 1-minute files already processed in #95); this is a cheap extension
(see E1). **Not yet extracted.**

### Interpretation

The current stress scenario is a deterministic window chosen so the battery is short, on the three hottest days,
with a 15 kW battery. It proves the reserve logic can matter, but a reviewer will read it as the case where we win.
A design-neutral set would sample outage start hour (evening-weighted), duration from the ESMI fit, back-to-back
events, initial SoC, critical-load size, and heat-coincidence, and then report the **fraction of draws** in which
essential EENS is non-zero for each controller, with a paired bootstrap CI on the difference.

### Recommendation

1. Replace the single-window stress story with a **sampled outage family** (E1, P0). Report P(EENS > 0) and
   E[EENS | EENS > 0] per controller, not only the mean.
2. Use the Delhi 2 h temporary-restore and 48 h replacement as the **outage-duration prior** for a DT-failure event
   (E5), labelled as Delhi regulatory targets, not measured Indian outcomes.
3. Do not claim "critical loads are protected" in the pitch; say "essential EENS under sampled outages, synthetic
   loads".

---

## W2 — Forecasting adds nothing (oracle ≈ DT Guardian)

### Findings

**F2.1 The value of forecast quality is bounded by EVPI/VSS, and the bounds depend on structure (A, abstract opened).**
Escudero, Garín, Merino and Pérez-Sainz de Rozas (2007), "The value of the stochastic solution in multistage
problems", *TOP* 15(1):48–64, DOI 10.1007/S11750-007-0005-4. The abstract (opened via repository record) extends
EVPI (the most one should pay for perfect information) and VSS (the cost of replacing uncertainty by its mean) to
multistage models and says the bounds "depend substantially on the structure of the problem". **So the oracle-minus-
controller gap is not a general measure of forecast value**: it is bounded by the problem structure, and in our case
(reserve logic that is already conservative) a small gap is expected whenever the forecast errors are small compared
with the headroom. This is the honest reason to expect "oracle ≈ DTG" in persistence-free runs.

**F2.2 Battery-MPC evidence (unverified).** A search summary reports that stochastic MPC recovers 83 % of the ideal
battery value versus 73 % for deterministic MPC, relative to perfect-information MPC. **Not opened; do not cite.**

**F2.3 IMD heatwave declaration has a built-in one-day lag (A, opened).** IMD FAQ "What is heat wave?" (mausam.imd.gov.in,
undated PDF, opened 2026-10-22): a heat wave is considered when a station's maximum temperature reaches at least
40 °C on the plains, with departure from normal of 4.5–6.4 °C (severe > 6.4 °C) **or** actual Tmax ≥ 45 °C (severe
≥ 47 °C). The declaration requires the criteria to be met at **at least 2 stations in a meteorological sub-division
for at least two consecutive days, and it is declared on the second day**. Consequence for W2: a forecaster that
predicts "heatwave day" can be right on day 1 and still not be an official heatwave until day 2. The onset-error
scenario must model this lag, not only the temperature error.

**F2.4 Heatwave onset forecast skill (unverified).** IITM's extended-range heatwave system (PMC6588722,
"Real time extended range prediction of heat waves over India") is said to predict onset, duration and demise, with
the authors noting that short-range (2–3 day) forecasts are more reliable for onset timing. Snippet only; **not opened**.
No IMD onset-day error statistics were found.

**F2.5 Festival and EV surges (C/unverified).** Diwali 2025 national peak fell to 180.14 GW from 182.87 GW the previous
year (News Arena; snippet, **unverified**). Chhath: no grid data found. National peaks in 2026 reached 256–270 GW
depending on the source, and sources disagree on the date (press; **unverified**). Festival spikes are small compared
with heat-driven peaks, so they are a weak case for forecast value.

**F2.6 EV-surge overload (unverified, from snippets).** Cuenca (Ecuador) 50 kVA feeder: utilisation ~59 % → ~90 % at
15 % EV penetration (secondary summary). SMUD managed-charging slides (C): transformers with ≥5 % overload probability
fall ~25 % versus unmanaged charging (1 000 Monte Carlo runs). Denmark 160-household feeder (MDPI 2025): fully
coordinated EV–PV–battery cuts overload hours in 2025 by 39 %. **All unverified; none opened.** They are the
experiment targets for E9, not numbers for the deck.

**F2.7 Indian feeder load-forecast error (unverified, old).** Reliance Energy Mumbai (IEEE, 2006): MAPE 2.89 % over
Aug 2004–May 2005 with similar-day linear models (snippet). CSTEP Karnataka 2018: short-term forecasts within a
10 % margin; national energy overestimated by 12 % and peak by 18.6 % for 2011–16 (snippet). Odisha LSTM (2024):
MAPE 0.21 % for one month (snippet; suspicious, check the evaluation). **None opened.** No Indian feeder-level MAPE
for 15-minute data was found.

**F2.8 PV ramps and dust (unverified, mostly non-India).** Mazumdar, Saquib & Das (2014, *Solar Energy*): statistical
ramp model validated on a Karnataka MW plant (abstract only). NREL Fontana study (1-min, US): 37 ramp events a year
above 50 % of rated output per minute, largest 2.20 MW/min (snippet). Aerosols/dust: ~9.6 % annual solar loss in India
in 2023 (secondary) and 10–21 % across six states 1990–2023 (secondary). **None opened.** Dust and cloud effects
are mainly average-output effects, and the 15-min grid cannot see per-minute ramps; a 1-min PV variant is needed to
test any ramp claim (E10, P2).

### Interpretation

The honest framing is that **forecast quality matters when heat onset or EV load arrives faster than the reserve logic
can react**, which the current scenario set does not contain (heatwave_2024 uses the observed weather, and
`forecast_miss_4C` is not different from `hot_evening`: R16 shows identical EENS, availability and peak). So the
result "forecast adds nothing" is a statement about our scenarios, not a general fact about forecasting.

### Recommendation

1. Add an **onset-lag scenario** that declares the heatwave on IMD's second day (F2.3) and an **EV surge** scenario
   (E4, E9). Run the quantile forecaster, persistence and oracle on them.
2. Report the forecast-value gap as a **share of the no-control-to-oracle gap** and state the VSS-style caveat.
3. Pitch: "the controller is forecast-robust: forecast error costs X % of the oracle gain on sampled heat onsets" only
   after E4 runs. Until then, use the fallback framing: "the reserve logic is forecast-light by design; forecasting is
   an upgrade path, measured in E4".

---

## W3 — Modern Star-2 DTs barely need us; value beyond ageing is unmeasured

### Findings

**F3.1 National DT failure rate (C, opened; primary unverified).** Mercom India, 28 Nov 2025 (B.S. Nagaraj), reporting a
CEA standardisation-cell meeting: national DT failure rate "around 10 % or nearly 1.3 million failures annually";
Kerala 1.9 %; "some northern states exceeded 20 %"; Tata Power-DDL and CESL about 0.5 %. Moisture ingress is cited as
~90 % of failures. The primary CEA O&M guideline (cea.nic.in, Mar 2023) states the same 10 % assumption in the
search snippet, but **the PDF is behind a CEA login and was not opened**, so it stays unverified.
- My arithmetic: 1.3 million failures ÷ 10 % ⇒ about **1.3 crore** installed DTs. This conflicts with the "70 lakh"
  figure in the BIS action-research summary (search snippet, S5 below), which is also quoted as "6–8 lakh failures a
  year" and "12–15 %" failure rate. The BIS PDF was opened only in its first page, which does not contain these
  numbers, so the 70-lakh figure is **unverified**. Resolve before quoting either.

**F3.2 DT replacement and restoration (A, Delhi).** See F1.3: Delhi 2 h temporary supply, 48 h replacement. Replacement
time for other states is unverified (search summaries: Puducherry 24–48 h; Haryana 24–48 h target with equipment
shortages; Tripura schedules 5–24 h by area type; all unverified).

**F3.3 Compensation per outage hour (A, Delhi, opened).** DERC Schedule-III art. 6(iv): compensation for DT failure
affecting >100 consumers is **₹50 per consumer per hour for the first two hours, then ₹100 per consumer per hour**
(the document's wording is "Rs. 50 per hour per consumer for first two hours of default thereafter Rs. 100 per hour per
consumer"). UPERC's SoP (₹20/kW/hr urban, already in the repo) is the UP equivalent for shortfall kWh.

**F3.4 Customer-hours and ageing cost per failure (my arithmetic on repo + DERC numbers, not a source).** With 340
customers (`config`) and the Delhi standard (2 h temporary, 48 h replacement):
- Customer-hours lost per DT failure ≈ 340 × 2 h (temporary restore) + 340 × (48 − 2) h if no temporary restore is
  available ≈ **680 to 16 320 customer-hours**, depending on whether a backup transformer is available.
- Compensation exposure under the Delhi rule ≈ 340 × ₹50 × 2 h + 340 × ₹100 × 46 h ≈ **₹1.6 million per failure** if the
  rule applied to the whole 48 h (illustrative, not UP law).
- Ageing cost of one hour of loss of life = ₹3.33 (F0 arithmetic). **The reliability and compensation value of a
  failure is orders of magnitude above the ageing value of the same hours.** This is the strongest data-based reason to
  reframe the controller's value as reliability, and it needs a failure-probability reduction to be real.

**F3.5 Star-rating and fleet composition (A/C, partly unverified).** Ministry of Power amended the 2009 DT efficiency
standard on 23 Dec 2025 (search summaries; the gazette was not opened): all DTs made, bought or sold must pass type
tests under IS 2026 (Part 1):2011 and carry the BIS mark; the new loss tables are valid 1 Jan 2027–31 Dec 2029 and cover
1- to 5-star levels. CEA's level-based recommendation: Level 1 below 100 kVA, Level 2 at 100 kVA and above (summary,
unverified). **No source found on the share of non-star or repaired DTs in service.** The 200 kVA "Star-2" assumption
in the repo is therefore a design choice, not a fleet statistic.

**F3.6 Real DT loading distributions (C, unverified).** A vendor case study for an unnamed Indian utility (about 3 000
DTs, monthly meter data): 1 % of DTs loaded beyond rating, 1 % above 80 %, 22 % under-loaded, 11 % with phase imbalance
(securemeters.com case study; snippet, **unverified**). BRPL's CIGRE 2026 paper (title only): DT failure rate from
0.26 % (FY24-25) to 0 % in the first two quarters of FY25-26 (snippet, **unverified**). Non-Indian overload-hour studies
exist (Ameren Illinois AMI; Iowa tool; PLN Indonesia, daily loss hours), all unverified.

**F3.7 Value streams beyond ageing (A/B, partly unverified).** Hosting capacity: GIZ/Energynautics (Tier B, already in
the repo): urban Delhi 0.55–1.00 pu, rising to 0.80–1.30 with storage peak-shaving. UPERC RSPV Regulations 2019 allow
aggregate rooftop PV up to 100 % of DT capacity (Tier A, from repo notes). **Augmentation deferral ₹/kVA: no
verified RDSS unit-cost norm found.** Market listings for a 200 kVA oil-cooled 11/0.433 kV unit range ₹1.8–3.8 lakh
(Samtronix, Elen, a Thane supplier; C, listing prices, **unverified** as they were not opened). This is well below the
repo's ₹6 lakh replacement cost, which probably includes installation (Tier C vs repo point value; reconcile).

### Interpretation

Three points for the pitch: (i) the ageing saving is real but small; (ii) the value that matters to a DISCOM is
**failure and restoration exposure**, which the controller can affect only through peak reduction and through
hot-spot avoidance during a loaded outage; (iii) the failure-rate link is unproven and must be stated as a
conditional: "if the failure hazard is a function of hot-spot exposure, then …". Without that link, the controller's
value stays in the reliability of essential loads, which is W1.

### Recommendation

1. Add a **fleet of 3–5 DTs** (E6) with the loading mix above as the calibration target for the "legacy" DT, and run the
   headline grid on each. Report ageing, EENS, and an **expected-compensation** post-processing column (F3.4) with the
   Delhi rule and the UPERC rule as two labelled sensitivities.
2. Replace the single "ageing ₹" headline with a value-stream table: ageing ₹, avoided compensation ₹ (conditional),
   avoided customer-hours (conditional), hosting-capacity headroom (kVA, from E8).
3. Do not claim failures are avoided. Claim "hot-spot exposure during loaded outages falls by X °C-hours in sampled
   scenarios".

---

## W4 — Fairness costs performance and shows no visible benefit

### Findings

**F4.1 Metric choice matters and the degenerate case is real (A/unverified).** Jain's index ranges from 1/n to 1 and is
defined against an ideal allocation (Jain's original framing; the 1984 DEC-TR-301 report was **not opened**; cited
from search summaries only). Max-min is the usual reference allocation in the DR and curtailment literature
(snippets; **unverified**). A 2026 arXiv paper on dynamic operating envelopes (arXiv:2608.23444) uses Jain on
acceptance ratios and Gini on cumulative curtailment (snippet; **unverified**). Repo: `fairness_jain_index` is
degenerate at near-zero curtailment (heatwave_2024: 0.091 with 0.1 kWh curtailed), so the metric needs a guard.

**F4.2 Gini normalisation differs across papers (unverified).** One convention normalises to a maximum of 1 and another
to (n−1)/n (search summary). Pin the convention in `docs/metrics.md` before comparing across runs.

**F4.3 Jain can hide losers (unverified).** Reported practice: publish worst-case delivery next to Jain, since Jain
can look fine while individual feeders are under-served (search summary; **unverified**).

**F4.4 Equal curtailment is not equal burden (unverified).** Fairness can mean equal kWh curtailed or equal fraction of
baseline; the answer changes with location and load size (search summary; **unverified**). Our Jain is on
curtailed minutes per circuit (repo `docs/metrics.md`), which is neither.

**F4.5 Indian rostering rules (A, Delhi, opened).** DERC 2016 Schedule-I (ix): roster load shedding affecting >100
consumers must not exceed **two hours in a stretch** in a given area; Schedule-III: compensation ₹50/₹100 per consumer per
hour (F3.3). This is a concrete equity-by-rotation rule that our rotation logic can be tested against.

**F4.6 Other Indian and foreign rules (unverified).** Maharashtra MERC load-shedding protocol (agricultural feeders:
8 h day / 10 h night on rotation in a critical system condition; search summary, **unverified**). Brookings India
working paper on BESCOM feeders (rural and non-Bangalore urban feeders get worse supply than Bangalore city; no proof of
time-specific rotation; snippet, **unverified**). Pakistan NEPRA (rotate non-discriminatorily, principle of
proportionality, hospital exemptions; **unverified**).

### Interpretation

The current result (fairness costs performance, no visible benefit) is what one should expect when the scenario set has
no repeated curtailment. The fairness term acts on a few curtailed kWh, so over one or three days it can only move
burden around a little. The benefit should show up over **multi-day repeated curtailment**, where a controller without
rotation keeps curtailing the same circuit. That scenario does not exist yet. The metric guard is needed first.

### Recommendation

1. Add a **repeated multi-day curtailment scenario** (E7, P0): a 5-day heat block with a forced daily curtailment budget,
   comparing (a) DTG with fairness, (b) DTG without fairness, (c) an explicit round-robin rotation baseline, and (d)
   max-min on the curtailment fractions. Report worst-circuit curtailed hours, Gini, and Jain on fractions.
2. Guard Jain and Gini: return `n/a` below a minimum curtailed-kWh threshold (proposed parameter P17).
3. Pitch: "fairness is a rotation rule with a measured worst-household cost" only after E7 runs. Until then: "fairness
   is a soft term that does not change essential outcomes" (supported by results-v1).

---

## W5 — One synthetic DT, no CIs; need a Monte Carlo and a fleet

### Findings

**F5.1 MC and paired-comparison practice (unverified; method notes).** Search summaries of two arXiv papers (2404.12967
on bootstrap CIs, which found the studentised interval best for coverage; 1712.03686 on pairwise comparisons) were
**not opened**. The general practice below is my synthesis, not sourced:
- Use **common random numbers**: every controller sees the same weather, outage, load and seed draws, and the
  comparison is on per-draw differences.
- Bootstrap the **per-draw differences**, by scenario; use a block bootstrap only if a within-run trace is resampled.
- Correct for the number of contrasts (Holm) when comparing DTG to several baselines.
- Validate coverage on a synthetic world with a known gap before trusting the CI.

**F5.2 Public datasets usable as extra DTs (A/B, opened where noted).**
- **Prayas eMARC** (opened blog, 30 Jul 2019): 115 households, Jan 2018–Jun 2020, minute-level smart-meter data;
  urban Pune and semi-urban/rural Pune, Aurangabad, **Kanpur Rural and Gonda (UP)**; on Harvard Dataverse. Licence:
  **CC0 1.0** per `docs/data-emarc.md` (metadata field, read in the repo, not re-opened today). Tier B. Use for
  household load shapes and UP rural DT composition.
- **Low Carbon London, refactored** (Tindemans, 4TU.ResearchData, DOI 10.4121/fbbe775b-48d8-469f-a39b-b64488bfd6fd.v1,
  12 Sep 2023; 4 443 households, half-hourly, 2013, Std tariff only): the record's description (search summary) says
  it is derived from UK Power Networks data under **CC-BY**. The record page itself was **not opened** (fetch timed out),
  so the licence field is unverified. UK Data Service SN 7857 (restricted version) requires registration and an end-user
  licence (unverified). Tier B. Use only as a **non-Indian** shape sanity check.
- **IIT Bombay 60-apartment dataset** (Figshare, 1-hour downsampled, 39 CSV files, 2016–18): the share link says it is
  shared privately and the licence was not seen; the columns in the snippet are voltage only (unverified). **Not usable
  until licence and columns are confirmed.**
- **ESMI** (CC0; repo `docs/data-esmi.md`): outage shapes, already used.
- **UK-DALE** (arXiv 1404.0284; appliance-level, 5 UK homes): for appliance shapes only; licence not checked. Unverified.
- **Telangana DISCOM monthly consumption** (AIKosh/data.gov.in, Open Government Licence per snippet; monthly): not
  useful for half-hourly DT work (unverified).

**F5.3 Fleet composition sources (C, unverified).** The DT loading mix in F3.6 is the only Indian loading-distribution
number found, and it is a vendor summary. Use it as an **order-of-magnitude calibration target**, not a fleet.

### Interpretation

The MC harness (#115, PR #140) is the right tool; what is missing is (i) a paired design with common random numbers,
(ii) a set of DTs with parameters that differ on the axes that matter (loading headroom, ageing, outage exposure), and
(iii) a stated CI method. Public Indian half-hourly DT data do not exist; eMARC is household-level and UP-rural
(useful), ESMI is outage-only (already used), and no DT-level Indian series is public.

### Recommendation

1. **Representative fleet of 3 DTs** (E6, P0), all synthetic, parameters labelled with sources:
   - DT-REF (existing, 200 kVA, 340 customers, star-2 design);
   - DT-LEGACY: same kVA, loading mix at the vendor "beyond rating/80 %" share (1 % / 1 %), older thermal profile (the
     repo's `legacy_dt` or IEC example profile, labelled as a sensitivity), lower headroom;
   - DT-RURAL: 60–100 customers, eMARC rural household shapes (Gonda / Kanpur Rural), higher evening share, ESMI rural
     outage shape (already fitted), heat exposure at the UP May 2026 level.
2. **Paired MC**: N = 200 draws per scenario (not 20; the existing plan), common random numbers, bootstrap CI on the
   per-draw difference, Holm across contrasts. Report CI for essential EENS, ageing ₹, peak pu, and the value-stream
   columns.
3. Do not use the Low Carbon London or IIT Bombay data in the deck until licence and columns are opened.

---

## Proposed parameters

Range = **Monte Carlo uncertainty only** (per `config/assumptions.yaml` convention). Definitional thresholds have range
`null`. No yaml was edited. Tier: A/B/C per §Evidence rules. "Opened" = yes if the cited page was read.

| Name | Value | Range (MC only) | Unit | Source (URL, title, date, page) | Tier | Opened | Intended yaml key |
|---|---|---|---|---|---|---|---|
| DT failure rate | 0.10 | [0.005, 0.20] | per DT per yr | Mercom India 28 Nov 2025 citing CEA standardisation cell, para 2–3 (https://mercomindia.com/cea-steps-in-as-distribution-transformer-failures-hit-1-3-million-a-year); lower bound Tata Power-DDL/CESL 0.5 %, upper bound "some northern states > 20 %" | C (primary CEA O&M guideline unverified) | yes (press) | `reliability.dt_failure_rate_per_yr` (new) |
| DT replacement time | 48 | [24, 48] | h | DERC Fourth Amendment Regulations 2016, Schedule-I item (iv) (https://www.derc.gov.in/sites/default/files/4th-Amendment-SOP.pdf) | A | yes | `reliability.dt_replacement_h` (new) |
| DT temporary restore | 2 | [2, 4] | h | DERC 2016, Schedule-I item (iv); Tata Power-DDL 4 h (supply code, snippet only) | A | yes | `reliability.dt_temp_restore_h` (new) |
| Roster shed max stretch | 2 | [1, 2] | h | DERC 2016, Schedule-I item (ix) | A | yes | `events.roster_max_stretch_h` (new) |
| Scheduled outage max | 12 | null (legal cap) | h | DERC 2016, Schedule-I item (viii) | A | yes | `events.scheduled_outage_max_h` (new) |
| Outage compensation (Delhi) | 100 | [50, 100] | ₹ per consumer per h | DERC 2016, Schedule-III art. 6(iv) and (ix) | A (Delhi only) | yes | `economics.outage_comp_inr_per_consumer_h` (new; post-processing only) |
| IMD heatwave Tmax, plains | 40 | null (definition) | °C | IMD FAQ "What is heat wave?" (https://mausam.imd.gov.in/pdfs/heatcolduser/Definition.pdf) | A | yes | `weather.imd_heatwave_plains_tmax_c` (new) |
| IMD departure, heatwave / severe | 4.5 / 6.4 | null | °C | same IMD FAQ | A | yes | `weather.imd_departure_c`, `weather.imd_severe_departure_c` (new) |
| IMD declaration lag | 1 | [0, 1] | day | same IMD FAQ (declared on second day of criteria at ≥2 stations) | A | yes | `forecast.heatwave_declaration_lag_days` (new) |
| Heat supply crisis, rural | 8 | [8, 10] | h per day | UNI report on UP May 2026 (press; snippet only) | C | no | `events.heat_supply_crisis_h_per_day` (scenario only) |
| Overloaded DT share, legacy calibration | 0.01 | [0.00, 0.05] | fraction of DTs | securemeters.com case study, unnamed Indian utility (snippet) | C | no | `calibration.fleet_loading.overloaded_share` (new) |
| DT replacement cost, lower bound | 180 000 | [180 000, 650 000] (point 600 000 unchanged) | ₹ per DT | Samtronix/Elen/Thane listings for 200 kVA (snippets); UPERC Cost Data Book (already in repo) | C (listing) / A (book) | no (listings) | `dispatch.ageing.dt_replacement_cost_inr` (range only) |
| Jain / Gini guard | 5 | [1, 10] | kWh curtailed | design choice; motivated by heatwave_2024 (Jain 0.091 at 0.1 kWh) | none | n/a (repo) | `dispatch.fairness.indices.min_curtailed_kwh` (new) |
| Feeder MAPE prior | 2.9 | [2, 10] | % | Reliance Energy, Mumbai, IEEE 2006 (snippet) | unverified | no | `forecast.feeder_mape_prior` (scenario prior, do not use until opened) |
| Battery SoC at outage start | 1.0 | [0.2, 1.0] | fraction | design sweep (no source) | none | n/a | `events.outage_start_soc` (new; sweep) |
| BESS precedent (not a parameter) | 10 | n/a | MWh | Tata Power / ADB press release, Apr 2023 (https://www.tatapower.com/news-and-media/media-releases/adb-tata-power-sign-deal-to-enhance-delhis-power-distribution-through-grid-enhancements-and-battery-energy-storage-system) | B | yes | none (cite only) |

## Proposed experiments for results-v3 / MC

Cost: "laptop-FAST" = a 1-day or 3-day FAST run, minutes, OK under the thermal rule (check `sensors | grep Tctl`
before local runs). "Kaggle" = full length, 4 vCPU; results-v1 took 5 762 s for 80 cells (≈72 s per cell),
so 200 draws × 4 controllers × 3 scenarios ≈ 2 400 cells ≈ 48 CPU-hours → shard over ~10 kernels. Expected direction is
my reasoning from the evidence above, not a result.

| ID | Priority | Weakness | What it tests | Expected direction | Laptop-FAST | Kaggle | Notes |
|---|---|---|---|---|---|---|---|
| E1 | P0 | W1 | Sampled outage family: start hour (evening-weighted), duration (ESMI fit), back-to-back events (Poisson inter-arrival from ESMI minutes), initial SoC 0.2–1.0, critical-load 3/5/10 kW; metric = P(EENS>0) and E[EENS given >0] | DTG reduces EENS more when SoC is low and events are back-to-back; the 22:00–04:00 window result is one corner, not the mean | 1-day sanity only | yes, sharded | Replace the single window as the headline |
| E2 | P0 | W5 | Paired MC, N = 200, common random numbers, bootstrap CI on per-draw differences, Holm across contrasts | Controller ordering holds in the mean; CI width tells whether the −31 % vs battery-only is distinguishable | no | yes | Subsumes the 20-draw pilot in #140 |
| E3 | P0 | W2 | Forecast-value run: persistence vs quantile forecaster vs oracle on heat-onset and EV-surge scenarios; report gap as share of no-control-to-oracle | Forecast matters only when onset is late or the surge is sharp; gap small in hot_evening | 1-day | yes | Needs the quantile forecaster in the grid (STATUS item 5) |
| E4 | P0 | W2 | Onset-lag scenario: heat declared on IMD day 2 (F2.3); model the official heatwave flag as lagged | Lagged declaration raises peak and ageing for DTG-without-forecast; quantifies the cost of late detection | 1-day | yes | Uses the IMD two-day rule as a scenario switch |
| E5 | P0 | W3 | DT-failure event: 2 h temporary restore and 48 h replacement; count customer-hours and compensation under the Delhi rule (labelled) with and without backup | Value is in customer-hours and compensation, not ageing; ageing ₹ per run is ~₹3 per hour of loss of life | post-processing only | no | Table of value streams, conditional on failure |
| E6 | P0 | W3, W5 | 3-DT fleet (DT-REF, DT-LEGACY, DT-RURAL) with the parameters above, headline grid | Largest ageing and peak gains on DT-LEGACY; small on DT-REF (as in results-v1) | 1-day each | yes | Answers "who needs us" with a table, not a claim |
| E7 | P0 | W4 | Repeated multi-day curtailment: 5-day heat block, daily curtailment budget; DTG with and without fairness vs round-robin rotation vs max-min on fractions | Fairness term lowers worst-circuit curtailed hours at a small EENS or cost penalty; no effect on 1-day runs | 3-day FAST | 5-day full | Gives the W4 "visible benefit" test |
| E8 | P0 | W4 | Jain/Gini guard (P17) and worst-circuit reporting; re-score results-v1 | Removes the 0.091 artefact; no change to dispatch | yes (post-processing) | no | Metric fix before any fairness claim |
| E9 | P1 | W2, W3 | EV surge at 15 / 30 / 50 % penetration (uncoordinated vs DTG vs DTG+battery); overload minutes and hot-spot | DTG reduces overload minutes; magnitude unknown (literature 25–40 % unverified) | 1-day at 15 % | yes | Sets the EV-surge value |
| E10 | P2 | W2 | 1-min PV ramp injection (cloud / dust); check whether 15-min MPC reacts | Little effect at 15-min resolution; needs a sub-step controller to show value | 1-day | no | Expected negative; report it honestly |
| E11 | P1 | W1 | Critical-load sweep 3 / 5 / 10 / 20 kW at fixed battery | EENS scales with critical load; ranking unchanged | yes | optional | Shows the battery-to-load ratio that matters |
| E12 | P1 | W1 | Topology: critical_bus vs lv_busbar across the sampled family (E1) | lv_busbar helps peak but cannot cover critical-bus outage alone | no | yes | Ties to the battery story |
| E13 | P2 | W5 | Coverage check of the bootstrap on a synthetic world with known gap | Nominal 95 % coverage within a few points | yes | no | Validates the CI method before E2 |

## Pitch implications

| Claim | Verdict | Why | Evidence |
|---|---|---|---|
| "−53 % essential EENS vs no control" | **Soften** | One hand-built scenario, 3 hottest days, 30 kWh battery; CI not yet computed | results-v1; scenario YAML; E1, E2 |
| "Controller protects critical loads" | **Soften** | EENS is 0 in 8 of 10 scenarios; the claim holds only in sampled stress cases | results-v1 |
| "Forecasting improves dispatch" | **Drop until E3/E4** | Oracle ≈ DTG on persistence grid; VSS/EVPI bounds are structure-dependent | results-v1; Escudero 2007 (A) |
| "Multi-constraint controller; detects which limit binds" | **Supported** | Mechanism runs; reverse-flow and voltage constraints in code; supported by the thermal/PV evidence in the directions doc | repo; evidence-2026-10-21b |
| "Star-2 DT rarely thermally stressed" | **Supported, narrow** | Our own R1 (1.38 pu heatwave → 102 °C); design peak 0.89 pu with evidence-based loads | run R1 |
| "Ageing saving is the main value" | **Drop** | ₹3.33 per hour of loss of life vs ₹ per outage-hour exposure; ageing is not the value that matters to a DISCOM | F3.4 (my arithmetic on repo + DERC A) |
| "Value is reliability and compensation exposure" | **Supported, conditional** | Delhi compensation and restoration rules (A); failure-hazard link unproven | DERC 2016; E5 |
| "Fairness is visible to households" | **Soften** | No visible benefit in results-v1; the Jain metric is degenerate | results-v1; E7, E8 |
| "Indian DT failure rate is about 10 % a year" | **Soften** | Press citing CEA; primary unverified; BIS installed-base figure conflicts | Mercom 2025 (C); BIS (unverified) |
| "DT-level storage pilot exists (TPDDL 10 MWh)" | **Supported** | Tata Power / ADB release (B, opened) | F1.4 |
| "Heat and outage coincide in UP" | **Supported, press-level** | Multiple press reports of May 2026 supply shortfall; no official hours | F1.6 (C) |
| "Nobody else does DT-level flexibility" | **Drop** | Not tested; forbidden by our claims discipline | — |
| "Hospital/critical loads are legally protected in India" | **Drop** | No Indian legal category found; exemption is feeder-dependent | F1.5 |

## Suggested issues (not created)

1. Replace the single-window outage stress case with a sampled outage family (E1, P0).
2. Add an onset-lag heatwave scenario using the IMD two-day declaration rule (E4, P0).
3. Add a 5-day repeated-curtailment scenario and rotation baseline for fairness (E7, P0).
4. Guard Jain and Gini below a minimum curtailed-kWh threshold; document the Gini normalisation (E8, P0).
5. Build a 3-DT synthetic fleet with labelled parameters (E6, P0).
6. Run the paired MC with N = 200, common random numbers and Holm correction (E2, P0), after results-v2 code is final.
7. Post-process a value-stream table (ageing, conditional customer-hours and compensation, hosting headroom) (E5, P0).
8. Open the Low Carbon London record and the IIT Bombay share to verify licence and columns before any use.
9. Resolve the DT installed base (1.3 crore vs 70 lakh) and the failure-rate primary (CEA O&M guideline, login-gated).
10. Reconcile the TPDDL Rani Bagh 150 kW / 528 kWh note with the 10 MWh ADB pilot.
11. Check the DERC Schedule-III "8 hours" vs Schedule-I "48 hours" inconsistency against the gazette.
12. Extract the ESMI outage inter-arrival distribution (E1 prerequisite).

## Unverified items (not opened; do not cite without opening)

- CEA "Guidelines for O&M of DTs" (cea.nic.in, Mar 2023): login-gated; the 10 % assumption is only in a snippet.
- BIS AR/0059 (Sep 2020): only the first page read; the 70-lakh installed base and 6–8 lakh failures a year are snippet-only.
- Electricity (Rights of Consumers) Rules 2020 and APERC SAIFI/SAIDI practice direction (2025–26).
- 23 Dec 2025 MoP DT efficiency amendment (gazette S.O. 5967(E) not opened; Table 2–4 dates from summaries).
- IMD heatwave onset skill (PMC6588722, IITM extended-range); no IMD onset-error statistics found.
- Battery-MPC 83 % vs 73 % (search summary only).
- EV surge: Cuenca 59 → 90 %; SMUD ~25 %; Denmark 39 %.
- PV ramps and dust: Mazumdar et al. 2014; NREL Fontana (37 events, 2.20 MW/min); aerosol losses 9.6 % and 10–21 %.
- Feeder load-forecast MAPE: Reliance 2.89 %; CSTEP Karnataka ±10 %; Odisha LSTM 0.21 %.
- Festival loads: Diwali 2025 180.14 GW (News Arena); 2026 national peak (sources disagree, 257 vs 270 GW).
- UP May 2026: 30 476 MW, 8–10 h rural supply (press).
- DT loading mix (securemeters case study) and BRPL failure rate 0.26 % → 0 % (CIGRE 2026 title only).
- Market listings for 200 kVA DTs (Samtronix, Elen, Thane, Gujarat, Hyderabad).
- Delhi DERC is one state; UP supply norms (UPERC Supply Code, load-shedding hours) were **not found**.
- Jain 1984 (DEC-TR-301); Efron bootstrap; Holm correction; arXiv 2404.12967 (bootstrap CI) and 1712.03686 (pairwise comparisons).
- Low Carbon London licence field (4TU page timed out); IIT Bombay share licence; UK-DALE licence.
- Critical-load legal definitions: Meghalaya HC, Punjab PSERC 2011, Pakistan NEPRA 2024, Eskom 25 facilities, Maharashtra MERC, Brookings BESCOM feeders, Tripura/Haryana/Kashmir/Puducherry restoration targets.
- Gini normalisation conventions; Kalai-Smorodinsky critique of Jain/Gini (arXiv 2606.22463 summary).

## PROVENANCE

A row is added to `docs/PROVENANCE.md` for this document (AI-assisted research content, Claude Haiku 5.5; reviewed by:
pending, Maadhav and Sachin).
