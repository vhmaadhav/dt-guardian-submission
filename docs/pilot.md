# Staged pilot and gates

Status: **PROPOSED** — this is a gate design for team discussion. There is **no pilot, no selected
site, no partner, no approval, and no data-sharing agreement**. No gate has been entered.

Issue #70. Companion page: [`economics.md`](economics.md) (ownership, funding, resident cost, O&M).
The gate names follow the business-pilot notes: shadow mode →
managed-load pilot → resilience pilot. The control levels and caps are the ones specified in
[`technical-contract.md`](technical-contract.md); this page does not invent new control levels.

> **What this page is not.** It is not a commitment to run a pilot, a schedule, or a claim that a
> utility has agreed to host one. Every duration is a **proposal**. DT-REF in
> [`neighbourhood.md`](neighbourhood.md) is a **simulated** reference neighbourhood, not a pilot
> site. Candidate partner types in the business-pilot notes are
> candidates only. No Schneider Electric endorsement, partnership, or pilot exists.

## Gate map

```text
Gate 0 — shadow mode          Gate 1 — managed loads            Gate 2 — resilience
read-only data, no control  →  control only opted-in circuits  →  BESS island on the critical bus
forecast/thermal validation    with caps and a human in the loop   only after approved electrical design
```

The gates are sequential by default. A gate can be stopped at any point without weakening the
previous gate; no gate may be skipped. Gate 2 may run only after Gate 1 exits, or under a separate,
equally explicit approval if the Resilience asset has an independent owner and safety case — that
parallel path is a team decision, not an assumption.

## Rules that apply at every gate

1. **No control without consent.** A circuit or load is controllable only if it is on the signed
   opt-in register (or is a direct, approved utility/yard endpoint). Behavioural requests are not
   control ([`technical-contract.md`](technical-contract.md)).
2. **T0 is never curtailed. T1 is not curtailed in normal mode** and only under the emergency rule
   in the technical contract. The pilot does not relax either rule.
3. **Offline-first.** A control decision never depends on the cloud
   ([`architecture.md`](architecture.md)). Gate 0 is read-only; Gate 1 must keep working with the
   uplink down; Gate 2 must island without a cloud command.
4. **Stop-the-line authority.** The field operator, the DISCOM operator, or the integrator can pause
   control and restore the affected circuits immediately, without waiting for approval.
5. **Change control.** Any change to caps, control scope, firmware, consent handling, or electrical
   design re-opens the gate it affects. A "small" change is still a change.
6. **Evidence discipline.** Gate evidence is labelled **synthetic**, **read-only field data**, or
   **controlled pilot data**. No synthetic result is presented as a field result, and no pilot result
   is presented as a product guarantee.
7. **Claims discipline.** A gate report says what was measured and what was not. It does not claim
   avoided failures, CO₂, a tariff saving, or a partnership.

A **control-integrity incident** (used in Gate 1) is any of: an action outside the approved envelope;
control of a non-consenting, T0 or T1 load; a cap breach; a failure to restore; an action without the
required approval or log; a firmware/configuration change outside change control; or a data access
outside the data-sharing agreement.

## Gate 0 — shadow mode

**Goal:** prove that the forecast, thermal twin and data pipeline work on the utility's own DT data
before anyone is given a control path. Gate 0 is read-only: it observes and predicts, and issues no
setpoint or relay command.

### Entry criteria

- Written DISCOM permission for **read-only** access, a signed data-sharing agreement, a named data
  owner, and a completed security review of the data path.
- A real DT selected in the **approaching watch/overload** segment described in
  the business-pilot notes, with its nameplate, rating, cooling
  type, year, single-line and protection arrangement recorded. A severely overloaded DT is a bridge
  case, not the first shadow site; a lightly loaded DT is a "don't deploy here" comparison, not a
  validation site.
- Read-only instrumentation installed and tested: **15-min P, Q and V per phase**, ambient
  temperature, and **top-oil temperature if the DT has a sensor**. No sensor is invented; "not
  available" is a valid and recorded state.
- Outage/rostering log and the utility's own event record for the site.
- A draft opt-in register and endpoint inventory may be collected for Gate 1 planning, but no relay
  output is wired to a load.
- The control path is **physically absent or locked out**: relay outputs disconnected, controller
  output disabled, and the lock-out photographed and recorded. "Software disabled" is not enough.
