# Ownership, Operations & Fairness Model (Challenge 03)

Status: **PROPOSED** — this document defines a proposed service, ownership, and fair-access model for
low-income urban/peri-urban neighbourhoods served by a distribution transformer (DT). **No pilot site,
utility agreement, partner, or Letter of Intent (LOI) exists today.** Nothing here implies a
Schneider Electric endorsement or partnership.

Source material
- [`results/lean_core.md`](../results/lean_core.md) — 3-tier Core cost and household affordability
- [`results/secondlife.md`](../results/secondlife.md) — 30 kWh critical-bus BESS new vs second-life sensitivity
- [`docs/pilot.md`](pilot.md) — Gate 0 / Gate 1 / Gate 2 progression and operating rules
- [`docs/economics.md`](economics.md) — role boundaries and asset ownership principles
- [`docs/technical-contract.md`](technical-contract.md) — T0–T3 priority ladder and curtailment caps

> **Evidence boundary:** Benefit columns in `results/lean_core.md` are **SYNTHETIC paired 1-day
> hottest-day stress-case annualisations** (Kaggle `sachin0496/dtg-custom-s0of2` v2, clean `488e805`,
> `exit_code=0`) — **not** yearly field estimates. Costs are public list/tender references and project
> assumptions (10-year straight-line life, no discount), not supplier quotations. No payback,
> bankability, or tariff-settlement claim is made.

---

## Who would pay for additional service?

**No purchase is justified from the present cost evidence.** No budget line, spending ceiling,
sharing agreement, equipment quotation or subsidy has been confirmed. Seek read-only evaluation
only. The tables in sections 1 and 2 preserve earlier, separate comparisons.

| Service | Proposed owner and payer | Benefit recipient | Unfunded requirement |
|---|---|---|---|
| Four shared pumps | Water operator retains pump ownership and veto. A DISCOM would fund controls and maintenance. | Residents use the water. The pump account keeps any bill reduction unless it agrees to share. | Annual incremental cost less the loss credit and any agreed transfer. Missing integration and staffing costs keep the full gap unknown. |
| Transformer monitoring | DISCOM would own the meter and gateway. | DISCOM receives the modelled loss credit once. | Confirm meter access or price a retrofit. No cash credit for lower peak, modelled ageing or flexibility. |
| Clinic and telecom backup | Separate DISCOM or ESCO asset owner would fund the battery, inverter, protection and servicing. | Clinic and telecom users receive critical energy. | No contracted payment. The prospective owner must fund the installed cost, replacements, operation, recharge and site work. |

### Evaluation decision

[The 91-day comparison](p0-service-review.md) found one additional collection across eight site alternatives for the metered controller versus the local tank rule. With no transfer and zero off-season extrapolation, the prospective DISCOM would need ₹2,781.55 per year plus unpriced items. The pump account retains a modelled ₹374.39. The metered controller also left tanks depleted more often. Test local sensing in read-only mode first. [Payer ledger](../results/service_v1/payer/service.csv)

### Pump cost comparison

[Equipment and labour by arm](../config/payer.yaml) draw on the [existing cost register](../config/assumptions.yaml).
A common installed programmable starter per pump implements local timing. All arms carry the same
staffing and maintenance allowance. Installed equipment uses ten-year straight-line annualisation.
The estimates below cover priced items only. The apparent ties between B and C and between D and E
reflect missing prices.

| Arm | Central priced capex | Annual priced subtotal in INR, low / central / high |
|---|---:|---:|
| B, timer with level stop | 24,000 | 8,934 / 23,400 / 60,360 |
| C, local tank rule | 24,000 | 8,934 / 23,400 / 60,360 |
| D, meter-aware | 40,000 | 10,082 / 26,188 / 65,748 |
| E, forecast-aware | 40,000 | 10,082 / 26,188 / 65,748 |

