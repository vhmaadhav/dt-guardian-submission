# DT Guardian — Challenge 03 Solution Brief

**An offline Dynamic Operating Envelope and fair local execution layer for low-income Indian neighbourhoods.**

> **Evidence boundary:** All control, economic, and intermittency numbers below come from **SYNTHETIC** simulations or public-dataset benchmarks (`main @ 0570b99`). Costs are public list/tender references and project assumptions (10-year straight-line life, no discount), not supplier quotations. No pilot site, utility agreement, LOI, or Schneider Electric partnership exists today.

---

## 1. Executive Summary

DT Guardian simulates flexible loads behind one 200 kVA distribution transformer. The ₹40,000 pumps-only option schedules four shared pumps. It has no battery, EV yard or household relays. A separate storage configuration can support a clinic and telecom bus until usable energy runs out.

**New pump comparison.** Across 5,824 synthetic water collections per policy, a daytime timer missed 540, a local tank rule missed 69 and a meter-aware rule missed 68. Forecasting added no further fills. The meter left tanks below opening stock in 61 of 104 cases versus 44 for the local rule. [See the full comparison and limits](p0-service-review.md). The ₹40,000 option below is an earlier priced configuration. Prioritise a read-only test of local sensing before purchasing a gateway.

---

## 2. How It Works (SGAM Data–Energy–Money Architecture)

![DT Guardian SGAM Architecture](submission/assets/sgam-flows.svg)

*Generated deterministically by [`scripts/gen_sgam_diagram.py`](../scripts/gen_sgam_diagram.py). Proposed open interface — no Schneider Electric partnership implied.*

1. **Telemetry.** Simulations use synthetic meter readings. The separate `src/dtg/data_quality.py` checks are available for integration. Real meter access needs utility approval.
2. **Archived optimiser.** The rolling HiGHS MILP (`dt_guardian`) used quantile GBM and 24 h outage foresight. The 1.9 MB `NeighbourhoodForecaster` (14.2 ms on one CPU thread) was independently benchmarked and did not drive these comparisons.
3. **Separate solver-free rule.** `reserve_flex` schedules pumps and EVs while maintaining battery reserve. In the reserve study, `hide_future_outages=True` hid upcoming outages from all policies.
4. **Hard-Locked Safety Boundary:** Software (`check_actions`) forbids targeting `Tier.T0` (clinic 5 kW + telecom 3 kW). In any real deployment, a **physical hardwired relay interlock** outside software control is mandatory. DT Guardian is **not** a certified protection relay.
5. **Audit and export.** The interface package provides components for audit chaining and minimisation. Proposed integrations require separate testing with utility systems.

---

## 3. Verified Evidence Table (Positive & Negative Results)

Every result is reported verbatim with its caveats, including failed hypotheses and tests that can only be run once. Labels such as `R84` are our run numbers.