- The validation period, the data-quality thresholds, and the review attendees are agreed in
  writing before the period starts.

### Data needed

| Data | Granularity / period | Source | If missing |
|---|---|---|---|
| DT P, Q, V per phase | 15 min, whole gate | DISCOM meter / RTU | Gate cannot start; a single-phase aggregate is not a substitute for per-phase validation |
| Ambient temperature | 15 min or hourly, whole gate | Site sensor or a disclosed weather source | Use the utility's own or a disclosed reanalysis source; label it, do not call it a station measurement |
| Top-oil temperature | 15 min, whole gate | Site sensor, if fitted | Record "not available"; thermal validation becomes directional, not residual-based |
| DT asset profile | Once | Nameplate, procurement record, maintenance log | Use the best available record and flag every assumed parameter |
| Outage / rostering log | Event level | DISCOM | Gate 0 can run, but outage-related conclusions are marked incomplete |
| Opt-in register / endpoint inventory | Once, then updates | DISCOM / field survey | Needed for Gate 1, not for Gate 0 control (there is none) |

The weather source used by the simulator is real Open-Meteo/ERA5 reanalysis for Lucknow, not station
data; that distinction carries into the pilot report.

### What is measured

- **Data quality:** completeness of the 15-min series, timestamp alignment, missing bursts, phase
  imbalance, meter resets, and the fraction of intervals with a usable top-oil reading.
- **Forecast:** P50 error and P10–P90 coverage against realised DT kVA, using the definitions in
  [`metrics.md`](metrics.md). The existing synthetic validation in
  [`validation/forecast.md`](validation/forecast.md) is **prior evidence, not field validation**.
- **Thermal twin:** predicted vs measured top-oil (if available), hot-spot is model-only unless the
  utility has a sensor, headroom, and the timing of the predicted peak.
- **Events:** whether the data shows the evening ramp, the outage/restoration pattern, and the
  loading band the utility sees.
- **Process:** zero control actions; zero write access to any endpoint; every data access logged.

### Evidence required to proceed

A Gate 0 report, reviewed by the team **and** the DISCOM data owner, containing:

- the validation period and the data-quality result, with a completeness threshold agreed before the
  gate (proposal: at least 95 % of 15-min intervals usable);
- forecast calibration on a held-out period, with the 80 % interval coverage reported against its
  nominal level (proposal: within ±10 percentage points), plus P50 error and a plot of the worst
  week;
- thermal validation: if top-oil is available, residuals with no systematic bias and the observed
  peak timing reproduced; if not, an explicit statement that thermal validation is directional only;
- a data-quality and missing-data log, including every interval excluded and why;
- a signed statement that the control path was absent or locked out for the whole period;
- the Gate 1 design, consent pack, endpoint list and cap configuration, approved in principle by the
  DISCOM;
- a data-sharing compliance check: no data used outside the agreed purpose.

The team must be able to explain the thermal model, forecaster and dispatcher from first principles
before Gate 1; Gate 0 is where that explanation is tested against real data.

### Stop / kill criteria

- The data-sharing agreement is breached, or the DISCOM withdraws access.
- The read-only tap is unsafe, or any write path is discovered.
- Data quality is too poor to validate the model (for example, missing intervals, unexplained meter
  resets, or a timestamp drift that cannot be corrected) after a reasonable repair attempt.
- The model diverges systematically and the team cannot explain why; a model that is "close on
  average" but wrong at the peak is a stop, not a pass.
- Any attempt to control a load during Gate 0.
- A safety concern at the site.

### Roles

| Role | Responsibility in Gate 0 |
|---|---|
| DISCOM | Data owner and approver; provides meter/asset/outage data; reviews the report; confirms the control path is locked out |
| Software / integrator (DT Guardian team) | Installs the read-only data path, runs the analysis, writes the report, fixes data-quality defects |
| SHG / cooperative | Site liaison and local access; no control role |
| Independent reviewer (proposal) | Reads the validation report before Gate 1; can be the DISCOM's own engineer |

### Duration (proposal)

**4–6 weeks of clean data**, plus setup. This is a proposal, not a schedule commitment. A site with
no top-oil sensor may need a longer period to establish a directional thermal check.

