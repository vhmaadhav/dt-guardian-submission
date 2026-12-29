# Ownership and O&M model

Status: **PROPOSED** — this page records a proposed commercial and operating model for team
discussion. It is not a contract, a tariff proposal, an offer, or evidence that any organisation has
agreed to anything.

Issue #70. Companion page: [`pilot.md`](pilot.md) (the staged pilot and its gates). Cost inputs come
from [`economics-inputs.md`](economics-inputs.md) (#67) and the `economics.*` leaves in
[`config/assumptions.yaml`](../config/assumptions.yaml); the generated table is
[`assumptions.md`](assumptions.md). This branch is stacked on the #67 cost-inputs branch, so those
leaves are present here rather than on the integration branch.

> **No partnership exists.** At the time of writing, DT Guardian has no agreement — signed or
> verbal — with any DISCOM, self-help group (SHG), cooperative, EV-yard operator, BESS vendor,
> financier, installer, or Schneider Electric. No pilot site has been selected. The reference
> transformer DT-REF in [`neighbourhood.md`](neighbourhood.md) is a **simulated** reference
> neighbourhood, not a real feeder. The partner types are candidates only. Nothing here
> implies an endorsement, a commitment, or a live deployment.

## What this page does and does not do

It does four things:

1. Allocates the roles that a real deployment needs: who owns, operates, is paid, and is liable for
   each part of the system.
2. Separates **Core** from **Resilience** commercially, as required by the economic boundary in
   [`technical-contract.md`](technical-contract.md), and states a proposed payer and an alternative
   for every line.
3. States the resident-cost target and the service the resident gives up, tied to the tier rules and
   curtailment caps in [`technical-contract.md`](technical-contract.md).
4. Sets out the O&M model and the commercial/regulatory approvals that must exist before anything is
   installed or controlled.

It does **not**:

- compute a payback, an IRR, a tariff, or a benefit-cost ratio — **#68 owns the benefit/cost model**
  ([`economics-method.md`](economics-method.md)) and #69 owns the sensitivity/tornado chart;
- quote a price. Prices are public references and project assumptions in
  [`economics-inputs.md`](economics-inputs.md), not quotations;
- claim a measured resident bill, a measured comfort outcome, or a field-validated flexibility
  value. Those are design targets until a pilot produces data;
- decide who finally pays. The payer tables are **proposals**. Cost recovery, tariff treatment and
  any payment for flexibility are regulatory and contractual questions for the DISCOM, the state
  regulator and the team — not something this page can settle.

## Roles

The role names follow the issue and the prototype spec. "Liable" is a proposed allocation
for contract discussion, subject to legal review; it is not a legal opinion.

| Role | Owns (proposed) | Operates | Money flow (paid for / pays) | Liable for (proposed, subject to contract) |
|---|---|---|---|---|
| **DISCOM** (distribution utility) | The DT, LV network, protection and metering; the meter data; holds the distribution licence | Network switching, protection, supply restoration; approves anything connected downstream of the meter; receives the flexibility signal and the verified report | Pays for the service; does not receive a fee in the proposed model. It may capture avoided/deferred cost and reliability value (§ Value capture) | Network safety, protection coordination, supply quality, metering and regulatory compliance |
| **SHG / cooperative field operator** | Local tools, spares and the community relationship (not the electrical assets) | Installation support, local operation of the approved control envelope, first-line maintenance, customer liaison, endpoint checks | A share of the operator wage plus the maintenance allowance — `economics.opex.operator_inr_month` × `economics.opex.operator_fte_per_dt`, and `economics.opex.maintenance_inr_month_per_dt` | Workmanship and safety within its installation scope; response times; records. Not the control decision, network protection, or the BESS |
| **EV-yard operator** (flexibility provider) | The chargers, vehicles and yard wiring; the retrofit controller if it pays for it | Schedules charging within the departure-energy constraint; keeps vehicles ready; reports charger faults | Energy-cost savings or a solar-window price where one applies; possibly a flexibility/availability fee (none agreed). `tariff.public_ev_discount_pct` is press-reported and illustrative, not a confirmed tariff | Charger and vehicle safety on site; readiness by the agreed departure time; staff and customer safety |
| **Household / shop** (opt-in customer) | The premises wiring and the appliance; the connection | Opts in or out; uses the circuit normally; reports faults | Pays the normal retail tariff. The design target is **no separate charge** for participating (§ Resident cost). Any bill credit is a team decision, not a promise | Its own internal wiring and appliance; keeping the endpoint accessible; not tampering with the relay |
| **Critical-bus anchor** (clinic, community water pump or cold storage on the critical bus) | Owns its premises and its loads; not the BESS | Operates its own service; reports critical-load changes; joins the monthly island test | Pays its normal tariff; may pay an optional critical-supply service fee to the Resilience owner (**team decision, none agreed**) | Its own premises wiring and loads; keeping its critical load within the agreed size |
| **Software / integrator** (currently the DT Guardian team) | The controller software, firmware, configuration and the data-processing role | Forecast, thermal state, dispatch, logging, firmware and security updates; remote monitoring | A licence or service fee. **No price leaf exists** — see "What we did not find" in [`economics-inputs.md`](economics-inputs.md) | Software defects, cyber security of its own product, lawful data processing. Not the electrical installation, the network, or the BESS |
| **Resilience asset owner** (DISCOM or a third-party/ESCO, if used) | The BESS, PCS, isolation/transfer equipment and critical-bus wiring | Owns and maintains the resilience asset; contracts the OEM; holds insurance | An availability or service payment, or its own regulated/ESCO return. No agreement exists | BESS/PCS safety, fire safety, maintenance, insurance and replacement. Protection settings remain coordinated with the DISCOM |

Two boundaries matter more than the rest:

- **The DISCOM owns the network and the meter.** DT Guardian never owns or operates protection
  equipment, and never assumes it can control a load it cannot physically switch
  ([`technical-contract.md`](technical-contract.md), [`safety.md`](safety.md)).
- **The software role is not the electrical installer.** The integrator supplies the controller and
  the control logic; the field operator and the DISCOM remain responsible for the physical
  installation, protection and network safety.

### Asset ownership boundary (proposed)

| Asset | Proposed owner | Open point |
|---|---|---|
| DT, LV network, protection, metering | DISCOM | None; this is the assumed network boundary |
| Edge controller / RTU | DISCOM, or an ESCO that finances it | Who owns it if the DISCOM does not buy it; removal/transfer at contract end |
| Opt-in relay / contactor | The implementing agency (DISCOM or ESCO) | Whether the premises ever owns it; who pays if the resident already has an RDSS smart-meter load-limit relay |
| EVSE retrofit controller | EV-yard operator, or DISCOM if it funds the retrofit | Split between charger owner and controller owner |
| BESS, PCS, isolation/transfer, critical-bus wiring | Resilience asset owner (DISCOM or ESCO) | Regulated asset vs third-party asset; insurance and replacement reserve |
| Software, firmware and configuration | Integrator (licensed); DISCOM owns its data | Licence terms, escrow, exit and data-return obligations |
| Meter and endpoint data | DISCOM as data owner; resident as data subject; integrator as processor | Data-sharing agreement, retention, access for the field operator |

## Money flows (proposed)

![Money, ownership, data and energy flows (PROPOSED)](submission/assets/money-flows.svg)

This diagram is PROPOSED. It is regenerated by `make submission-money-flows` and is a companion to the
software-loop diagram in `architecture.svg`, not a replacement for it.

| From | To | For what | Cost reference | Status |
|---|---|---|---|---|
| Funding route | DISCOM | Core capex (grant or own capex) | `economics.capex.edge_gateway_inr`, `economics.capex.smart_relay_inr`, `economics.capex.evse_controller_inr`; `economics.capex.comms_modem_inr` only where the gateway has no modem | proposed |
| DISCOM | SHG / cooperative | O&M contract: operator share and maintenance allowance | `economics.opex.operator_inr_month` × `economics.opex.operator_fte_per_dt`; `economics.opex.maintenance_inr_month_per_dt` | proposed |
| DISCOM | Software integrator | Software or service fee | **no leaf: unpriced** | none agreed |
| Households & shops | DISCOM | Normal retail tariff; no separate charge (design target) | `tariff.grid_base_inr_kwh` (retail rate, not a bill) | proposed |
| E-rickshaw yard operator | DISCOM | Tariff; solar-window EV price | `tariff.public_ev_discount_pct` | illustrative |
| DISCOM | Resilience asset owner | Availability payment if ESCO-owned | **no leaf: unpriced** | none agreed |
| Critical-bus anchor | Resilience asset owner | Optional critical-supply fee | **no leaf: unpriced** | team decision |

The resident's money flow is only the normal retail tariff. That is a design target, not a measured
bill. The SHG or cooperative is paid by the DISCOM under an O&M contract priced from the `economics.opex.*`
leaves. The integrator fee and DISCOM/HES integration have no leaf, so they are **unpriced, not zero**.
Resilience money flows are separate from Core: Core is not used to justify the battery, and the
critical-bus anchor's fee, if any, is not a Core payment.

If the Lean Core tier from #181 is adopted, the in-home relay line and its install visit drop out; pumps
and the yard stay.

## Core vs Resilience: who pays

The two products are commercially separate. **Core** is the edge controller, the opted-in endpoints
and the O&M that keeps them working. **Resilience** is the BESS, the PCS, the approved isolation and
the critical-bus wiring. Resilience is not funded out of Core savings, and Core is not used to
justify a battery.

**Proposed default:** the DISCOM funds Core capex and opex (using an RDSS or other grant where it is
eligible), and a local SHG/cooperative delivers the field service under a DISCOM contract. Resilience
is separately funded — grant/RDSS or DISCOM capex where the critical load justifies it, with a
third-party/ESCO as the alternative. The resident pays no separate charge in either case. **This is
a proposal, not an agreed commercial structure.**

The funding routes named in the issue — DISCOM capex, third-party/ESCO and grant/RDSS — plus a
cooperative/CSR variant imply different things for the resident:

| Funding route | Who owns the asset | Who operates it | Resident direct cost | Resident indirect cost / risk | Where it fits |
|---|---|---|---|---|---|
| **DISCOM capex** (with RDSS or other grant where eligible) | DISCOM | DISCOM, with an SHG/cooperative field contract | None proposed | The cost may enter the DISCOM's regulated cost base and therefore the tariff, if the regulator allows it | Core, and Resilience where the critical load is a network asset |
| **Third-party / ESCO** | ESCO or a private owner | ESCO, sub-contracting field work | None proposed | The ESCO needs a return; the DISCOM pays for it and may recover it through the tariff if the regulator allows. Contract length and exit matter | Resilience first; Core where the DISCOM does not want capex |
| **Grant / RDSS** | The grant recipient (usually the DISCOM) | DISCOM or its contractor | None proposed | May have no direct tariff effect during the grant, but the asset still needs O&M and replacement after it. A grant is not a business model | Core pilots and first Resilience units |
| **Cooperative / CSR variant** | Cooperative or CSR-funded body | Cooperative, with the DISCOM approving network work | None proposed | Depends on the funding source; may not be repeatable at scale. Not proposed as the default | A single village or a demonstration site |

None of these routes is selected. The rows describe the trade-off, not an agreement.

### Core

| Line | Cost reference | Proposed payer | Alternative | What it implies for the resident |
|---|---|---|---|---|
| Edge controller per DT (forecast, thermal twin, optimiser, logging, enclosure, commissioning) | `economics.capex.edge_gateway_inr` | DISCOM capex, or grant/RDSS where eligible | ESCO/integrator owns it and charges the DISCOM a service fee | No direct charge. If the DISCOM recovers it in the tariff, the resident pays indirectly — a regulatory decision, not modelled here |
| Opt-in circuit relay/contactor, installed | `economics.capex.smart_relay_inr` (per circuit) | Implementing agency (DISCOM or ESCO) | Resident buys a subsidised relay; or use the load-limit relay of an existing RDSS smart meter, which needs integration rather than new hardware | No direct charge is the target. If the resident must buy the relay, the opt-in case weakens sharply in low-income premises |
| EVSE controller retrofit, installed | `economics.capex.evse_controller_inr` (per charger) | EV-yard operator, or DISCOM if it funds the retrofit | Shared cost or ESCO | Not a household cost; the yard operator may recover it through charging prices |
| Cellular modem (only where the gateway has no integrated modem) | `economics.capex.comms_modem_inr` | DISCOM/implementing agency | Integrator bundles comms into the service fee | No direct charge. The leaf is conditional — do not add it and the gateway's cellular part together |
| Data SIM | `economics.opex.sim_inr_month` (per node) | DISCOM opex | Integrator service fee | No direct charge |
| Installation and commissioning of the above | Included in the installed `capex.*` leaves' notes | Same payer as the hardware | Same | No direct charge, unless the resident chooses to pay for a premium relay |
| Core O&M: periodic inspection, consumables, first-line replacements | `economics.opex.maintenance_inr_month_per_dt` plus the operator share (`economics.opex.operator_inr_month` × `economics.opex.operator_fte_per_dt`) | DISCOM opex, contracted to the SHG/cooperative | ESCO bundles O&M into its service fee | No direct charge. The field operator is paid; the resident is not |
| Software, DISCOM/HES integration, cyber approval, project management | **No leaf.** See "What we did not find" and "Exclusions" in [`economics-inputs.md`](economics-inputs.md) | DISCOM or integrator, depending on the contract | Grant-funded pilot; open-source core plus paid integration | No direct charge, but the cost is **unpriced** and must not be presented as zero |
| Insurance, financing, training | **No leaf** (excluded) | The party that owns the asset | Grant/ESCO | No direct charge in the proposal; still unpriced |

### Resilience

| Line | Cost reference | Proposed payer | Alternative | What it implies for the resident |
|---|---|---|---|---|
| BESS energy block (LFP, BMS, thermal management, fire suppression) | `economics.bess.energy_inr_kwh` | Separate Resilience funding: grant/RDSS, or DISCOM capex where the critical load justifies it | Third-party/ESCO owns the BESS and sells availability to the DISCOM or the critical-load owner | No direct charge in the proposal. If the DISCOM treats it as a regulated asset, cost recovery is a tariff question |
| PCS (grid-forming) | `economics.bess.pcs_inr_kw` | Same as the BESS | ESCO | Same |
| Isolation/transfer switch, breaker, enclosure, protection | `economics.capex.bess_isolation_inr` | Same as the BESS | ESCO | Same |
| Civil works, interconnection, commissioning | `economics.bess.installation_frac` (fraction of hardware) | Same as the BESS | ESCO | Same |
| Approved electrical design, critical-bus wiring, protection coordination | **No leaf.** Excluded from [`economics-inputs.md`](economics-inputs.md) | Resilience asset owner / DISCOM | Grant | Safety-critical and unpriced here; it must be engineered and approved before any purchase |
| BESS O&M, fire-safety inspection, insurance, replacement reserve | **No leaf.** Excluded; no public insurance rate was found | Resilience asset owner or ESCO | OEM full-service contract | No direct charge in the proposal; the cost is real and must be in the Resilience business case (#68) |
| Monthly island test and failure drill | Operator time, not separately priced | Resilience asset owner / DISCOM | ESCO | No direct charge; the test is a condition of operation, not an optional extra |

**Why the split is not cosmetic.** A Core-only deployment can shift EV and pump demand and curtail
opted-in T2 circuits; it cannot keep the clinic and telecom tower supplied during an outage. A
Resilience deployment adds a battery and an approved island, and therefore adds electrical safety,
protection-coordination and fire-safety obligations that Core does not have. Mixing the two in one
budget hides the fact that Resilience is a capital asset with its own O&M and insurance, while Core
is mostly a controller plus endpoint and service cost.

**Second-life batteries (#181).** At the sourced central inputs, a second-life pack costs more over 10
years than new LFP, because replacements dominate the difference. It breaks even only when its all-in
price is at or below the central break-even fraction of the new DC-block price, **0.542**, as the
[`results/secondlife.md`](../results/secondlife.md) headline table prints it. So it is a price-gated
option, not the default. This is a synthetic sensitivity with no supplier quote.

## Resident cost

**Design target: a participating household pays little or nothing for taking part.** The target is
that the controller and the opt-in relay are funded by the implementing agency, that the retail
tariff is unchanged, and that the resident receives the same or better service. This is a **design
target, not a measured outcome**. No household bill has been modelled, no willingness-to-pay survey
has been run, and no tariff treatment has been agreed.

What the resident gives up is not money; it is **minutes of control and some comfort**, bounded by
the tier rules in [`technical-contract.md`](technical-contract.md). The dispatcher prices discomfort
internally through `dispatch.weights.discomfort`, but that weight is a design choice in the
register, not a measured valuation of comfort or a welfare estimate:

| Tier | Typical load in DT-REF | Control level | Cap in the technical contract | What the resident gives up | Direct payment (proposed) |
|---|---|---|---|---|---|
| **T0** critical service | Clinic, telecom tower | None; never curtailed by DT Guardian | `curtailment_limits.t0_curtailment` = never | Nothing | Normal tariff |
| **T1** livelihood | Shops (behavioural); street lighting (not curtailed) | Behavioural request for shops; no remote shedding; not curtailed in normal mode | `curtailment_limits.t1_normal_mode` = not curtailed; emergency only, `curtailment_limits.t1_emergency_max_continuous_min` | In an emergency only, a short interruption; no normal-mode curtailment | Normal tariff |
| **T2** comfort | Household AC/cooler on an opted-in circuit | Opt-in circuit only | `curtailment_limits.t2_opt_in_max_continuous_min` and `curtailment_limits.t2_opt_in_max_daily_min` per circuit; full-circuit AC curtailment is at most two consecutive steps and six per local day ([`safety.md`](safety.md)) | The appliance is off for the capped minutes; the room warms or the cooler stops. This is a comfort loss, not a safety loss | Normal tariff; no separate charge |
| **T3** time-flexible | E-rickshaw yard, water pumps | Direct (approved endpoint) | `curtailment_limits.t3_departure_and_pump_hours`: departure energy and daily pump run-hours must be met when physically feasible | Timing, not energy: charging or pumping moves to another hour. The vehicle must still be ready by departure; the pump must still meet its daily hours | Normal tariff, or the solar-window EV price where one applies (press-reported and illustrative today) |
| Behavioural | Everyone else | Request/alert only | `curtailment_limits.behavioural_counts_as_control` = false | Nothing enforced; the resident may choose to respond | Normal tariff |

Three caveats the team must keep in the deck:

- **The caps are design choices from #10, not statutory entitlements.** They are configurable per
  asset and still marked PROPOSED in [`technical-contract.md`](technical-contract.md).
- **"Little or nothing" is not "free".** If the DISCOM recovers Core capex or opex through the
  tariff, the resident pays indirectly. If the resident buys the relay, the direct cost is real. Both
  are open questions (§ Open questions).
- **No compensation is promised.** A bill credit, a comfort payment, or a verified-flexibility
  payment to the household are all options; none is agreed, priced, or modelled here.

## Value capture

The controller can create value only where its action changes a measured outcome. The table below
separates what the DISCOM might pay for from what is genuinely attributable to the controller. No
payback or benefit number is computed here; **#68 owns that model**
([`economics-method.md`](economics-method.md)) and #69 owns the sensitivity analysis.

| Value stream | Who captures it | What the controller directly causes | Monetisable today? | Caveat |
|---|---|---|---|---|
| **Verified flexibility / peak reduction** | DISCOM | `verified_flex_kwh`, `verified_flex_mean_kw`, `peak_kva` — the load-side reduction against a no-control baseline during the top 10 % of BAU kVA steps | Not as settlement. It is a **BAU-minus-actual proxy**, not a settlement-grade baseline | [`metrics.md`](metrics.md) documents the definition and that it can be negative; a payment needs an approved baseline, a measurement boundary and an independent verifier |
| **ToD energy** | Whoever pays the EV/pump or premises tariff (yard operator or resident) | `tod_energy_cost_inr` — a time-of-day cost proxy using `tariff.grid_base_inr_kwh`, `tariff.grid_tod_summer_bands` / `tariff.grid_tod_winter_bands` | Only as a proxy. It is **not a bill** | Savings depend on the tariff, the customer's slab, and behaviour; the solar-window EV discount is press-reported and illustrative (`tariff.public_ev_discount_pct`), not a confirmed tariff |
| **Deferred augmentation** | DISCOM | A lower peak and lower ageing, **only below the augmentation threshold** | Not yet | The technical contract limits deferral value to below the augmentation threshold; `dispatch.ageing.dt_replacement_cost_inr` is tier `none` (no validated 200 kVA installed cost), so the value cannot be computed credibly yet |
| **Avoided failure / maintenance** | DISCOM | Nothing the controller has demonstrated | **No** | DT failure causality is not established and no validated failure or AMC rate exists. Do not count it in the business case |
| **Resilience / reliability** | Critical-load owner and DISCOM | `essential_eens_kwh`, `essential_customer_min_lost`, `critical_bus_availability_pct` during an outage | Not as a market product today | The BESS on the `critical_bus` topology serves the critical bus only and **does not materially shave the DT peak**; a `lv_busbar` topology is a team decision and would change both value and O&M |
| **Renewable alignment** | Sustainability reporting, not a revenue line | `renewable_aligned_kwh`, `flex_kwh_solar_window_kwh` | No | Report it as an outcome; do not convert it to a CO₂ or generation-avoided number |

**Only benefits the controller directly causes.** Do not add economy-wide renewable curtailment
avoided, CO₂ avoided, generation avoided, or "DT failures avoided" unless a committed run measures
the causal link. The causal chain the project is allowed to claim is: renewable variability → evening net-load ramp → local transformer
constraint → flexibility dispatch → critical-load reliability.

### What the DISCOM pays for

In the proposed model the DISCOM pays for a **service**, not for a dashboard:

- **Core service:** a working controller, maintained endpoints, a verified event report, and a
  dispatch service that stays inside the approved envelope. Payment could be a fixed service fee, an
  availability fee, or a performance fee — none is agreed.
- **Verified flexibility:** only against a baseline and method agreed **before** the event. The
  current `verified_flex_kwh` is a research proxy; it is not a settlement metric.
- **Resilience:** a separate availability/reliability service for the critical bus, funded from the
  Resilience budget. The DISCOM may own the asset or buy the service from an ESCO.

In this proposal the DISCOM does **not** pay separately for: unverified "flexibility" claims, a
forecast accuracy percentage on its own, a dashboard, or a battery that only shifts energy behind
the meter without an approved value stream.

### What is explicitly not monetised here

- A payback period, NPV, IRR, or a rupee-per-kW value of flexibility. **#68** owns those
  ([`economics-method.md`](economics-method.md)).
- A tariff or a surcharge. That is a regulatory filing, not a project document.
- A carbon credit or a renewable-energy certificate.
- A capacity market or ancillary-services product. The Indian regulatory position for
  distribution-level flexibility is not established in this repo's evidence.

## O&M model

O&M is what keeps a deployed controller trustworthy: someone must notice a dead gateway, replace a
welded contactor, keep the firmware patched, test the battery, and answer the resident. The model
below is a **proposed operating model**, not a signed SLA. Rates live in the register; do not copy
them into a contract without review.

### Who does what

| Function | Remote / field | Proposed owner | Notes |
|---|---|---|---|
| Health monitoring, alarms, log review | Remote | Integrator, with DISCOM operations | Daily automated check; a human review on alarm |
| Dispatch oversight and approval | Remote/on-site | DISCOM operations, supported by the SHG operator | Gate 1 starts human-in-the-loop (see [`pilot.md`](pilot.md)) |
| Visual inspection, cleaning, torque checks, relay/contactor replacement | Field | SHG/cooperative field operator | First-line maintenance |
| Thermography and electrical testing | Field | SHG/cooperative, or a contracted electrician | Proposed quarterly thermography; annual electrical inspection |
| Firmware and security updates | Remote, with field fallback | Integrator | Signed images, staged rollout, rollback; DISCOM cyber approval |
| BESS/PCS maintenance, fire-safety inspection | Field | Resilience asset owner / OEM service | Monthly functional test; annual protection test (proposal) |
| Protection coordination and network switching | Field | DISCOM only | Never delegated to the operator or the integrator |
| Customer consent, opt-out and complaints | Field/remote | SHG/cooperative, with DISCOM oversight | Consent register is the source of truth |
| Data requests and breach response | Remote | DISCOM data owner and integrator | Under the data-sharing agreement |

### Inspection and test cadence (proposal)

These frequencies are an operating proposal, not a sourced standard and not a contractual SLA. They
are chosen to match the monthly maintenance allowance in the register and the monthly resilience
test required by the pilot gate. The team and the DISCOM must set the final cadence in the O&M
contract.

| Asset | What is checked | Proposed cadence | Who |
|---|---|---|---|
| Edge controller / gateway | Heartbeat, CPU/temperature, storage, clock, firmware version, log integrity, local control still works with the uplink down | Automated daily; physical visual/clean monthly; thermography quarterly | Integrator (remote); field operator (physical) |
| Opt-in relay / contactor | Self-test and acknowledgement, enclosure, terminal torque, contact wear, correct fail-to-supply behaviour | Monthly visual; annual electrical inspection; replacement on failure | Field operator |
| EVSE controller | OCPP heartbeat, connector/earthing, RCD test, schedule acknowledgement, departure-energy delivery | Monthly; annual electrical test | Field operator / yard operator |
| Pumps | Starter, overload, run-hour counter, schedule acknowledgement | Monthly in season; before and after the monsoon | Field operator |
| Comms / SIM | Signal, data usage, SIM status, APN/VPN | Automated daily; SIM replacement as needed | Integrator |
| BESS and PCS | SoC/health/alarms, thermal management, fire suppression, isolation/transfer, functional island test | Remote daily; visual monthly; functional island test monthly; protection test annual (proposal) | Resilience owner / OEM; DISCOM witnesses the transfer |
| Critical bus | Transfer operation, backfeed prevention, labelling, protection settings | Monthly test; annual protection coordination review | Resilience owner and DISCOM |
| Cyber and access | Accounts, keys, firmware signature, vulnerability review | Before each release; periodic review (proposal) | Integrator and DISCOM IT |

### Remote vs field split

- **Remote:** monitoring, alarm triage, log review, forecast/thermal health, configuration, firmware,
  security patching, reporting, and the first diagnosis of every incident. No control decision may
  depend on the cloud ([`architecture.md`](architecture.md)); remote work is supervision and
  maintenance, not the control loop.
- **Field:** anything that touches wiring, torque, contactors, the battery, the isolation/transfer
  switch, or the customer's premises. The field operator also performs the physical replacement and
  confirms the endpoint is back in a known state.
- **DISCOM:** protection, network switching, metering, and any work on the network side of the meter.
  The field operator never operates protection equipment.

### Spare-parts strategy (proposal)

- **Pooled spares at the operator's cluster store:** at least one spare gateway, a relay/contactor
  set, fuses/MCBs, a SIM, and the tools needed to swap them. The exact quantity is a team decision
  once the DT count per operator is fixed.
- **Repair by replacement** for the gateway and relay/contactor; bench repair is not attempted in the
  field.
- **BESS/PCS:** OEM warranty and a service contract; do not hold major BESS spares at the cluster
  store. The replacement lead time is a Resilience business-case input (#68), not a number invented
  here.
- **Consumables:** enclosures, glands, labels, desiccant, and earthing hardware.
- **Obsolescence:** the integrator maintains a supported firmware/hardware list and a last-order
  date; the DISCOM approves replacements.

### Response and escalation (proposal)

Severity and response targets are proposals for the O&M contract. They are not an SLA and have not
been agreed with any operator or DISCOM.

| Severity | Example | First response (proposal) | Restoration target (proposal) | Escalation |
|---|---|---|---|---|
| **S1 safety / security** | Smoke, shock risk, backfeed, unauthorised control, data breach | Immediate remote stop; site the same day | Make safe first; restore only after approval | Field operator → DISCOM control room → integrator; emergency services if life safety is at risk |
| **S2 loss of control at a DT** | Controller down, uplink down, relay stuck, dispatch blocked | Remote triage within 4 working hours; site within 2 working days | Restore local control or revert to no-control | Integrator → DISCOM operations → team lead |
| **S3 single endpoint** | One relay or EVSE controller offline | Remote triage within 1 working day; site at the next scheduled visit or within 7 days | Replace/repair; confirm fail-to-supply | Field operator → integrator |
| **S4 performance / records** | Forecast drift, log gap, a wrong why-record | 5 working days | Fix in the next release or visit | Integrator |

Escalation path: resident or yard operator → SHG/cooperative coordinator → DISCOM operations →
integrator. Safety events go to the DISCOM control room immediately; cyber events go to DISCOM IT and
the integrator. The operator has **stop-the-line authority**: anyone can pause control and restore
the affected circuits without waiting for approval.

### Firmware and security updates

- The integrator owns the firmware, the signing key, the software bill of materials and the
  vulnerability response.
- Updates are signed, staged, and reversible. A failed update must leave the controller in its last
  known safe local mode; it must not require the cloud to keep controlling.
- The DISCOM approves the change window and any update that touches communications, data access, or
  protection-adjacent behaviour. The field operator executes a physical update only when remote
  update is impossible.
- Security patches are prioritised by severity; a critical vulnerability can trigger an emergency
  change outside the normal window.
- The integrator reports security incidents to the DISCOM data owner and supports the breach
  response. Logging and data minimisation are part of the design, not an afterthought.

### How the opt-in endpoint is maintained

- The relay/contactor is installed and tested by the field operator, with the resident present where
  possible; the consent record is linked to the endpoint ID.
- A monthly self-test confirms the relay can open and close and that the controller can read its
  state. A failed self-test raises an S3 incident.
- The endpoint is required to **fail to the supplied state**: if the controller or comms link is
  lost, the appliance stays supplied and the controller treats the endpoint as uncontrollable with
  worst-case (full) consumption, as required by [`technical-contract.md`](technical-contract.md) and
  [`safety.md`](safety.md). The design intent is that a customer is not left dark because a
  controller lost its link.
- Opt-out is immediate: restore the circuit, remove it from the control set, keep the audit record.
- Replacement follows the pooled-spares process; the resident is told what is being replaced and why.

### Records and reporting

- **Per action:** setpoint/relay decision, why-record, operator approval, endpoint acknowledgement,
  realised effect.
- **Per day:** cap counters per circuit, opt-outs, faults, incidents.
- **Per month:** O&M report to the DISCOM — inspections, failures, response times, spares used,
  firmware state, open incidents.
- **Per event:** a verified-flexibility report using the `verified_flex_*` metrics, labelled as a
  proxy, plus the raw baseline and actual series so the DISCOM can re-derive it.
- **Retention and access:** set in the data-sharing agreement; the resident can see their own
  control history.

### Cost references, not rates in prose

The monthly O&M build-up is the `economics.opex.*` set in
[`config/assumptions.yaml`](../config/assumptions.yaml), with the arithmetic shown once in
[`economics-inputs.md`](economics-inputs.md) ("How the leaves combine"). In particular:

- `economics.opex.operator_inr_month` is a wage (tier `B`), not a per-DT rate;
  `economics.opex.operator_fte_per_dt` converts it to a per-DT share and is **tier `none`** — a
  staffing choice, not a sourced ratio.
- `economics.opex.maintenance_inr_month_per_dt` is a planning assumption, **not a quoted AMC rate**.
- `economics.opex.sim_inr_month` is a data-plan reference, not an operator tariff.
- There is **no leaf** for BESS O&M, insurance, replacement, software/SaaS, DISCOM/HES integration,
  training, or project management. Those must be added or explicitly excluded by #68; they are not
  zero.

## Commercial and regulatory gates

Nothing can be installed or controlled until the relevant approval exists. The table is a checklist,
not a claim that any approval has been sought.

| Gate | What needs approval | Proposed approver | Evidence to hold | Status |
|---|---|---|---|---|
| **Downstream-of-meter connection** | Any relay, contactor, EVSE controller or sensor connected on the customer side of the meter | DISCOM | Electrical design, installation certificate, test record, consent | Not started; no approval exists |
| **Isolation / transfer (Resilience)** | The critical-bus island, transfer switch, protection and backfeed prevention | DISCOM protection/operations and the authority having jurisdiction for the installation | Approved single-line, protection coordination study, test record, label schedule | Not started; the #50 electrical design is not present in this branch |
| **Protection coordination** | Settings that affect the DISCOM's protection | DISCOM | Coordination study and signed settings | Not started |
| **Meter data sharing** | Access to 15-min P/Q/V, top-oil (if available), outage/rostering data | DISCOM data owner and legal | Data-sharing agreement, purpose limitation, retention, security controls | Not started; no data-sharing agreement exists |
| **Consent for control** | Remote control of an opted-in circuit or direct load | Each household/shop or yard operator | Recorded, informed, revocable consent linked to the endpoint | Not started; no consent has been collected |
| **Cyber / IT** | Controller, comms, remote update, data access | DISCOM IT/OT security | Architecture, SBOM, update process, incident plan | Not started |
| **Tariff / payment** | Any charge, credit or payment for flexibility or resilience | State regulator and DISCOM, with legal review | Filing or approved scheme; never assumed | Not started; no tariff or payment scheme exists |
| **Fire safety (Resilience)** | BESS siting, fire suppression, emergency response | Fire authority / DISCOM, per the authority having jurisdiction | Fire-safety design, audit, training record | Not started |
| **Insurance** | BESS, third-party liability, installation | Insurer / asset owner | Policy and exclusions | Not started; no public rate was found (#67) |
| **O&M contract** | Who responds, how fast, who pays, who is liable | DISCOM and operator | Signed contract with the response table above | Not started |

**No partnership exists.** There is no DISCOM approval, no data-sharing agreement, no consent, no
isolation approval, no protection sign-off, no insurance, and no O&M contract. The team must not
describe any of these as "in progress" or "agreed" until a signed document exists.

## Open questions / team decisions

These are **team decisions** for Maadhav and Sachin (with the eventual partner), not decisions this
page can make. They are also the questions a reviewer or judge is most likely to ask.

1. **Who owns the edge controller and the relay after installation?** DISCOM, ESCO, or the premises?
   What happens at contract end — removal, transfer, or abandonment?
2. **Who pays for the opt-in relay if the resident already has an RDSS smart meter with a load-limit
   relay?** Is that an integration cost (no new hardware) or a new device? The #67 leaf is an upper
   bound for that path, not a quote.
3. **Is Core recovered through the tariff, an RDSS/other grant, or a separate service fee?** This
   determines whether "the resident pays little or nothing" is true directly, indirectly, or only
   during the grant period.
4. **Who contracts the SHG/cooperative — the DISCOM, the integrator, or the gram panchayat?** Who
   pays the wage, who supervises, and who can stop the work?
5. **What is the settlement-grade baseline for verified flexibility?** `verified_flex_kwh` is a
   research proxy; a payment needs a pre-agreed baseline, a measurement boundary, and an independent
   verifier.
6. **Is there any resident compensation or bill credit?** If yes, who pays it and how is it
   administered? If no, the resident's only return is service quality and any ToD saving.
7. **Who owns and funds Resilience — DISCOM regulated asset, third-party/ESCO, or grant?** Who holds
   the insurance, the replacement reserve, and the fire-safety liability?
8. **Which BESS topology?** `critical_bus` serves only T0 and cannot shave the DT peak; `lv_busbar`
   can offset DT load but changes the value case, protection and O&M. This is already an open team
   decision.
9. **What is the cyber-approval path and the firmware-update authority?** Can the integrator push a
   signed update without a DISCOM change window? Who holds the signing key?
10. **What does "resident cost" include?** Only the bill, or also the relay, the wiring, the
    inconvenience, and any lost work time during an installation visit?
11. **Is the pilot allowed to pay the EV-yard operator for flexibility?** If not, the yard's
    participation depends on the solar-window price or on service quality.
12. **What is the liability cap and who carries it** for a missed EV departure, a comfort complaint,
    a data breach, or a BESS incident? The role table is a starting point, not an allocation.
13. **Who funds the critical-bus anchor's share of Resilience?** An anchor fee, the DISCOM, or a grant?
    And does an anchor that pays no fee still get priority on the critical bus?

## Related documents

- [`pilot.md`](pilot.md) — staged pilot and gates.
- [`technical-contract.md`](technical-contract.md) — tiers, caps, fail-safe, economic boundary.
- [`safety.md`](safety.md) — dispatcher safety, curtailment counters, BESS behaviour.
- [`metrics.md`](metrics.md) — metric definitions, including the verified-flexibility proxy.
- [`economics-inputs.md`](economics-inputs.md) — cost evidence behind every `economics.*` leaf.
- [`economics-method.md`](economics-method.md) — #68 benefit/cost model by DT loading segment
  (formulas, sources, exclusions and the questions it cannot answer).
- [`assumptions.md`](assumptions.md) — generated register table.
- [`neighbourhood.md`](neighbourhood.md) — DT-REF, the simulated reference neighbourhood.
- [`architecture.md`](architecture.md) — offline-first control loop.