The priced increment for D or E is ₹2,788 per year centrally. This comprises ₹1,600 for the
gateway with modem and ₹1,188 for a SIM. Obtain two itemised estimates before purchasing.
Confirm level stops, stock sensors, meter access, utility integration, travel, training,
substitutes, support and forecast maintenance. Unpriced items shared by two arms cancel only if
their costs are equal. Hardware and support for the common plant protections also need verification.

Use the development-frozen cheap rival for the primary comparison. Keep both B and C visible.
If a cheaper configuration meets the service requirement, retain it unless an incremental benefit
has a willing payer. Adequacy requires the separate service scorecard. The present estimates cannot
establish which adequate configuration has the lowest complete price.

Use the frozen arm identifiers from the study in place of C and E in this example.

```bash
.venv/bin/python scripts/payer_report.py --pairs results/service_v1/pairs.csv \
  --rival C --candidate E --storage --out outputs/payer_v1
```

The [report generator](../scripts/payer_report.py) checks matching weeks, profiles, allowances,
input hashes and requested windows on actual PV. Each week averages the alternative synthetic sites
before summing over time. The study owns the full case list. A partial development bundle represents
only the weeks supplied. In `service.csv`, 0%, 50% and 100% off-season persistence multiply observed
differences by `1 + persistence × (365 − replay days) / replay days`. Costs cover a full year.
The base case uses zero persistence. Cross those cases with three price cases and three shares
of the signed bill change transferred to the funder. An increased bill reverses the transfer
under this illustrative symmetric sharing rule. No settlement agreement exists.

Use realised pump energy at the tariff proxy for the pump account. Aggregate grid imports are
excluded from its bill. Energy use may change because the amount of water delivered changed.
The DISCOM gets the loss difference at the grid base price as a sensitivity. A positive funder
gap is an unfunded requirement. Divide it by 315 households and twelve months for scale only.
The gap per extra fulfilled collection remains blank when service ties or deteriorates.
Missing incremental prices leave the complete gap blank even if the subtotal suggests savings.

### Storage procurement and control

The optional `--storage` run uses synthetic mixed loads with the LV-busbar battery serving only
critical demand during interruptions. Three daily midnight-to-06:00 outages leave time for recharge.
The battery starts at 95% charge. `storage_replay.csv` withholds paired gains for arms ending
below their starting charge and shows grid energy needed to make up the difference. Compare
no storage with maximum recharge for procurement, then compare identical batteries against that
recharge policy for incremental software value. No clinical outcome or annual outage rate is inferred.

The 30 kWh new pack is rated on a DC nameplate basis. Its 10–95% charge window and 95% discharge
efficiency allow at most 24.225 kWh AC from full operating charge. The central cost combines ₹390,000
for the block, ₹117,000 for the 15 kW inverter, ₹10,000 isolation and ₹63,375 installation.
`storage_costs.csv` checks the two cost models against this basis. Its ten-year sensitivity assumes
1.5 cycles/day from the register, independent of replay throughput. Wiring, insurance, inspection,
approved site design and software pricing remain open. No outage value or purchase threshold is assigned.

---

## 1. Historical equipment sensitivities (`results/lean_core.md`)

DT Guardian separates **Core** (transformer protection + flexible load coordination) from optional
**Resilience** (critical-bus battery storage). The default low-income neighbourhood framing centres
households, small shops, **4 community water pumps**, a **clinic + telecom T0 critical bus**, and
shared rooftop solar — **not** EV charging yards.

All household figures below divide annual Core cost across **315 connected households** (195
low-income, 90 middle-income, 30 higher-use; shops excluded).