| Study / Run | Status | Exact Verified Numbers | Caveat / Scope |
|---|---|---|---|
| **`R86` Lucknow Intermittency** (`eval_intermittency.py`, `hide_future_outages=True`) | Positive | Cloud ramp (`2024-05-07`): `reserve_flex` **100 %** PV self-consumption (**825.6 kWh**), **0.00 h** pump shortfall, **7.77 kWh** EENS, **15.24 kWh** loss vs `dt_guardian` 9.19 kWh EENS / 14.26 kWh loss (0.999 pu peak). Monsoon (`2024-06-29`): `reserve_flex` **0.00 kWh** EENS, **0.00 h** pump shortfall, 175.3 kWh under the legacy composite (includes clock-window demand and cannot measure renewable use) vs `dt_guardian` 20.60 kWh EENS. | **SYNTHETIC** loads/outages/derate on real ERA5 Lucknow dates. |
| **`R87` Lean Core Tier Audit** ([`results/lean_core.md`](../results/lean_core.md), sha256 `5dd5b1df92f5`) | Positive (in-home relays dropped) | `Full Core`: **₹744,000** capex, **+₹45,728/yr** net (BE −₹2.34/kWh), ₹25.55/hh/mo. `Lean Core + yard`: **₹420,000** capex, **+₹78,128/yr** net (BE −₹4.00/kWh), ₹16.98/hh/mo—identical peak (`1.091 pu`), flex (`19,550.4 kWh/yr`), ToD (`₹139,536/yr`), loss (`₹2,780/yr`), hot-spot (`3.82 °C`) with **₹0** in-home relays. `Lean Core, pumps only`: **₹40,000** capex, **₹26,188/yr**, **₹6.93/hh/mo** funder cost, **−₹7,263/yr** net (BE **₹2.15/kWh**). | **SYNTHETIC** 1-day `hot_evening` stress annualisation (`488e805`); not yearly field estimates. |
| **Reserve audit** ([results](../results/reserve/summary.md)) | Mixed | Over three simulated days with 18 outage hours, critical energy shortfall fell from 121.1 to 56.7 kWh versus no control (53.2%). All arms had the same 30 kWh battery. The archived rolling optimiser had 24 h of outage foresight. Reactive peak shaving left 86.47 kWh unserved. Simple maximum recharge and the archived optimiser each left 56.67 kWh unserved. Maximum recharge tied the optimiser in 40/40 archived draws without advance notice. | All three reserve rules matched the battery-only shortfall bound in 36/36 interrupted worlds. This bound ignores network constraints. |
| **Second-Life BESS Sensitivity** ([`results/secondlife.md`](../results/secondlife.md)) | Nuance | 30 kWh, 10 yr (`1.294 cycles/day`): New LFP **₹580,375** capex (1 repl., PV ₹876,465, LCOS **₹10.88/kWh**) vs Second-life **₹677,303** capex (2 repl., PV ₹1,401,450, LCOS **₹17.02/kWh**). Break-even all-in price: **≤ 0.542×** new DC block central (low `0.776×`, high `0.293×`; sourced central ratio `0.65×`). | **SYNTHETIC** sensitivity; Tier-C fade/repurposing assumptions, no supplier quotes. |
| **`R84` Mathura Sealed Test** ([`up-forecaster.md`](benchmarks/up-forecaster.md), `ebc6fcc`) | Mixed (match TimesFM, trail Chronos-2) | 1,804 forecasts (456 d), trained Bareilly-only: ours **18.21 %** (**1.9 MB**, **14.2 ms** 1-thread, cov80 74.4 %) vs Google TimesFM 2.5 **18.29 %** (`−0.08 [−0.29, +0.11]`, **as accurate**), Amazon Chronos-2 **17.86 %** (`+0.34 [+0.21, +0.48]`, **Chronos-2 more accurate**; 478 MB, 671 ms → ours 47× faster, 250× smaller), simple rules 18.73–26.94 % (**more accurate**). | Real UP smart meters (opened once). No speed claim against TimesFM 2.5 (4-thread batch). |
| **`R85` Slovenia Sealed Test** ([`up-forecaster.md`](benchmarks/up-forecaster.md), `ebc6fcc`) | **FAILED & SPENT** | **NaN on all 12 stations** (cov80 25.7 %). Root cause: `trend_1`/`trend_3` divided by zero-crossing signed daily mean on solar-exporting feeders. Finite rivals: Chronos-2 17.78 %, TimesFM 2.5 19.88 %, simple rules 24.01–28.34 %. | Real Zenodo 20927130 (opened once). No claim on Slovenia; fix `537e3e8` needs new data. |
| **`R80` DTM Thermal Holdout** ([`dtm-thermal.md`](benchmarks/dtm-thermal.md), `47dfcc2`) | **A/B Pass, C Fail** | 184 forecasts (54 d): **0.91 °C MAE** (RMSE 1.30 °C, bias +0.12 °C) vs load-removed 0.97 °C, boosted trees 1.29 °C, regression 1.47 °C, yesterday 1.49 °C, start held 5.46 °C. **Rule C failed:** fitted `tau` = **29 min** (outside 90–300 min). | One lightly loaded unit (17–99 kVA vs 461 kVA fit), measured inputs, **WTI = 0** (hot spot untested). |
| **`R77` ETT Thermal Check** ([`ett-thermal.md`](benchmarks/ett-thermal.md), `e1e46ab`) | **FAILED** | Top-oil structure **not supported**; Rule 1 failed on all 4 files (ETTh1 free-run 7.77 vs 6.44 °C). | No ambient sensor, no nameplate, no hot-spot sensor; CC BY-ND 4.0 summary only. |
| **`R83` Claim D — GEFCom2014** ([`real-claims.md`](benchmarks/real-claims.md), `c5bde5b`) | **PASSED** | Test rounds 7–15 pinball: **7.389** (cov80 81.5 %) vs `seasonal_naive_official` 14.695 (9/9 rounds) and `vanilla_mlr_scenarios` 7.461 (5/9 rounds, 1.0 % margin). All-12 default 7.995 (4th/9 post-hoc). | Anonymous US utility hourly load (unverified licence); not a transformer. |
| **`R81` Claim E — DTM Load** ([`real-claims.md`](benchmarks/real-claims.md), `c5bde5b`) | **E1 FAILED**, E2 Pass | 47 test days: ours **7.24 kVA MAE** vs same-time yesterday **5.22 kVA** (`+2.02 [+1.08, +2.93]`). E2 passed: 80 % band held **74.2 %**. | One transformer, no weather forecast. Superseded by `R84` `NeighbourhoodForecaster` design. |
| **`R82` Claim F — Offline Edge** ([`real-claims.md`](benchmarks/real-claims.md), `c5bde5b`) | **PASSED** (laptop) | No network (`lo` only), 0.25 CPU / 1 GB RAM: **96 decisions**, slowest **1.299 s** (median 1.019 s), peak **171.5 MB**, essential unserved **7.751418 kWh** identical online and offline. | Quarter of a **laptop** core, **not** a named SBC; **SYNTHETIC** loads. |

---