## Gate 1 — managed loads

**Goal:** test whether the controller can reduce peak/thermal stress by controlling **only
opted-in circuits and approved direct loads**, inside the tier caps, with a human in the loop, and
with a rollback that works. The pilot does not attempt islanding or battery resilience.

### Entry criteria

- Gate 0 exited with a signed report and DISCOM acceptance.
- DISCOM approval for anything connected **downstream of the meter**, plus the installation and test
  certificate for every relay/contactor and EVSE controller.
- A signed, informed, revocable consent record for every opt-in circuit, plus written consent from
  the owner of every direct endpoint (yard, utility); an opt-out procedure tested end to end.
- Cyber/IT approval for the controller, comms and remote update path.
- A human-in-the-loop console and written procedure: the operator can approve, hold, reject, pause
  and restore; the procedure names who may do each.
- Caps configured and verified against [`technical-contract.md`](technical-contract.md) and
  [`safety.md`](safety.md); the cap counters are visible to the operator and the DISCOM.
- Rollback tested at least once before the first live event, with the endpoint acknowledgement
  recorded.
- A baseline and measurement method agreed **before** the first event; the method must say that
  `verified_flex_kwh` is a proxy, not a settlement quantity.
- Incident reporting, a weekly review, and a named DISCOM contact; pilot insurance/liability
  confirmed in writing (proposal — no policy exists today).
- The site has a defined no-control fallback and a documented way to revert to it.

### Data and approvals needed

| Item | Needed for Gate 1 | Status |
|---|---|---|
| Endpoint telemetry and cap counters | Every controlled circuit, every step | Must be tested before the first event |
| Consent register | Every opt-in circuit, linked to endpoint ID | Must be signed and revocable before the first event |
| Baseline and actual series | The agreed proxy method and the raw data | Method agreed before the first event; data retained |
| Meter/DT data | The Gate 0 feed, kept current | Data-sharing agreement must still be in force |
| Incident and action logs | Every event, exported weekly | Log format and retention agreed before start |
| DISCOM downstream-of-meter approval | Relays, contactors, EVSE controllers | Signed before installation |
| Cyber/IT approval | Controller, comms, remote update | Signed before the first event |
| Insurance / liability confirmation | The pilot scope | Confirmed in writing before the first event (proposal) |

### Scope and control boundary

- **Allowed:** direct EVSE/e-rickshaw yard and pumps; T2 opt-in circuits (household AC/cooler,
  similar); behavioural requests to everyone else, not counted as control. A direct endpoint is in
  scope only with the owner's written consent, so the gate still controls only consented endpoints.
- **Never:** T0 critical service; T1 in normal mode; any non-consenting load; any load without a
  physically controllable endpoint; protection equipment; the BESS (Gate 2 only).
- **Caps:** T2 ≤ 30 min continuous and ≤ 90 min/day per circuit; T1 emergency ≤ 15 min continuous
  and only under the emergency rule; T3 shifted freely with departure energy and pump daily hours met
  when physically feasible. Full-circuit AC curtailment is at most two consecutive steps and six per
  local day ([`safety.md`](safety.md)).
- **The pilot does not exercise the T1 emergency allowance.** A T1 control event is a stop, even
  though the technical contract permits a short emergency interruption outside the pilot.
- **Human in the loop:** the pilot starts with **operator approval for every dispatch event**. A
  bounded auto-approve envelope is not part of the initial gate; it can be proposed later only
  through change control and explicit DISCOM approval.
- The controller may not silently widen its own envelope. If the optimiser cannot keep the DT inside
  its thermal envelope with the available flexibility, it must raise the `INSUFFICIENT_FLEX`
  escalation rather than shed a protected load.

### What the operator can do

| Action | Allowed? | Notes |
|---|---|---|
| Approve a proposed plan | Yes | Records the approval and the why-record |
| Hold or reject a plan | Yes | The previous safe plan stays in force; reason logged |
| Pause all control and restore | Yes | Stop-the-line; no approval needed |
| Adjust a cap within the approved limits | Yes, if the DISCOM has pre-approved the range | Cannot raise T2/T1 caps or touch T0 |
| Change thermal limits, tier rules, or consent | No | Requires change control and DISCOM approval |
| Control a non-consenting or unidentified endpoint | No | Endpoint must be on the register |
| Operate protection or the BESS | No | DISCOM / Resilience owner only |