| Tier | In-home relays | Pump starters | EVSE controllers | Capex INR (low / point / high) | Annual INR (low / point / high) | Funder cost INR/hh/mo (low / point / high) | Core net INR/yr (low / point / high) |
|---|---:|---:|---:|---:|---:|---:|---|
| `Full Core (DT-REF)` | 54 (₹324,000) | 4 | 20 | 512,700 / **744,000** / 1,028,480 | 59,292 / **96,588** / 162,572 | 15.69 / **25.55** / 43.01 | −20,256 / **+45,728** / +83,024 (BE −₹2.34/kWh) |
| `Lean Core + yard` (optional) | 0 | 4 | 20 | 342,600 / **420,000** / 620,240 | 42,282 / **64,188** / 121,748 | 11.19 / **16.98** / 32.21 | +20,568 / **+78,128** / +100,034 (BE −₹4.00/kWh) |
| **`Lean Core, pumps only`** | **0** | **4** | **0** | 20,600 / **40,000** / 60,240 | 10,082 / **26,188** / 65,748 | 2.67 / **6.93** / 17.39 | −46,823 / **−7,263** / +8,843 (BE ₹2.15/kWh) |

- **Empirical finding (`results/lean_core.md`, 1-day `hot_evening` stress run):** Removing all 54
  in-home AC relays (**₹324,000 capex**) changed peak (`1.091 pu`), verified flex (`19,550.4 kWh/yr`),
  ToD saving (`₹139,536/yr`), loss saving (`₹2,780/yr`), and hot-spot reduction (`3.82 °C`) by
  **exactly zero** — raising annual net from `+₹45,728` to **`+₹78,128/yr`**.

- **Default affordability anchor:** `Lean Core, pumps only` has **₹40,000** capex, **₹26,188/yr**
  annualised cost, and **₹6.93/hh/month** funder cost (with **₹0** in-home hardware capex).
- **Not a resident bill:** Per `docs/economics.md` and `results/lean_core.md`, the design target is
  **no separate charge to residents**. The `₹6.93/hh/month` figure is the cost the funder carries,
  **not a resident bill**.
- **SHG operator share:** **₹1,750/DT/month** (point, identical across every tier), covering the
  local operator wage share (`economics.opex.operator_inr_month` × `operator_fte_per_dt`) plus the
  per-DT maintenance allowance (`economics.opex.maintenance_inr_month_per_dt`).
- **RDSS meter assumption:** No tier includes a DT meter or CT; all tiers assume existing DT meter
  data (e.g., an RDSS DT meter) is readable under a DISCOM data-sharing agreement (Gate 0). That is
  an assumption, not a verified fact about any utility.
- **What Lean Core gives up:** Without in-home relays, there is no household AC/cooler T2 relief;
  flexibility relies on T3 loads only (the 4 community pumps, plus the optional yard if present).

---

## 2. Historical critical-bus storage sensitivity (`results/secondlife.md`)

Where a site also adds the **30 kWh critical-bus BESS** (protecting clinic + telecom T0 loads over a
10-year horizon at the measured central outage-day throughput of `1.294 cycles/day`):

| Arm | Capex INR | Replacements (10 yr) | PV cost INR | LCOS INR/kWh delivered |
|---|---:|---:|---:|---:|
| **New LFP** | **580,375** | 1 | 876,465 | **10.88** |
| **Second-life** | **677,303** | 2 | 1,401,450 | **17.02** |

- **Central difference (second-life minus new):** PV cost **+₹524,984**; LCOS **+₹6.14/kWh**.
  Second-life is **dearer** at the sourced central inputs (acquisition ratio `0.65×`).
- **Historical cost parity under the assumptions in that study**
  - **Central (point values):** all-in price must be **≤ 0.542×** of new DC-block price per nameplate
    kWh (acquisition ratio `0.276`, repurposing `₹3,454/kWh`).
  - **Low (cost-favourable bounds):** ≤ `0.776×` (repurposing ₹0/kWh).
  - **High (cost-unfavourable bounds):** ≤ `0.293×` (acquisition ratio `0.052`, repurposing `₹4,574/kWh`).
- **Caveat on outage value:** The `outage_6h_30kwh_busbar` comparison in `results/secondlife.md`
  values dispatch management with vs without the *same* battery — it is **not** the value of buying
  the battery and is **not** a payback claim.

---

## 3. Who Owns, Operates, Repairs, and Stops It (Gate-Mapped)

