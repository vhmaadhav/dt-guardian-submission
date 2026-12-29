# Economics cost inputs (₹) — issue #67

Status: input to #68 (benefit/cost model), not a business case. Every number below is a **public
tender, list or marketplace price opened on 2026-10-21**, or a clearly labelled project assumption.
None of them is a quotation for this project.

The register entries live in [`config/assumptions.yaml`](../config/assumptions.yaml) under `economics:`
and appear in the generated table in [`docs/assumptions.md`](assumptions.md). This page is the evidence
behind them: why each line is in the bill of materials, the arithmetic for every derived value, the
source URL and access date, and what each line does **not** include.

## What this page is not

- **Not a benefit model.** No tariff arbitrage, avoided-failure, loss-reduction or payback number is
  computed here. That is #68.
- **Not a quote.** List prices and tender awards are references, not offers. A real quotation for a
  200 kVA DT in one village will differ by site, quantity, payment terms and GST treatment.
- **Not a change to the DT cost.** `dispatch.ageing.dt_replacement_cost_inr` (₹6,00,000, tier `none`)
  is untouched and outside this issue. We did not find a credible public 200 kVA installed cost
  (see [What we did not find](#what-we-did-not-find)).

## Currency, date and tax basis

| Item | Treatment |
|---|---|
| Currency | Indian rupees, nominal 2026 INR. No escalation is applied: the submission is in Dec 2026, two months after the access date. |
| Access date | 2026-10-21 for **every** URL in this page and in the `source` field of every `economics.*` leaf. |
| GST | Pre-GST unless the source says otherwise. NTPC's award is explicitly "excluding taxes" (ex-GST); the CTUIL benchmark is a regulation benchmark (ex-GST). IndiaMART, Zebotic and Indeed listings do not state GST, so they are treated as pre-GST and the 18 % uncertainty sits inside the range. CLN Energy's planning bands do not state GST; they are treated as pre-GST and the range absorbs it. |
| USD sources | Only one (LBNL/Prayas, $70/kW for the inverter, 2018 real dollars). It is used as a cross-check, not as the point value, and is labelled as such. |
| Taxes and duties beyond GST | Basic customs duty and BCD on imported cells/PCS are **not** modelled; Indian-assembled prices already embed them. |

## Evidence tiers used for cost rows

The register's tiers are reused unchanged: `A` primary (government advisory, regulator, utility
specification), `A-derived`, `B` credible report or manufacturer engineering publication/list price,
`C` press or marketplace listing, `none` no validated source.

For cost rows specifically:

- **A** — a government benchmark or an official per-unit allowance (CTUIL, Rajya Sabha answer).
- **B** — a manufacturer's own engineering publication or published OEM price; or a credible
  study (LBNL/Prayas). Read "B" as *published, but commercial or modelled*.
- **C** — trade press reporting an award, and Indian marketplace listings (IndiaMART, Amazon,
  Zebotic). These are the least stable and the most likely to move before Dec 2026.
- **none** — a project assumption with a broad bracket, named as an assumption in the source field.

## Why each line is in the bill of materials

DT Guardian Core needs, per transformer: a local controller that keeps running when the uplink is
down, and a way to actually switch an **opt-in** circuit (never a load we cannot physically control).
EV and pump demand needs an interface the operator already has or can retrofit. Resilience needs
storage on the critical bus, which needs power conversion and an isolation/transfer arrangement.
All of it needs a data path and someone local to maintain it.

| BOM line | Why it exists |
|---|---|
| `economics.capex.edge_gateway_inr` | The offline-first controller: forecast, thermal twin and optimiser run at the DT, so a cloud outage cannot remove the control decision. Includes enclosure and commissioning. |
| `economics.capex.smart_relay_inr` | Per controllable opt-in circuit (AC, cooler, pump starter). Pumps get a starter retrofit; household circuits get a relay, or use the load-limit relay of an RDSS smart meter. |
| `economics.capex.evse_controller_inr` | Per charger: an OCPP controller board retrofitted into an existing e-rickshaw charger so its current can be scheduled instead of cut. |
| `economics.capex.comms_modem_inr` | A cellular modem/router for the sites where the controller has no integrated modem. Conditional: not additive with the gateway. |
| `economics.opex.sim_inr_month` | The data SIM contract, per node. |
| `economics.opex.operator_inr_month` | The local field operator (part-time FTE), paid at least the statutory skilled wage. |
| `economics.opex.operator_fte_per_dt` | How much of that operator one DT consumes; needed to get from a wage to ₹ per DT per month. |
| `economics.opex.maintenance_inr_month_per_dt` | Periodic inspection, cleaning, thermography share, consumables and replacements on top of the operator's time. |
| `economics.capex.bess_isolation_inr` | Isolation / transfer switch and protection that let the critical bus island on the battery (Resilience only). |
| `economics.bess.energy_inr_kwh` | LFP energy block (battery, BMS, thermal management, fire suppression) per kWh. |
| `economics.bess.pcs_inr_kw` | Bidirectional power conversion per kW of discharge rating. |
| `economics.bess.installation_frac` | Civil foundations, interconnection and commissioning, as a fraction of the hardware. |

## The cost inputs

Point values are the register's `value`; brackets are its `range`. Both are in the generated table in
[`docs/assumptions.md`](assumptions.md).

| Leaf | Point | Range | Unit | Tier |
|---|---|---|---|---|
| `economics.capex.edge_gateway_inr` | 16,000 | [8,000, 30,000] | INR per DT, installed | C |
| `economics.capex.smart_relay_inr` | 6,000 | [3,150, 7,560] | INR per circuit, installed | C |
| `economics.capex.evse_controller_inr` | 19,000 | [16,100, 28,000] | INR per charger, installed | B |
| `economics.capex.comms_modem_inr` | 10,000 | [7,850, 21,000] | INR per DT, installed | C |
| `economics.capex.bess_isolation_inr` | 10,000 | [4,180, 15,500] | INR per BESS, installed | C |
| `economics.opex.sim_inr_month` | 99 | [29, 199] | INR per month per SIM | C |
| `economics.opex.operator_inr_month` | 15,000 | [13,580, 17,780] | INR per month per operator FTE | B |
| `economics.opex.operator_fte_per_dt` | 0.05 | [0.025, 0.1] | operator FTE per DT | none |
| `economics.opex.maintenance_inr_month_per_dt` | 1,000 | [300, 3,000] | INR per month per DT | none |
| `economics.bess.energy_inr_kwh` | 13,000 | [6,200, 19,000] | INR per kWh, DC block installed | B |
| `economics.bess.pcs_inr_kw` | 7,800 | [3,600, 11,440] | INR per kW of PCS | B |
| `economics.bess.installation_frac` | 0.125 | [0.10, 0.15] | fraction of (energy + PCS) hardware | B |

### Edge gateway / RTU

**Point ₹16,000, range [₹8,000, ₹30,000], tier C.** A headless industrial LTE gateway with Modbus
RTU/MQTT/REST is listed at **₹7,850/piece** (Technode, IndiaMART, accessed 2026-10-21 —
<https://www.indiamart.com/proddetail/iot-data-logger-2853160837112.html>). We add a DIN enclosure,
power supply, surge protection, antenna and commissioning to reach the point; the upper end of the
range is an industrial dual-SIM cellular router at **₹21,000/piece** (Smanex SR402, IndiaMART,
accessed 2026-10-21 — <https://www.indiamart.com/proddetail/smanex-sr402-industrial-4g-lte-router-2858972783788.html>)
plus enclosure and installation. The point is interpolation, not a quoted installed price.

*What it does not include:* the DT meter itself, current/voltage instrument transformers, and the
DISCOM-side integration. The RDSS grant cap for a **DT meter** is **₹3,450** (Ministry of Power,
Rajya Sabha USQ 1586, answered 09.12.2024 —
<https://www.sansad.in/getFile/annex/266/AU1586_SkpYJr.pdf?source=pqars>), so a ₹16,000 controller is
about 4.6× the metering envelope. That gap must be justified by the local compute, not waved away.

### Smart relay / opt-in endpoint

**Point ₹6,000, range [₹3,150, ₹7,560], tier C.** The floor is the parts: a Schneider Zelio SR3
programmable relay at **₹2,550** (<https://www.indiamart.com/proddetail/schneider-zelio-logic-sr3-compact-smart-relay-programmable-controller-2856513802962.html>)
plus a 63 A three-pole contactor at **₹600**
(<https://www.indiamart.com/proddetail/schneider-triple-pole-contactor-23910899291.html>), both opened
2026-10-21; a second 63 A contactor listing is ₹2,000. The point adds enclosure, MCB, wiring and
installation. The high end is a complete **5–7.5 HP GSM DOL pump starter panel at ₹7,560**
(<https://www.indiamart.com/proddetail/dol-starter-control-panel-5hp-7-5hp-20666371755.html>).

*What it does not include:* the load itself, and the smart-meter route. Where an RDSS/IS 16444 smart
meter is already installed, its load-limit relay can be driven through the HES instead of fitting a
relay; that path costs integration, not hardware, and is not priced here.

### EVSE controller retrofit

**Point ₹19,000, range [₹16,100, ₹28,000], tier B.** Tech OVN (Indian OEM) publishes its OCPP
1.6J/2.0.1 AC charge controller board at **₹16,100 single-phase** and **₹23,000 three-phase**, plus
GST, minimum order 50 (accessed 2026-10-21 —
<https://www.techovn.com/ev-charger-manufacturer-india/ev-charger-controller-oem>). The point is the
single-phase board plus about ₹3,000 of retrofit labour; the high end is the three-phase board plus
labour.

*What it does not include:* the charger itself, the cable/connector, a new meter, or the network
subscription. This is the OEM board price at MOQ 50 — a single-unit purchase will cost more.

### Comms modem

**Point ₹10,000, range [₹7,850, ₹21,000], tier C.** Same two listings as the gateway (Technode
₹7,850, Smanex ₹21,000), read as a standalone router. **Conditional line:** add it **or** the cellular
part of the gateway, never both. Most deployments should treat the gateway as the comms device.

*What it does not include:* antenna mast, lightning protection, or a VPN concentrator.

### Data SIM

**Point ₹99/month, range [₹29, ₹199]/month, tier C.** A reseller round-up of Indian M2M/IoT plans
reports Airtel M2M from **₹29/month** (1 MB) and plan bands of ₹15–199/month across Airtel, Jio, Vi
and BSNL (accessed 2026-10-21 —
<https://zbotic.in/gsm-sim-card-for-iot-projects-best-operators-plans-india-2025/>). The point assumes
a 1–2 GB telemetry bundle (15-minute payloads plus status and OTA). Operator M2M tariffs are quoted
per enterprise; no operator price list was opened.

*What it does not include:* static IP, private APN, or VPN fees.

### Local operator

**Point ₹15,000/month per operator FTE, range [₹13,580, ₹17,780], tier B.** The statutory floor is the
Uttar Pradesh **skilled** minimum wage: basic ₹7,085 + VDA ₹6,495 = **₹13,580/month**, notification
dated 26.09.2025 with effect from 01.10.2025 (compliance summary accessed 2026-10-21 —
<https://www.sgcms.com/regulatory-updates/minimum-rate-of-wages-uttar-pradesh-october-2025/>; the
semi-skilled rate is ₹12,123 and unskilled ₹11,021). The market check is Indeed India's electrician
average of **₹17,780/month** (606 salaries, updated 27.08.2026, accessed 2026-10-21 —
<https://in.indeed.com/career/electrician/salaries>).

**`operator_fte_per_dt` = 0.05, range [0.025, 0.1], tier none.** One field operator for about 20 DTs
(bracket: 40 to 10 DTs per operator). This ratio is a staffing decision, not a sourced number. At the
point values it gives **₹750 per DT per month**.

*What it does not include:* EPF/ESI, travel, tools, supervision, or the community liaison time that a
real pilot will need.

### Maintenance per DT

**Point ₹1,000/month per DT, range [₹300, ₹3,000], tier none.** No public AMC rate for DT-level
controllers was found. The bracket is anchored at the bottom by labour time (0.5 skilled person-days
per DT per month at ₹522.30/day ≈ ₹260/month, plus consumables ≈ ₹300) and at the top by a small
annual AMC (₹36,000/DT/year ≈ ₹3,000/month). The point is a planning assumption.

*What it does not include:* transformer oil testing, major repairs, or DT replacement.

### BESS energy block

**Point ₹13,000/kWh, range [₹6,200, ₹19,000]/kWh, tier B.** CLN Energy (BSE-listed manufacturer,
"reviewed September 2026") publishes turnkey installed bands of **₹10,000–20,000/kWh for industrial
64–480 kWh** and **₹13,000–26,000/kWh for commercial 20–60 kWh**, and a component split of battery +
BMS 50–55 %, PCS 18–22 %, thermal management 7–10 %, fire suppression 5–8 %, civil/interconnect/
commissioning 10–15 % (accessed 2026-10-21 —
<https://storage.clnenergy.in/how-much-does-a-bess-cost-in-india/>). The DC-side share is therefore
**62–73 %** of turnkey:

```text
low    = 0.62 × ₹10,000/kWh = ₹6,200/kWh     (100 kWh case, industrial band)
high   = 0.73 × ₹26,000/kWh = ₹18,980/kWh    (30 kWh case, commercial band)
point  = 0.675 × ₹19,500/kWh = ₹13,163/kWh → ₹13,000/kWh   (commercial-band midpoint)
```

*What it does not include:* PCS, the isolation/transfer switch, civil works, HT connection, DISCOM
metering, land, or GST where the source is silent.

### BESS PCS

**Point ₹7,800/kW, range [₹3,600, ₹11,440]/kW, tier B.** No Indian **PCS-only** price list was found.
The estimate is share-based: PCS is 18–22 % of turnkey capex, and a 2-hour system costs 2 h × the
turnkey ₹/kWh (same CLN source as above):

```text
low    = 0.18 × 2 h × ₹10,000/kWh = ₹3,600/kW
high   = 0.22 × 2 h × ₹26,000/kWh = ₹11,440/kW
point  = 0.20 × 2 h × ₹19,500/kWh = ₹7,800/kW
```

Cross-check: the LBNL/Prayas bottom-up for India put the standalone battery inverter at **$70/kW**
(2018 USD, 1 MW/4 MWh), i.e. roughly ₹5,000/kW at the 2018 exchange rate (accessed 2026-10-21 —
<https://energy.prayaspune.org/images/pdf/lbnl-2001314.pdf>). That is inside the bracket and below the
point, which is what we would expect eight years later.

*What it does not include:* the isolation/transfer switch (`bess_isolation_inr`), grid-forming
capability, or a step-up transformer.

### BESS isolation / transfer switch

**Point ₹10,000, range [₹4,180, ₹15,500], tier C.** A 63 A three-phase automatic changeover is listed
at **₹4,180** (<https://www.indiamart.com/proddetail/63-amp-3-phase-automatic-changeover-20566594012.html>)
and a 63 A three-phase ATS panel at **₹15,500**
(<https://www.indiamart.com/proddetail/63-amp-ats-panel-2859247105891.html>), both accessed 2026-10-21.
The point adds breaker and enclosure to the changeover.

*What it does not include:* the approved electrical design (#50), protection coordination, or the
critical-bus wiring.

### BESS installation fraction

**0.125, range [0.10, 0.15], tier B.** Civil foundations, interconnection and commissioning are
10–15 % of turnkey BESS capex in the same CLN component split. The sourced share is of the **turnkey
total**; the leaf applies it to **hardware only**, so the implied total is within about 15 % of the
source's total. This is deliberate: #68 can compute `hardware × (1 + installation_frac)` without
double-counting the civil share already inside the component percentages.

*What it does not include:* HT connection, land, DISCOM metering, or EPC margin.

## BESS reconciliation

The three public anchors do not agree, and the point value is chosen to sit between them:

| Anchor | ₹/kWh | Scope | Tier |
|---|---|---|---|
| CTUIL benchmark, revised 2026 | 8,000 | Utility-scale BESS, benchmark for financial-closure compliance (₹0.80 crore/MWh) | A |
| NTPC Solapur EPC award, 30 Mar 2026 | 11,904 | 132 MW / 264 MWh, EPC, ex-GST, includes long-term maintenance (₹314.26 crore) | C |
| CLN Energy planning bands, 2026 | 10,000–26,000 | Turnkey C&I, 20–480 kWh | B |
| This BOM, 50 kWh + 50 kW | ≈ 23,600 | One small rural installation, excl. civil/HT | derived |

The BOM arithmetic for the last row: `(50 × 13,000 + 50 × 7,800) × 1.125 + 10,000 = ₹11,80,000` for
50 kWh, i.e. ₹23,600/kWh. A 100 kWh / 50 kW system gives ₹19,113/kWh. That is inside CLN's small-C&I
band, above the utility benchmarks, and consistent with a one-off site. It is **not** evidence that a
50 kWh system is cheap: it is the arithmetic the model will use.

Sources: CTUIL advisory
<https://www.ctuil.in/uploads/assets/178843860888Advisory%20related%20to%20Benchmark%20Project%20Cost%20and%20Land%20Requirement%20for%20RE%20Projects.pdf>
(accessed 2026-10-21); Business Standard report of the Solarworld / NTPC LoA
<https://www.business-standard.com/markets/capital-market-news/solarworld-energy-solutions-bags-rs-314-cr-bess-epc-order-from-ntpc-126033000359_1.html>
(accessed 2026-10-21, 314.26 crore / 264,000 kWh = ₹11,904/kWh); CLN as above. A cross-check on the
NTPC award appeared in trade press
(<https://www.thebatterymagazine.com/ntpc-awards-rs1391-crore-bess-epc-contracts-across-five-thermal-stations/>,
accessed 2026-10-21: ₹1,391 crore total across five stations, of which ₹314.26 crore for 132 MW/264 MWh).

## How the leaves combine

Cost arithmetic only — no revenue, no savings, no payback:

```text
per DT per month  = opex.sim_inr_month
                  + opex.maintenance_inr_month_per_dt
                  + opex.operator_inr_month × opex.operator_fte_per_dt
                  (point values: 99 + 1,000 + 750 = ₹1,849/month ≈ ₹22,188/year)

BESS capex        = energy_kwh × bess.energy_inr_kwh
                  + p_max_kw × bess.pcs_inr_kw
                  + bess_isolation_inr
                  + installation_frac × (the two hardware terms above)
```

`edge_gateway_inr` and `comms_modem_inr` are alternatives unless a site needs both, and
`smart_relay_inr` is per opted-in circuit, so #68 must multiply it by the participation count it
chooses.

## Exclusions (not in any leaf)

GST; basic customs duty; civil works beyond the BESS fraction; the DT itself; LV cable and service
connections; DISCOM/HES integration (licences, MDMS work, cyber approvals); project management and
financing; insurance; a platform/SaaS subscription; land; and the operator's training.

## What we did not find

These are deliberately **not** filled with a made-up number:

1. **A PCS-only ₹/kW price in India.** Manufacturer pages either ask for a quote or bundle the PCS in
   a full ESS. The PCS leaf is share-based and labelled as such.
2. **Platform/SaaS pricing per DT.** Our own product has no market price yet, and no Indian
   transformer-level SaaS tariff was published. #68 must treat it as a business-model hypothesis.
3. **Insurance for a community/DT-level BESS.** Premiums depend on the underwriter and the fire-safety
   design; no public rate schedule.
4. **A DT AMC / O&M rate per transformer.** Public DISCOM "item-wise rate" maintenance tenders exist
   (they surfaced in search), but the page we opened publishes no rates; the schedules sit behind the
   tender portal. Hence the tier-`none` assumption.
5. **A verified installed cost for a 200 kVA DT.** This is why
   `dispatch.ageing.dt_replacement_cost_inr` remains ₹6,00,000 at tier `none`. An internal research
   pass flagged a possible lower range, but no primary copy of the source was opened, so no number is
   adopted or repeated here.
6. **EVSE retrofit labour rates.** No published rate; folded into the controller line as an
   assumption.
7. **A government per-unit cost for an edge gateway/RTU.** The only official per-DT envelope we opened
   is the RDSS **metering** grant (₹3,450), which is not a controller.
8. **Operator M2M tariffs from the operators themselves.** Airtel/Jio/Vi publish products, not M2M
   price lists; only a reseller summary was opened.
9. **A primary copy of the UP minimum wage notification.** The compliance summary quotes the
   notification (26.09.2025, w.e.f. 01.10.2025); before the deck is frozen, open the Labour Department
   PDF at <https://www.uplabour.gov.in/Pages/MWA> and confirm ₹13,580.

## How to refresh before submission

Prices move; the 2026 BESS market in particular has been falling. Refresh in this order:

1. Re-open each URL in the [sources table](#sources-opened-2026-10-21). If a page is gone, say so and
   drop the row rather than keeping a stale number.
2. Prefer, in order: a tender award or government benchmark → a manufacturer list price → a credible
   industry/manufacturer report → a marketplace listing. If a higher tier appears, replace the leaf
   and re-tier it.
3. Change `value`, `range`, `source` and the access date in `config/assumptions.yaml`; keep the leaf
   **name** stable so #68 does not break.
4. Run `make assumptions` (or `python scripts/gen_assumptions_md.py`) and the test suite. The tests
   require every `economics.*` leaf to keep a URL (or an `assumption` marker) and a range that
   contains its value.
5. Re-check the BESS anchors first: CTUIL benchmark, the latest NTPC/SECI award, and the CLN bands.
   The BESS leaves are the most sensitive to a stale source.
6. If a source is behind a login/paywall or unreachable, do not guess: move the line to
   [What we did not find](#what-we-did-not-find) and leave a tier-`none` assumption.
7. State the access date in the deck wherever these numbers appear, and keep the "public prices, not
   quotations" caveat.

## Sources opened 2026-10-21

Every URL below was opened on 2026-10-21; the "used for" column says which leaf it supports.

| # | Source (URL) | Used for | Tier / terms |
|---|---|---|---|
| 1 | <https://www.ctuil.in/uploads/assets/178843860888Advisory%20related%20to%20Benchmark%20Project%20Cost%20and%20Land%20Requirement%20for%20RE%20Projects.pdf> | BESS benchmark ₹0.80 crore/MWh (₹8,000/kWh); land 1.2 acre/100 MWh | Government advisory (CTUIL, CERC GNA Regulations 2022); public document |
| 2 | <https://www.business-standard.com/markets/capital-market-news/solarworld-energy-solutions-bags-rs-314-cr-bess-epc-order-from-ntpc-126033000359_1.html> | NTPC Solapur EPC ₹314.26 crore / 132 MW / 264 MWh → ₹11,904/kWh | Trade press; quoted, not redistributed |
| 3 | <https://www.thebatterymagazine.com/ntpc-awards-rs1391-crore-bess-epc-contracts-across-five-thermal-stations/> | Cross-check on the NTPC award (₹1,391 crore, five stations) | Trade press |
| 4 | <https://www.indiamart.com/proddetail/iot-data-logger-2853160837112.html> | 4G LTE IIoT gateway ₹7,850/piece | Marketplace listing |
| 5 | <https://www.indiamart.com/proddetail/smanex-sr402-industrial-4g-lte-router-2858972783788.html> | Industrial 4G router ₹21,000/piece | Marketplace listing |
| 6 | <https://www.techovn.com/ev-charger-manufacturer-india/ev-charger-controller-oem> | OCPP AC controller board ₹16,100 (1-ph) / ₹23,000 (3-ph) + GST, MOQ 50 | Manufacturer list price |
| 7 | <https://www.indiamart.com/proddetail/schneider-zelio-logic-sr3-compact-smart-relay-programmable-controller-2856513802962.html> | Programmable relay ₹2,550 | Marketplace listing |
| 8 | <https://www.indiamart.com/proddetail/schneider-triple-pole-contactor-23910899291.html> | 63 A three-pole contactor ₹600 | Marketplace listing |
| 9 | <https://www.indiamart.com/proddetail/63a-ac-contactor-22269875273.html> | Second 63 A contactor data point ₹2,000 | Marketplace listing |
| 10 | <https://www.indiamart.com/proddetail/dol-starter-control-panel-5hp-7-5hp-20666371755.html> | 5–7.5 HP DOL starter panel ₹7,560 | Marketplace listing |
| 11 | <https://www.indiamart.com/proddetail/63-amp-3-phase-automatic-changeover-20566594012.html> | 63 A automatic changeover ₹4,180 | Marketplace listing |
| 12 | <https://www.indiamart.com/proddetail/63-amp-ats-panel-2859247105891.html> | 63 A ATS panel ₹15,500 | Marketplace listing |
| 13 | <https://zbotic.in/gsm-sim-card-for-iot-projects-best-operators-plans-india-2025/> | M2M plan bands ₹15–199/month; Airtel from ₹29 | Reseller blog |
| 14 | <https://www.sgcms.com/regulatory-updates/minimum-rate-of-wages-uttar-pradesh-october-2025/> | UP minimum wages, Oct 2025–Mar 2026: skilled ₹13,580, semi-skilled ₹12,123, unskilled ₹11,021 | Compliance summary of the 26.09.2025 notification |
| 15 | <https://in.indeed.com/career/electrician/salaries> | Electrician average ₹17,780/month (606 salaries, updated 27.08.2026); band ₹8,086–40,931 | Job-portal aggregate |
| 16 | <https://storage.clnenergy.in/how-much-does-a-bess-cost-in-india/> | Turnkey BESS bands by scale, component shares, containerised ₹1.2–2.1 crore/MWh | Manufacturer engineering publication (BSE-listed), not independent |
| 17 | <https://energy.prayaspune.org/images/pdf/lbnl-2001314.pdf> | LBNL/Prayas India bottom-up BESS cost; inverter $70/kW; $134/kWh in 2025 (2018 USD) | Research report PDF (LBNL-2001314) |
| 18 | <https://www.sansad.in/getFile/annex/266/AU1586_SkpYJr.pdf?source=pqars> | RDSS grant caps: ₹900 consumer meter, ₹3,450 DT meter, ₹6,300 feeder meter; TOTEX model | Government answer (Rajya Sabha USQ 1586, 09.12.2024) |
| 19 | <https://www.zetwerk.com/blog/bess/bess-cost-india/> | Cross-check: C&I BESS ₹15,000–40,000+/kWh depending on scale | Manufacturer blog |
| 20 | <https://energy.prayaspune.org/our-work/research-report/estimating-the-cost-of-grid-scale-lithium-ion-battery-storage-in-india> | Landing page for source 17 (report description, $134/kWh in 2025) | Research report page |

Not opened or not usable: Mercom India (blocked at the DNS level in this environment), the CESL
e-procurement portal (login), and operator M2M price lists (no public schedule).

## Provenance rows

The rows below are not yet recorded in `docs/PROVENANCE.md`:

| Dataset / source | URL | Licence / terms | Access date | Used for |
|---|---|---|---|---|
| CTUIL benchmark cost advisory (2026 revision) | see #1 above | Government of India advisory, public | 2026-10-21 | BESS ₹/kWh benchmark |
| Rajya Sabha USQ 1586 answer, Ministry of Power | see #18 above | Government of India, public | 2026-10-21 | RDSS per-meter grant caps |
| LBNL-2001314 / Prayas, *Estimating the Cost of Grid-Scale Li-ion Battery Storage in India* | see #17 above | LBNL report, public PDF, cited only | 2026-10-21 | Inverter $/kW cross-check |
| CLN Energy BESS cost guide (2026) | see #16 above | Manufacturer publication, cited only | 2026-10-21 | BESS bands and component shares |
| NTPC / Solarworld EPC award (Business Standard) | see #2 above | Trade press, cited only | 2026-10-21 | BESS ₹/kWh EPC anchor |
| UP minimum wage notification summary | see #14 above | Aggregator page quoting the state notification | 2026-10-21 | Operator wage floor |
| Indeed India electrician salary | see #15 above | Job-portal aggregate, cited only | 2026-10-21 | Operator wage market check |
| IndiaMART / Amazon / Zebotic / Tech OVN listings | see #4, #5, #7–#13 | Marketplace and manufacturer pages, cited only | 2026-10-21 | Gateway, relay, contactor, DOL, ATS, SIM, EVSE board |