### Rollback

- A single **restore-all** action returns every controlled circuit to its supplied state and confirms
  each endpoint acknowledgement.
- If an endpoint does not acknowledge, it is treated as uncontrollable with worst-case (full)
  consumption, per [`technical-contract.md`](technical-contract.md); it is not assumed to be off.
- Rollback is exercised before the first event and at least monthly; the result is recorded.
- If the controller or uplink is lost, local rules keep running and the endpoint is designed to fail
  to the supplied state; the DISCOM is notified.
- The pilot can always revert to the Gate 0 no-control baseline without re-installing hardware.

### Logging and incident reporting

Logged per event: the proposed plan, the operator decision, every action and why-record, the consent
state, the cap counters before and after, endpoint acknowledgement, realised effect, and any
escalation. Logs are exported weekly to the DISCOM and retained under the data-sharing agreement.

Incident reporting:

- **S1 safety/security** (shock, smoke, backfeed, unauthorised control, data breach): immediate stop,
  immediate notification to the DISCOM control room, written report within 24 hours (proposal).
- **S2 control-integrity** (cap breach, non-consenting/T0/T1 control, failed restore): stop the
  affected control, notify the DISCOM the same day, report within 48 hours (proposal).
- **S3 endpoint/telemetry fault:** log, replace/repair, include in the weekly report.
- **S4 complaint/comfort:** log, respond, include in the monthly review; a pattern of complaints is
  a gate review item.

### Metrics that must be met

- **Safety:** zero T0/T1 control events; zero cap breaches; zero unconsented actions.
- **Control integrity:** zero control-integrity incidents over the exit period; every action logged
  and approved.
- **Curtailment:** `max_consecutive_interruption_min` and the per-circuit daily counters inside the
  caps on every operating day.
- **Flexibility:** `verified_flex_kwh`, `verified_flex_mean_kw`, `peak_kva` — reported as a proxy,
  with the baseline and actual series shown.
- **Service quality:** `ev_completion_pct`, `ev_unmet_kwh`, `pump_shortfall_h`, and any missed
  departure within the agreed tolerance.
- **Forecast/thermal:** `forecast_coverage_pct`, `minutes_over_normal_criterion_min`,
  `insufficient_flex_events_n`.
- **Customer:** opt-outs, complaints, and any request to stop; reported, not hidden.

### Exit criteria

A Gate 1 exit report, signed by the team and the DISCOM, showing:

- **8 consecutive weeks** (proposal; the DISCOM may require longer) with **zero control-integrity
  incidents** and no T0/T1 control;
- every controlled circuit inside its cap on every operating day, with the counters to prove it;
- EV departure energy and pump daily hours met within the agreed tolerance, or the misses explicitly
  reported and explained;
- verified flexibility **reproducible in direction and approximate magnitude** across repeated
  events, using the proxy and the same baseline method — not a single good event;
- rollback exercised successfully, including at least one loss of comms (injected or actual);
- all S1/S2 incidents closed, with corrective actions verified;
- customer complaints and opt-outs below a threshold agreed before the gate (proposal), with a
  documented response;
- a Gate 2 readiness review, or a decision not to proceed to Resilience.

### Stop / kill criteria

- Any control of a T0 or T1 load, any cap breach, or any unconsented load.
- A safety event, a backfeed, or a data breach.
- Repeated control-integrity failures after corrective action, or evidence that the logs cannot be
  trusted.
- The DISCOM withdraws approval, or the site's protection/consent basis changes.
- The flexibility result is not reproducible and the team cannot explain why.
- Any attempt to widen the envelope without change control.

### Roles

| Role | Responsibility in Gate 1 |
|---|---|
| DISCOM | Approves control and caps; operates/reviews the human-in-the-loop; owns protection and network switching; receives reports |
| SHG / cooperative | Runs the field operation, first-line maintenance, customer liaison; executes restore/repair |
| EV-yard operator | Provides the controllable chargers and the departure schedule; reports faults |
| Household / shop | Consents (or opts out); reports problems; never has a non-consented circuit controlled |
| Software / integrator | Runs the controller, logs, forecasts and reports; fixes software defects; does not operate protection |
| Independent reviewer (proposal) | Reviews the incident log and the exit evidence before Gate 2 |