## 4. Affordability, Ownership & O&M Summary

- **Affordability & Ownership ([`docs/ownership-and-fairness.md`](ownership-and-fairness.md)):** The non-EV default `Lean Core, pumps only` serves **315 connected households** (shops excluded) at **₹40,000** capex and **₹6.93/hh/month** *funder cost* (design target: **no separate resident bill**). Local SHG operator O&M is **₹1,750/DT/month** across every tier. Load priority (`T0` clinic/telecom never shed, `T1` livelihood emergency only, `T2` opt-in comfort—zero relays in Lean Core, `T3` community pumps with rolling 7-day fairness rotation) applies to **loads, never people**. Cooperative credits or EaaS models for optional `Gate 2` BESS remain **PROPOSED**—no tariff settlement rule is approved.
- **Operator & Resident UX ([`docs/ux-wireframes.html`](ux-wireframes.html)):** Local-first wireframes covering the SHG operator status console, Stop-the-Line control, consent register, and resident plain-language notification states (no app required for residents).
- **Security & Governance ([`docs/security-and-governance.md`](security-and-governance.md)):** Compact STRIDE threat model, hardware hard-interlock boundary for `T0`, DCAM telemetry gate, SHA-256 `AuditChain`, DPDP PII allowlist minimizer, and `EVENT_FRAME_TAXONOMY`. Aligned to IEC 62443-4-1 SDL, IEC 62351, and India DPDP Act principles—**not certified**.

---

## 5. Limits and Unopened Tests

- **Unopened tests:** `up_outage_test.py` and `up_replay_test.py` on Mathura remain **sealed and unopened**. No outage-prediction or closed-loop Mathura replay claim may be made until they are run once under frozen rules.
- **Physics & Hardware Gaps:** No 3-phase unbalanced OpenDSS power-flow check yet; no ARM single-board computer benchmark yet (`Claim F` ran on a laptop core); no measured winding hot-spot (`WTI = 0` on DTM).
- **Data Assumptions:** Every Lean Core tier assumes an existing RDSS DT meter is readable under a Gate 0 DISCOM data-sharing agreement; no DT meter/CT is priced into `₹40,000`.
- **Slovenia Fix:** The post-`R85` zero-mean fix (`537e3e8`) has not been evaluated on a fresh sealed solar-exporting dataset.

---

## 6. Design Questions

1. **"If Chronos-2 was 0.34 pp more accurate on Mathura, why use your 1.9 MB model?"**
   On Mathura (`R84`), Chronos-2 scored 17.86 % vs our 18.21 %, so we openly credit Chronos-2 with higher accuracy. Our model fits in **1.9 MB** and runs in **14.2 ms** on a single CPU thread (250× smaller and 47× faster than Chronos-2's 478 MB / 671 ms), runs completely offline with zero GPU, and matched Google TimesFM 2.5 (18.29 %). For a ₹40,000 neighbourhood edge box, 0.34 pp is a deliberate, measured edge trade-off.
2. **"Why did Slovenia fail with NaN, and how do we know it won't happen in India?"**
   `R85` caught a real bug: `trend_1`/`trend_3` divided by the signed daily mean power, which crosses zero on net solar-exporting European feeders. We logged the failure as spent (no re-scoring claim), patched the root cause in `537e3e8`, and added a `ZERO_CROSSING_MEAN` warning check to the DCAM quality gate (`src/dtg/data_quality.py`). Any future sealed claim needs a new dataset.
3. **"Does your optimiser actually beat simple reserve logic?"**
   Over three simulated days with 18 outage hours, critical energy shortfall fell from 121.1 to 56.7 kWh versus no control (53.2%). All arms had the same 30 kWh battery. The archived rolling optimiser had 24 h of outage foresight. Reactive peak shaving left 86.47 kWh unserved. Simple maximum recharge and the archived optimiser each left 56.67 kWh unserved. Maximum recharge tied the optimiser in 40/40 archived draws without advance notice. On the cloudy day the solver-free rule reduced critical shortfall versus the optimiser but increased modelled losses from 14.26 to 15.24 kWh. Pump run time cannot establish water availability at collection.
4. **"Why remove all 54 in-home relays from your flagship tier?"**
   Because our own `R87` audit proved they contributed **zero** additional peak reduction, flexibility, ToD savings, or hot-spot cooling in `hot_evening`, while adding **₹324,000** in capex and installation friction inside residents' homes. Controlling shared `T3` community pumps (and optional yards) captures the benefit without touching household wiring.
5. **"Is second-life EV battery storage cheaper for the critical bus?"**
   Not at our sourced central inputs (`0.65×` acquisition ratio plus `₹3,454/kWh` repurposing): second-life costs **₹677,303** capex (LCOS **₹17.02/kWh**, 2 replacements in 10 yr) versus **₹580,375** (LCOS **₹10.88/kWh**, 1 replacement) for new LFP. We recommend adopting second-life **only** when a supplier quote's all-in price is **≤ 0.542×** of a new DC block.