Per [`docs/pilot.md`](pilot.md), deployment is staged sequentially. **No gate has been entered; no
site, partner, or LOI exists today.**

| Role | Owns (proposed) | Operates | Repairs / First-Line | Stop-the-Line Authority |
|---|---|---|---|---|
| **DISCOM** | DT, LV network, protection, metering, meter data | Network switching, protection, supply restoration | Upstream feeder, DT, protection & meter faults | **Yes** — immediate pause/restore |
| **SHG / Cooperative** | Local tools, spares, community logbook (not electrical assets) | Local monitoring, consent register, resident liaison | First-line checks, visual inspection, documentation | **Yes** — immediate local pause |
| **Field Lineman** | Utility/contractor PPE & tools | Physical isolator checks, approved electrical work | Pump starter wiring, terminal tightening, safe reset | **Yes** — immediate electrical restore |
| **Software / Integrator** | Controller software, firmware, configuration | Forecast, thermal twin, dispatch logs, security updates | Software bugs, edge config & offline sync recovery | **Yes** — remote/local pause |
| **Critical-Bus Anchor** (clinic / telecom / water) | Premises wiring & T0 loads (not the BESS) | Runs essential service; joins monthly island test | Own internal premises loads & transfer switch | Coordinates T0 protection |

### Mapping to Pilot Gates (`docs/pilot.md`)

| Gate | Name | Scope | Key Ownership Requirement |
|---|---|---|---|
| **Gate 0** | **Shadow mode** | Read-only data, no control; forecast & thermal-twin validation | DISCOM data-sharing agreement; zero relay actuation |
| **Gate 1** | **Managed loads** | Control **only opted-in circuits** (or approved pump starters) with caps and human in the loop | Signed consent register, offline-first edge box, SHG/lineman Stop-the-Line verified |
| **Gate 2** | **Resilience** | 30 kWh BESS islanding on the critical bus | Separate approved electrical/fire-safety design and named Resilience asset owner (DISCOM or ESCO) |

---

## 4. Fair-Access & Community Sharing Rules

All load control operates under strict priority and consent rules from
[`docs/technical-contract.md`](technical-contract.md). Tiers apply to **loads, never people**.

### T0–T3 Priority Ladder

| Priority | Load Examples | Control Rule |
|---|---|---|
| **T0 — Critical Service** | Clinic (5 kW), Telecom (3 kW) | **Never curtailed** by DT Guardian. |
| **T1 — Livelihood** | Small shops / essential work loads | Not curtailed in normal mode; emergency only, ≤ 15 min continuous. |
| **T2 — Comfort (opt-in only)** | Household cooling / optional relays (`Full Core` only) | ≤ 30 min continuous and ≤ 90 min/day each. **Zero household relays in Lean Core.** |
| **T3 — Time-Flexible** | 4 community water pumps (3.7 kW each), optional EV yard | Shifted freely into solar/off-peak windows while meeting daily run-hours / departure energy when feasible. |

### Consent, Protection & Fairness Principles

1. **Strict opt-in consent:** No circuit is controlled unless listed on the signed opt-in register
   (or approved utility/community pump endpoint). Behavioural SMS requests are not counted as control.
2. **Non-consenting protection:** Households that do not opt in experience zero automated
   curtailment and remain on standard supply.
3. **Rolling 7-day fairness rule (`PROPOSED`):** Where multiple T2/T3 endpoints are available,
   rotation tracks cumulative burden over a rolling 7-day window so the same household or pump
   group does not absorb repeated curtailments disproportionately.
4. **Cooperative / bill-credit principles (`PROPOSED — no tariff settlement rule verified`):**
   - Any community benefit, water-pump solar-window savings, or future flexibility/availability
     credit flowing to an SHG, cooperative, or participating household is **PROPOSED** for discussion
     with the DISCOM and state regulator.
   - No tariff settlement, net-billing, or bill-credit rule has been verified or approved.
   - Residents face **no separate participation fee** under the proposed Core design target.