### Duration (proposal)

**8–12 weeks** of operation after commissioning, plus the baseline period. This is a proposal, not a
commitment; the DISCOM's approval and the summer/load season determine the real window.

## Gate 2 — resilience

**Goal:** test whether a BESS on an approved critical bus can island and serve T0 loads during a
supply gap, without backfeed, with protection coordination and a tested failure response. Gate 2 is
an electrical-safety gate first and a performance gate second.

### Entry criteria

- Gate 1 exited, **or** a separate approval with an independent Resilience owner and an equivalent
  safety case (team decision).
- An **approved electrical design** — single-line, critical-bus definition, isolation/transfer,
  protection, earthing, labelling and backfeed prevention. The #50 electrical design is not present
  in this branch; Gate 2 cannot start without an approved design.
- **Protection coordination** study and settings signed by the DISCOM; the island's protection must
  not miscoordinate with the network.
- **Utility approval** for the island, the transfer and the reconnection; a named DISCOM operations
  contact and a switching procedure.
- **Electrical safety sign-off** from the approved designer and the authority having jurisdiction for
  the installation; BESS and PCS certified for the application; fire-safety design, audit and
  emergency response agreed; fire suppression and thermal management verified.
- Isolation/transfer switch installed, tested and labelled; backfeed prevention proven by test, not
  by assertion.
- Critical bus defined and limited to the approved T0 loads (for DT-REF: clinic and telecom tower);
  no whole-DT backup and no export.
- Trained operators for the transfer, the failure drill and the reconnection; a written drill plan.
- Insurance, an O&M contract with the BESS/PCS provider, and a spares/replacement plan (proposal —
  none exists today).
- A monthly test schedule and a failure-drill schedule agreed before energisation.

### Data and approvals needed

| Item | Needed for Gate 2 | Status |
|---|---|---|
| BESS/PCS telemetry and alarms | SoC, power, temperature, protection trips | Available before energisation |
| Protection settings and coordination study | Signed settings, trip times, test record | Approved by the DISCOM before energisation |
| Critical-bus load data | The approved T0 load list and its demand | Frozen before the first island test |
| Outage/test log | Every transfer, test and drill | Retained for the gate report |
| Approved electrical design and single-line | The whole installation | Approved before any purchase or installation |
| Utility island/transfer approval | The island and the reconnection | Signed before energisation |
| Electrical and fire-safety sign-off | The installation and the BESS | Signed before energisation |
| Insurance and O&M contract | The asset and the response | In force before energisation (proposal) |

### Scope and control boundary

- The BESS sits on the **critical bus** behind an approved isolation/transfer point. It does not
  energise a dead utility network and does not export.
- On supply loss, the plant serves the critical bus automatically; **network control is void during
  the island** ([`safety.md`](safety.md)). The controller does not dispatch the network while
  islanded.
- On supply return, reconnection follows the approved switching procedure; the controller does not
  auto-reconnect outside it.
- The BESS serves only the critical demand; it does not charge and discharge together, and it does
  not discharge more than the critical demand.
- Under the `critical_bus` topology the BESS **does not materially shave the DT peak**; it serves
  only the critical-bus demand. That is a property of the topology, not a pilot failure. A `lv_busbar` topology is a separate team decision with its own
  protection and value case.

### Tests required

| Test | What it proves | When |
|---|---|---|
| Pre-energisation inspection | Installation matches the approved design; labels, earthing, isolation, fire safety | Before first energisation |
| Functional transfer test | The critical bus transfers to the BESS and back without backfeed | Before first live outage, then monthly |
| Monthly island test | The BESS carries the critical bus for the agreed duration; alarms and SoC behave | Monthly |
| Failure drill | PCS failure, battery depletion, failed transfer, loss of comms, protection trip — the response is safe and documented | At least once before Gate 2 exit, then at least annually (proposal) |
| Protection coordination verification | Settings and trip times match the study | Before energisation and after any setting change |

The monthly test is a condition of operation, not an optional demonstration. A missed monthly test
is a gate finding.

### Metrics that must be met

