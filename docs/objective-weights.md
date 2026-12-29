# Objective weights (₹) — issue #106

Status: evidence page for every coefficient in the DT Guardian dispatch objective. The values live in
[`config/assumptions.yaml`](../config/assumptions.yaml) (`dispatch.weights.*`, `dispatch.ageing.*`) and
appear in the generated table in [`docs/assumptions.md`](assumptions.md). This page is the evidence
behind them: the primary document, page and quote, the conversion arithmetic, the evidence tier, and
what each coefficient changes in dispatch.

**What changed in #106.** Two coefficients are now anchored to an Indian primary document
(`unmet` ← CEA/MoP Value of Lost Load, `discomfort` ← UPERC Standards of Performance compensation).
Both were previously hand-tuned. Everything else is recorded here as an explicit design choice, with
the reason. `dispatch.ageing.dt_replacement_cost_inr` was **not** replaced: the UPERC Cost Data Book
prices consumer charges, not a DISCOM's installed 200 kVA replacement, so the leaf keeps its point
value and gains a documented bracket (see [§4](#4-ageing-dt_replacement_cost_inr--not-replaced-the-book-brackets-it)).

## What this page is not

- **Not a re-tuning exercise.** No dispatcher logic changed; only `value`, `range`, `source` and `tier`
  of the objective leaves.
- **Not a welfare study.** The CEA value is an illustrative planning assumption and the UPERC value is
  a consumer-protection compensation rate. Both are used as *anchors* for order of magnitude, not as
  estimates of this neighbourhood's willingness to pay or accept.
- **Not a claim about the deck.** No number here is a result; results are separate (#56, #61).

## The objective, and the unit of every coefficient

The optimiser minimises an INR-equivalent sum over a 24 h, 96-step rolling horizon
([`src/dtg/dispatch/optimizer.py`](../src/dtg/dispatch/optimizer.py)):

| Term | Leaf(s) | Objective entry | Unit as the solver sees it |
|---|---|---|---|
| Energy | `weights.energy` | `energy × step_hours × ToD price × kWh` | ₹ per ₹ of tariff cost |
| Comfort | `weights.discomfort` | `discomfort × step_hours × BAU kW × curtailed flag` | ₹ per curtailed kWh |
| Fairness | `weights.fairness` | `fairness × max(burden − tier median, 0) × step_minutes × flag` | ₹ per minute above median |
| Ageing | `ageing.mode = economic` (default) | `replacement / design life × V × step_hours` | ₹ per step |
| Ageing (hinge mode) | `weights.ageing` | `ageing × slope × excess kW-step` | ₹ per excess kW-step |
| Battery | `weights.degradation` | `degradation × step_hours × (charge + discharge)` | ₹ per kWh throughput |
| Thermal slack | `weights.slack` | `slack × slack_kW` | ₹ per kW-step |
| Unmet energy | `weights.unmet`, `weights.unmet_essential` | `unmet × missing kWh` (non-essential); `unmet_essential × missing kWh` (critical-bus, §8) | ₹ per missing kWh |

Both time conversions are named leaves, not loose multipliers: `step_hours = 0.25` and
`step_minutes = 15`. A ₹/kW-**step** coefficient equals ₹0.25 per kW-**hour**-equivalent, so
`slack = 10,000` ₹/kW-step is ₹40,000 per kWh-equivalent of thermal overload — 285× the anchored VoLL,
which is the intended dominance relation for a safety envelope.

## 1. Coefficient table

| Leaf | Unit | Before | After | Tier | Source (short) | What it changes in dispatch |
|---|---|---:|---:|---|---|---|
| `dispatch.weights.unmet` | ₹/missing kWh | 100,000 | **140** | **A** | MoP RA Guidelines, 28 Jun 2023, Annexure D, printed p.18 of 23: "Assuming a Value of Lost Load (VoLL) of INR 140/kWh…" | The price of non-essential unserved energy: EV departure-energy shortfall and pump run-hour shortfall. Critical-bus kWh moved to `unmet_essential` (§8). A 714× drop, so non-essential shortfall now trades against comfort and thermal slack instead of dominating them. |
| `dispatch.weights.unmet_essential` | ₹/missing essential kWh | — | **100,000** | none | design choice — dominance term (two-tier value of lost load, 2026-10-22 team decision; §8) | The price of T0 critical-bus energy the battery cannot serve in an outage. Above the thermal slack per kWh (40,000), so the plan serves essential load before it accepts an overload. |
| `dispatch.weights.discomfort` | ₹/curtailed kWh | 25 | **20** | **A** | UPERC SoP Regulations 2019, Schedule-III, printed p.26 of 37: "Urban: Rs. 20/kW/hr; Rural: Rs. 10/kW/hr" | The value of a curtailed comfort kWh; 20 is about 2.5–3.5× the ToD energy price, so AC is still curtailed only to avoid a bigger penalty. Small change (25 → 20). |
| `dispatch.ageing.dt_replacement_cost_inr` | ₹ per DT | 600,000 | **600,000 (kept)** | none | UPERC Cost Data Book, Annexure-26 p.61 brackets the transformer at ₹2,24,544 (100 kVA Al) – ₹6,51,984 (250 kVA Cu); no 200 kVA or installed-cost row | Scales the economic ageing cost, hence every dispatch result. Unchanged, so it is not itself a reason to regenerate results-v2; the bracket is a sensitivity range. |
| `dispatch.weights.fairness` | ₹/min above median | 0.02 | 0.02 | none | design choice — no regulator or literature value for within-tier burden fairness | How hard the soft fairness term pushes burden back to the tier median. |
| `dispatch.weights.degradation` | ₹/kWh throughput | 1 | 1 | none | design choice — LFP throughput cost; cycle life unverified | Battery charge/discharge cycling; kept well below the VoLL so the battery is used for outages. |
| `dispatch.weights.ageing` (hinge) | ₹/excess kW-step | 5 | 5 | none | design choice — only used when `ageing.mode = hinge` | The non-default hinge ageing penalty; the default economic mode does not read it. |
| `dispatch.weights.slack` | ₹/kW-step | 10,000 | 10,000 | none | design choice — numerical dominance term for the thermal envelope | The soft price of exceeding headroom; dominates every welfare term by design. |
| `dispatch.weights.energy` | ₹ per ₹ | 1 | 1 | none | unit conversion | The tariff enters at face value; any other value would re-price energy against the UPERC tariff. |
| `dispatch.weights.step_hours` / `step_minutes` | h / min | 0.25 / 15 | 0.25 / 15 | none | physical grid conversion | Named conversions that make the ₹/kWh and ₹/kW-step units match the 15-min grid. |

## 2. `dispatch.weights.unmet` — CEA Value of Lost Load, ₹140/kWh

**Document.** Ministry of Power (RCM Division), Government of India, *Guidelines for Resource Adequacy
Planning Framework for India*, F.No.09/01/2021-RCM, New Delhi, **28 June 2023** (issued under Rule 16 of
the Electricity (Amendment) Rules, 2022; framed in consultation with the CEA). The copy we opened is the
PIB-hosted issued document:
<https://static.pib.gov.in/WriteReadData/specificdocs/documents/2023/jun/doc2023628218801.pdf>
(accessed **2026-10-22**; 27 PDF pages, printed pagination "Page N of 23").

**Quote (Annexure D, "Marginal Cost of Reducing Load Shed", printed p.18 of 23; PDF p.22).**

> "Assuming a Value of Lost Load (VoLL) of INR 140/kWh, the optimal PRM would be around 8%."

The sentence is the caption of Figure 2, an *illustration* of the calculation. The same page defines the
method: "The economic optimal planning reserve margin is the planning reserve margin at which the
marginal cost of reducing load shed is equal to the value of lost load."

**What the document does *not* say.** It does not prescribe a VoLL. The governing sentence (printed
p.14 of 23; PDF p.18) is:

> "The PRM at which the marginal cost of reducing load shed is equal to the Value of Lost Load **as
> defined by the distribution licensee** is the economically optimal PRM."

So ₹140/kWh is a CEA *illustrative assumption*, not a regulator order, and the licensee is expected to
supply its own value. Its scope is **total system load shed (unmet energy)** in a capacity-expansion
planning exercise — all unserved energy, not "essential only", and not a distribution-level reliability
value. The unit is ₹/kWh.

**Mapping.** `dispatch.weights.unmet` is the penalty per missing kWh in two non-essential places
(optimizer.py lines 481 and 506): EV departure-energy shortfall and pump daily run-hour shortfall
(converted to kWh as minutes × p_max / 60). The third place, critical-bus unserved energy during an
outage, moved to `unmet_essential` (line 589; §8). All of them are kWh, so the unit maps without a
conversion. The scope does not map exactly: a system VoLL is being used as the value of (a) a missed e-rickshaw charge and (b) a
clinic's unserved kWh. That is a **proxy**, and it is deliberately conservative for T0 (a clinic's
lost kWh is plausibly worth more than ₹140). The tier is A for the document; the scope caveat is in the
leaf's `note`.

**Range [20, 280].** Lower bound: the UPERC SoP urban supply-shortfall compensation (§3) is a regulated
*floor* on what an undelivered kWh is worth to a consumer. Upper bound: 2× the CEA illustrative value,
a design sensitivity for the scope mismatch. The old hand-tuned value 100,000 is superseded and is not
in the range: it was two to three orders of magnitude above any Indian source we found.

## 3. `dispatch.weights.discomfort` — UPERC SoP compensation, ₹20/kWh

**Document.** Uttar Pradesh Electricity Regulatory Commission, *UPERC (Standards of Performance)
Regulations, 2019*, Notification No. UPERC/Secy/Regulation/656, notified in the Uttar Pradesh Gazette in
December 2019 (the signed gazette copy opened is dated 16 December 2019):
<https://cer.iitk.ac.in/cer_docs_uploaded/UP_OTH_REG_GZT-FIN_2019-12-16_Original_3006.pdf>
(accessed **2026-10-22**; 38 scanned pages, printed pagination "Page N of 37"; OCR transcription).
The final is a scan; the digital draft on the Commission's site
(<https://www.uperc.org/App_File/Draft_UPERCSoPRegulations-pdf1011201921150PM.pdf>, p.25 of 36) is
machine-readable and carries the same three amounts, with the then-current clause reference 14.2.5
instead of 16.2.5. The quote below transcribes the final's table row.

**Quote (Schedule-III "Compensation", "Hours of Power Supply" row, printed p.26 of 37).**

> "If Consumer gets lesser supply than scheduled supply on monthly basis as per regulation 16.2.5 —
> Class-I Cities: Rs. 20/kW/hr on monthly basis; Urban: Rs. 20/kW/hr; Rural: Rs. 10/kW/hr."

**Conversion.** ₹/kW/hr is ₹/kWh for a 1 kW shortfall over one hour: the regulation prices a kWh of
undelivered supply at ₹20 (urban, Class-I) or ₹10 (rural). `discomfort` is a price per curtailed kWh,
so the units already match; no event-duration or utilisation assumption is needed. The range [10, 20]
is the regulation's own urban/rural spread, with 20 as the point because the reference DT is
peri-urban Lucknow.

**Scope caveat, stated plainly.** The regulation compensates an *involuntary* shortfall, capped at 30 %
of the consumer's fixed/demand charges in a financial year (§8.2). We use it for a *voluntary,
consented* curtailment. The reading is: a programme should not value a consented kWh above the
regulator's own price for an unconsented one, so ₹20/kWh is an upper bound on the comfort value, not a
willingness-to-accept estimate. The old design value 25 is recorded here as superseded; it is outside
the regulator range and had no source.

**Rejected candidate: "₹50/kW (max ₹500)".** The evidence pass
(row S2 and the
SoP/CGRF row) recorded "UPERC SoP / CGRF compensation ₹50/kW (max ₹500) per default". That is **not a
compensation rate**. It is the CGRF **complaint fee** table in the *UPERC (Consumer Grievance Redressal
Forum) Regulations, 2022* (Notification No. U.P.E.R.C./Secy./Regulation/2022-262, dated 21 July 2022;
<https://www.dvvnl.org/UploadFiles/UPERC%20CGRF%20REGULATIONS%202022%20ENGLISH.pdf>, printed p.26,
PDF p.11), under §3.11(e) "Complaint shall be accompanied by a fee as specified in table below":

> "Agricultural & Residential — Rs. 25 per KW (Max of Rs. 50) … Others — Rs. 50 per KW (Max of Rs. 500)"

So ₹50/kW (max ₹500) is the "Others" **fee**, and a residential consumer's fee is ₹25/kW (max ₹50).
It is not compensation, and the CGRF regulations themselves say (p.28) that any compensation "shall be
in accordance with the UPERC (Standards of Performance) Regulations, 2019". Do not use this number as
an objective weight.

## 4. Ageing `dt_replacement_cost_inr` — not replaced; the book brackets it

**Document.** Uttar Pradesh Electricity Regulatory Commission, *Cost Data Book for recovery of expenses
& other charges from prospective consumers for taking electric supply* (applicable to all distribution
licensees in UP), approved **31 December 2025**, effective not later than **12 January 2026** (UPERC letter
dated 31.12.2025). The UPERC-hosted copy is
<https://www.uperc.org/App_File/CostDataBook-2025-PDF1231202551248PM.pdf> (65 pp, accessed
**2026-10-22**; scanned, OCR transcription); UPPCL forwards it as "Cost Data Book-2026"
(<https://uppcl.org/site/writereaddata/siteContent/202601051336566976Cost%20Data%20Book_2026.pdf>,
67 pp). Printed page numbers agree across the two copies for the tables below.

**What the book contains (Annexure-26, "Cost of Transformers to be charged by the Licensee", printed
p.61).**

> "5 100 KVA Aluminium wound TFs 224544
> 6 250 KVA Copper Wound TFs 651984 …
> All transformers shall be of at least Level-1 rating."

There is **no 200 kVA row**, and the heading scopes the table to "In Case T/F installed by the licensee
at the consumer premises". The nearest data points are ₹2,24,544 for a 100 kVA aluminium unit and
₹6,51,984 for a 250 kVA copper unit. The book also gives a complete small substation (Annexure-1,
printed p.20):

> "(i) Cost of 25 kVA S/S on PCC Pole (Annexure-24) = Rs. 144543"

and an 11 kV independent bay (Annexure-30, printed p.65: VCB + pole + cable + labour, "Grand Total
6,60,984").

**Why the candidate values do not replace the leaf.**

- "DT cost ≈ ₹1.45 lakh" is a complete **25 kVA** PTW substation on a PCC pole, not a 200 kVA DT. At
  ₹1,44,543 / 25 kVA it is ₹5,782/kVA — a useful cross-check, not a 200 kVA cost.
- "₹2.70 lakh per substation" was **not found** as a row in either copy of the book. The 200 kVA-class row in
  Chapter 5B is a *supply affording charge* for a 167–200 kVA HT connection (₹2,48,280 overhead /
  ₹2,65,110 underground, printed p.12), a line-installation charge, not a transformer.
- "₹5,381/kVA system" was **not found** anywhere in either UPERC copy of the book (full-text OCR search) and
  no primary source for it was located. It must not be used.
- The book prices **charges to prospective consumers**, not a DISCOM's installed replacement cost
  (transformer + plinth/fencing + LV/HT connection + dismantling + labour). Those two are not the same
  quantity.

**Decision.** Keep `value = 600,000` and `tier = none`; document the book bracket in `source` and keep
the `range [300000, 1200000]` as the sensitivity bracket. The point sits inside the book's material
bracket (₹2.25 lakh to ₹6.52 lakh) plus civil works, and no primary source we found supports a different
point estimate. **This leaf is therefore a design choice, not an anchored value**, and the issue's "or is
explicitly marked design choice" branch applies.

## 5. What we could not verify

| Candidate / claim | Result |
|---|---|
| CEA **prescribes** VoLL ₹140/kWh | No. The RA Guidelines prescribe a *method* and leave VoLL "as defined by the distribution licensee"; ₹140/kWh is the illustrative figure in Annexure D, Figure 2. |
| VoLL applies to *essential* unserved energy only | No. The illustration values total system load shed (all unmet energy). Using it for T0 essential energy is our proxy, and it under-values a clinic's lost kWh. |
| UPERC **compensation** ₹50/kW (max ₹500) | No. That is the CGRF 2022 complaint **fee** for the "Others" category (residential: ₹25/kW, max ₹50). Compensation is governed by the SoP Regulations 2019. |
| DT substation cost ₹1.45–2.70 lakh | Only ₹1,44,543 is verified, and it is a complete **25 kVA** substation. No ₹2.70 lakh substation row was found. |
| System capacity cost ₹5,381/kVA | Not found in either UPERC copy of the Cost Data Book (full-text search); no primary source located. Not used. |
| A 200 kVA installed DT replacement cost | No primary row exists in the Cost Data Book; the book brackets material cost only. Hence tier `none`. |
| `dispatch.ageing.design_life_h` = 180,000 h | Not verified against IEC 60076-7 / IS 2026-7 (both paywalled to us). Remains a flagged design choice, and it scales the economic ageing cost exactly like the replacement cost does. |
| A second independent Indian VoLL estimate | Not found in the sources we opened; the range is therefore a design bracket, not a confidence interval. |

## 6. Old vs new dispatch — two scenarios, like for like

The runs change only `dispatch.weights.unmet` (100,000 → 140) and `dispatch.weights.discomfort`
(25 → 20), same scenario and seed otherwise. The comparison script is a throwaway in `/tmp` and is not
committed; the raw output is in the PR.

Runs: `dt_guardian`, persistence forecaster, seed 20261207, committed weather, 3 days, synthetic
loads. Old = `unmet 100000`, `discomfort 25`; new = `unmet 140`, `discomfort 20`. Both cases pass the
overrides explicitly, so the comparison does not depend on the state of the working tree.

| Metric | `hot_evening` old | `hot_evening` new | `outage_6h_30kwh_busbar` old | new |
|---|---:|---:|---:|---:|
| Peak DT load (kVA) | 226.21 | 226.21 | 231.17 | 231.17 |
| Max hot-spot (°C) | 92.13 | 92.13 | 93.7330 | 93.7332 |
| Loss of life (h) | 8.2657 | 8.2657 | 3.9716 | 3.9730 |
| Curtailed energy (kWh) | 0 | 0 | 0 | 0 |
| Shifted energy (kWh) | 708.53 | 708.53 | 383.92 | 390.97 |
| EV completion (%) | 100 | 100 | 82.5 | 82.5 |
| EV unmet (kWh) | 0 | 0 | 6.31 | 6.31 |
| Essential EENS (kWh) | 0 | 0 | 56.67 | 56.67 |
| ToD energy cost (₹) | 65,833.43 | 65,833.43 | 45,178.63 | 45,178.63 |
| Actions | 3,328 shift | 3,328 shift | 26 charge + 1,934 shift | same |

**Reading.** `hot_evening` has no scarcity (EV completion 100 %, no curtailment, no unmet energy), so
re-pricing unserved energy cannot change the optimum: every printed metric is identical to the last
digit. In `outage_6h_30kwh_busbar` the only movement is in `load_shifted_kwh` (+7.06 kWh, +1.8 %) and a
+0.00013 °C hot-spot / +0.0014 h loss-of-life difference; EENS, EV completion, curtailment, peak and
energy cost are unchanged. The anchored weights change the *price* of a decision, not the dispatch
logic, so a plan moves only where two objectives actually trade against each other — and in these
scenarios the binding constraints (headroom, departure deadlines, curtailment caps) decide it.

**Consequence.** `results-v2` must still be regenerated (the config hash changes), but we do not expect
the headline comparison to move on these scenarios. A scenario where the thermal cap binds and an EV
deadline is at risk is the stress case for the new price; it belongs in the full grid, not in this
one-page check.

## 7. Consequences for the submitted results

- **`results-v2` must be regenerated**: `results-v1` was produced with the old `unmet` and
  `discomfort`. `dt_replacement_cost_inr` did not change, so the ageing term is unchanged.
- The headline story and safety behaviour do not change by construction: no dispatcher logic changed,
  and the thermal envelope, curtailment limits and fallbacks are untouched.
- The control implication is the intended one: unserved energy is now 7× the comfort price (140 vs
  20 ₹/kWh) instead of 4,000× (100,000 vs 25). The optimiser will still trade comfort for a committed
  EV deadline, but an EV deadline no longer justifies any thermal or comfort cost.
  §8 supersedes this for critical-bus energy: the 140 vs 100,000 split is by essential status, not one price.

## 8. Two-tier value of lost load (2026-10-22 team decision)

**Decision.** Lost load is priced in two tiers by essential status. *Essential* is T0 critical-bus demand
that the battery cannot serve in an outage; everything else is *non-essential*. The decision is recorded
as Maadhav's; a team rule also needs Sachin's agreement, which is not yet recorded.

**Ordering.** Essential unserved energy > thermal slack > VoLL-priced non-essential shortfall > comfort.
Slack is priced per kW-step, so per kWh of overload it costs `slack / step_hours`:

| Rank | Term | Leaf | Price | Per kWh | Tier |
|---|---|---|---|---:|---|
| 1 | Essential unserved energy (critical-bus T0) | `dispatch.weights.unmet_essential` | 100,000 INR/kWh | 100,000 | none (design choice) |
| 2 | Thermal slack (kW above headroom) | `dispatch.weights.slack` | 10,000 INR/kW-step | 40,000 | none (design choice) |
| 3 | Non-essential shortfall (EV departure energy, pump run-hours) | `dispatch.weights.unmet` | 140 INR/kWh | 140 | A (MoP RA Guidelines) |
| 4 | Comfort (curtailed kWh) | `dispatch.weights.discomfort` | 20 INR/kWh | 20 | A (UPERC SoP) |

`test_two_tier_value_of_lost_load_orders_the_terms` (`tests/test_config.py`) asserts this ordering on the
config. The behaviour is tested on small MILPs in `tests/dispatch/test_two_tier_voll.py`.

**Why.** At #137 one price (140) covered both tiers. A kWh of thermal slack costs 40,000 INR, so the
optimiser preferred to shed a clinic's kWh rather than run a thermal overload, which inverts the safety
ordering. The MoP figure is an illustrative system-wide VoLL for total unserved energy (§2); it is not a
clinic price, so it cannot be the essential price. The 100,000 is a design choice, not an estimate of
willingness to pay. It has no source, so it stays at tier none; its only job is dominance over slack and
the welfare terms.

**Code mapping (`optimizer.py`, `solve`).**

| Term | Line | Energy | Weight |
|---|---:|---|---|
| `ev_missing`, EV departure deficit | 481 | non-essential | `unmet` |
| `pump_missing`, pump daily run-hours | 506 | non-essential | `unmet` |
| `critical_missing`, T0 critical-bus demand the battery does not serve in an outage | 589 | essential | `unmet_essential` |

The essential term sits inside the `if bess:` block, so it is priced only when a battery is attached.
Without a battery no decision variable reaches an outage, so the omission cannot change a plan.

**Consequences.**
- `results-v2` must be generated with this ordering (the config hash changes). The essential term acts only
  on outage steps, so the effect should be confined to outage scenarios; this is not yet measured, and the
  full grid on Kaggle is the place to measure it.
- Fast tests pass (`make test`, 491 passed, 41 slow deselected). No fast fixture changed. Slow fixtures were
  not run and not re-pinned.
- Changing `unmet_essential` changes only the price of a critical-bus kWh. The `critical_missing` constraint
  and the outage model are unchanged.

## 9. Sources opened 2026-10-22 (and provenance rows)

The rows for these sources are not yet recorded in `docs/PROVENANCE.md`.

| # | Source | URL | Used for | Terms |
|---|---|---|---|---|
| 1 | Ministry of Power, *Guidelines for Resource Adequacy Planning Framework for India*, 28 Jun 2023 | <https://static.pib.gov.in/WriteReadData/specificdocs/documents/2023/jun/doc2023628218801.pdf> | VoLL ₹140/kWh (Annexure D, p.18 of 23) and the "as defined by the distribution licensee" caveat (p.14 of 23) | Government of India document, public |
| 2 | UPERC *(Standards of Performance) Regulations, 2019*, Notification 656, gazette 16 Dec 2019 | <https://cer.iitk.ac.in/cer_docs_uploaded/UP_OTH_REG_GZT-FIN_2019-12-16_Original_3006.pdf> | Supply-shortfall compensation ₹20/kW/hr urban, ₹10 rural (Schedule-III, p.26 of 37); 30 % cap (§8.2) | State regulation, public; scanned, OCR |
| 2b | Same regulation, digital draft (machine-readable cross-check) | <https://www.uperc.org/App_File/Draft_UPERCSoPRegulations-pdf1011201921150PM.pdf> | The same Schedule-III row, text-extractable | UPERC public draft |
| 3 | UPERC *(Consumer Grievance Redressal Forum) Regulations, 2022*, 21 Jul 2022 | <https://www.dvvnl.org/UploadFiles/UPERC%20CGRF%20REGULATIONS%202022%20ENGLISH.pdf> | **Rejected** candidate: ₹50/kW (max ₹500) is a complaint fee (p.26) | State regulation, public; scanned, OCR |
| 4 | UPERC *Cost Data Book*, approved 31 Dec 2025 | <https://www.uperc.org/App_File/CostDataBook-2025-PDF1231202551248PM.pdf> | Transformer rates (Annexure-26, p.61), 25 kVA S/S (Annexure-1, p.20), 11 kV bay (Annexure-30, p.65) | State regulator document, public; scanned, OCR |
| 4b | Same book, UPPCL forwarding copy (cross-check) | <https://uppcl.org/site/writereaddata/siteContent/202601051336566976Cost%20Data%20Book_2026.pdf> | Page-number and value cross-check; issues the book as "Cost Data Book-2026" | UPPCL public copy |
| 5 | UPERC FY2025-26 tariff order, 22 Nov 2025 | see [`research/primary-extracts.md`](research/primary-extracts.md) §3 | The ToD prices that the `energy` weight multiplies (not re-opened here) | Already in the register |