- **Safety:** zero unplanned backfeeds; zero protection misoperations; zero fire/safety events.
- **Transfer:** every planned transfer succeeds; every failure is logged, explained and corrected.
- **Reliability:** `critical_bus_availability_pct`, `essential_eens_kwh`,
  `essential_customer_min_lost` during test outages, compared with the no-BESS baseline.
- **Battery:** cycles, SoC limits respected, no operation outside the OEM's limits, alarms cleared
  or explained.
- **Process:** monthly tests and the drill completed and signed; operators trained; labels and
  switching procedure current.

### Exit criteria

A Gate 2 exit report, signed by the team, the DISCOM and the Resilience asset owner, showing:

- at least **3 consecutive monthly tests** and **one failure drill** passed (proposal);
- zero safety events, zero unplanned backfeed, protection settings verified by the DISCOM;
- critical-bus reliability during test outages better than the no-BESS baseline, with the comparison
  and its limits stated;
- all alarms and drill findings closed;
- O&M handover complete, including the monthly test and drill schedule;
- a decision on continued operation, expansion, or stop.

### Stop / kill criteria

- Any backfeed, shock, fire, or protection miscoordination.
- A failed transfer that cannot be explained and corrected.
- Battery/PCS operation outside OEM limits, or a fire-safety finding that cannot be closed.
- The DISCOM withdraws the island approval, or the protection settings cannot be verified.
- The O&M/insurance basis cannot be maintained.
- Any attempt to operate the island without the approved switching procedure.

### Roles

| Role | Responsibility in Gate 2 |
|---|---|
| DISCOM | Approves the island, protection settings and switching procedure; witnesses tests; owns network protection |
| Resilience asset owner / ESCO | Owns and maintains the BESS/PCS/isolation; holds insurance; contracts the OEM |
| BESS/PCS OEM | Provides the certified equipment, settings, maintenance and spares |
| SHG / cooperative | First-line visual checks and site access; does not operate protection |
| Software / integrator | Integrates the controller with the plant; logs the island state; does not operate the protection |
| Fire/safety authority (as applicable) | Reviews the fire-safety design and the emergency response |
| Independent electrical reviewer (proposal) | Reviews the design, protection study and test records before energisation |

### Duration (proposal)

**3–6 months** after Gate 1, including commissioning, three monthly tests and one drill. This is a
proposal. The electrical design and utility approvals set the real start date, and the team should
not announce a date before they exist.

## Cross-gate rules

- **Gate reviews are signed.** Each gate exits with a short report, a list of open actions, and
  signatures from the team and the DISCOM (and the Resilience owner for Gate 2). An unsigned gate is
  not passed.
- **No gate is a commitment.** The team can stop after any gate and still have a useful result:
  Gate 0 validates the model, Gate 1 tests managed flexibility, Gate 2 tests resilience.
- **A stop is a result.** A failed gate produces a written finding, not a quiet restart. The finding
  goes into the next gate's entry criteria.
- **Consent can be withdrawn at any time.** Opt-out restores the circuit and removes it from control;
  the audit record stays.
- **Data minimisation.** Collect only what the gate needs; retain only as long as the agreement says;
  the resident can see their own control history.
- **No silent control.** Every action has a why-record and an operator decision (Gate 1) or a
  switching procedure (Gate 2).
- **Claims.** A gate report may say "in this pilot, on this DT, over this period". It may not say
  "field-proven", "utility-approved product", or "saves X" without the measurement and the baseline
  in the same report.
- **Durations are proposals.** They are written as ranges so no one mistakes them for a schedule.
  The DISCOM's approval calendar, the load season and the electrical design will move them.

## One-page summary for the deck (#83)

The table is deliberately short enough to lift into a slide. It says what each gate proves, what it
controls, what must be true before it starts, what must be true before it exits, when to stop, and
how long the team currently proposes.

| Gate | Goal | Control scope | Entry evidence | Exit evidence | Stop / kill | Duration (proposal) |
|---|---|---|---|---|---|---|
| **0 — shadow** | Validate forecast and thermal twin on the utility's own DT data, with no control | None. Read-only 15-min P/Q/V, ambient, top-oil if available; relay outputs physically locked out | Data-sharing agreement; real DT in the watch/overload band; read-only instrumentation; locked-out control path; agreed validation period | Validation report on held-out utility data; data completeness and forecast coverage thresholds met; thermal residuals unbiased or explicitly directional; zero control actions; DISCOM sign-off | Data breach; unsafe tap; unusable data; unexplained model divergence; any control attempt | 4–6 weeks clean data |
| **1 — managed loads** | Prove capped, consented, human-in-the-loop flexibility with a working rollback | Direct EVSE/pumps and T2 opt-in circuits only; T0/T1 never; behavioural requests not counted | Gate 0 signed; DISCOM downstream-of-meter approval; signed consent; cyber approval; tested caps and rollback; baseline method agreed | 8 consecutive weeks (proposal) with zero control-integrity incidents; caps held every day; no T0/T1 control; EV/pump obligations met; flexibility reproducible (proxy); incidents closed; DISCOM sign-off | T0/T1 or unconsented control; cap breach; safety/data breach; repeated integrity failure; utility withdrawal | 8–12 weeks operation |
| **2 — resilience** | Prove a safe critical-bus island on the BESS, with protection coordination and a tested failure response | BESS/PCS on the approved critical bus; no export, no whole-DT backup; network control void while islanded | Gate 1 signed (or separate approval); approved electrical design; protection coordination; utility approval; electrical/fire-safety sign-off; trained operators; insurance and O&M contract | 3 consecutive monthly tests (proposal) + one failure drill; zero backfeed/safety events; protection verified; critical-bus reliability better than no-BESS baseline; handover complete | Any backfeed, fire, shock or protection miscoordination; unexplained failed transfer; approval withdrawn | 3–6 months after Gate 1 |

Accountable by gate: Gate 0 — DISCOM data owner + integrator; Gate 1 — DISCOM operations + SHG
operator + integrator; Gate 2 — DISCOM + Resilience asset owner + approved electrical designer. No
named organisation has agreed to any of these roles.

## Open questions / team decisions

1. **Which real DT and which DISCOM?** No site or partner is selected. The candidate types in
   the business-pilot notes are not agreements.
2. **Who signs the data-sharing agreement, and for how long?** Gate 0 cannot start without it.
3. **Who is the human in the loop — a DISCOM operator, the SHG operator, or both?** The pilot
   procedure needs one accountable approver, not a committee.
4. **Is any bounded auto-approve allowed in Gate 1, or is every event manually approved?** The
   proposal starts manual; any automation needs change control.
5. **What baseline and verifier make `verified_flex_kwh` usable for a payment?** The metric is a proxy
   today; a settlement method must be agreed before Gate 1 exit.
6. **What is the resident/EV-yard compensation, if any?** No payment, credit, or tariff treatment is
   agreed ([`economics.md`](economics.md)).
7. **Who owns the Resilience asset, and who carries insurance and fire-safety liability?**
8. **Can Gate 2 run in parallel with Gate 1 for an independently owned Resilience asset?** The
   default is sequential.
9. **What is the cyber-approval path and who can approve a firmware update during a gate?**
10. **What is the stop authority's exact scope?** Can the SHG operator stop a DISCOM-requested event
    without a DISCOM counter-signature? The proposal says yes.
11. **Which season?** A summer gate stresses the design-hot thermal case; a monsoon gate tests
    outages but not the design-hot thermal case. The team should state the season in the gate report.
12. **What counts as a pass on customer complaints?** A threshold must be agreed before Gate 1, not
    after.

## Related documents

- [`economics.md`](economics.md) — ownership, Core vs Resilience funding, resident cost, O&M.
- [`technical-contract.md`](technical-contract.md) — tiers, caps, fail-safe, economic boundary.
- [`safety.md`](safety.md) — dispatcher limits, curtailment counters, BESS island behaviour.
- [`metrics.md`](metrics.md) — every metric named above, including the verified-flexibility proxy.
- [`architecture.md`](architecture.md) — offline-first loop and what "no cloud in the control
  decision" means.
- [`neighbourhood.md`](neighbourhood.md) — DT-REF, the simulated reference neighbourhood.
- [`validation/forecast.md`](validation/forecast.md) — synthetic forecast validation (not field
  validation).
- [`thermal-method.md`](thermal-method.md) — thermal model, asset profiles and validation tests.
- [`economics-inputs.md`](economics-inputs.md) — cost evidence behind the O&M and Resilience lines.
- [`assumptions.md`](assumptions.md) — generated register table for every leaf named here.
