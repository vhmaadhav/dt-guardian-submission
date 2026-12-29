# Dispatcher safety and limits

All control is local. T0/T1, behavioural, non-consenting and offline endpoints
never become decision variables. Endpoint loss adds rated consumption to the
planning base (EVs only while present). Uplink loss does not stop local planning.

Every action is a per-step setpoint/relay decision. The runner reissues it, checks
its control contract and logs its explanation and realised effect. Pumps meet
remaining daily minutes in their allowed window. EV midday and overnight windows
share one departure requirement; BAU still charges on evening arrival. Missing
energy is explicit high-penalty slack and is escalated, never silently called met.

AC curtailment is full-circuit, at most two consecutive steps and six per local
day including elapsed counters. Seven-day realised burden, with zero-burden
circuits included, penalises additional burden above the tier median. This is a
soft fairness objective, not a guarantee of equal outcomes.

Heat-resilience mode (#97) is default-off and manual/file-driven (no cloud, no IMD
API). On a heat-alert step it only shrinks the planning envelope and protects
loads; it never expands control. The thermal headroom is multiplied by
`heat_resilience.headroom_factor` (at most 1.0, default 0.9), the critical-bus
reserve target is raised by `heat_resilience.bess_reserve_extra` (clipped to the
battery limits; no energy is invented), and opt-in cooling circuits flagged
`vulnerable` (the low-income households) are removed from the decision set in the
optimiser, the reissued-plan filter and the greedy fallback. T0 loads — clinic,
telecom and any cooling centre on the critical bus — are never targeted by
actions; the cooling centre exists only on alert days and is served from the
critical bus. Every action taken on an alert step carries a `heat alert:` why
prefix, and the runner logs a HEAT_ALERT event per alert day. With no `heat_alert`
input the dispatch path is unchanged. This is a dispatch margin for forecast
error, not a health intervention; no mortality or health outcome is claimed or
modelled.

The transformer constraint converts forecast **net kVA** to net kW with the
scripted P/Q/PV ratio. Controlled BAU is removed before adding decision variables;
PV is not subtracted twice. This PF approximation and idealised asset/PV profiles
need team approval and field validation. The full planned P/Q magnitude is checked
with the unchanged thermal model. At most three solves tighten offending or
highest-loaded steps by 5%. Remaining violations are accepted only with an explicit
INSUFFICIENT_FLEX escalation; the controller cannot guarantee thermal safety when
uncontrollable demand exceeds capacity. The default ageing objective
(`dispatch.ageing.mode = economic`) prices each step as replacement cost / design life
times relative ageing V at the steady-state hot spot, with V from a convex piecewise-linear
fit; it is **not** a fitted physical ageing curve. The earlier hinge proxy (0.8/0.9/1.0 of
headroom with incremental slopes 1/3/8, `dispatch.weights.ageing`) remains available as a
comparison mode. Actual ageing is evaluated with the thermal twin.

On timeout, unavailable/infeasible solver, the greedy fallback defers EVs with
most deadline slack, shifts pumps with remaining window, then curtails the
least-burden eligible AC within limits. If this heuristic fails internally, the
last safe actions are filtered against current endpoint status and AC counters,
and direct loads receive a conservative aggregate 0.9 pu cap. In this degraded
mode deadlines may be missed; explanations do not promise success. Any predicted
excess is escalated. Both fallback levels log OPTIMISER_FALLBACK.

The battery sits on the critical bus, never exports, never discharges more than
critical demand, and cannot charge and discharge together. SoC dynamics include
both efficiencies. Risk/interval-width reserve is bounded by configured SoC limits.
A depleted battery may remain below the reserve target until recharged; the reserve
constraint never invents stored energy. During an outage the plant serves the bus
automatically and voids network control. This is a simulator, not certified protection.

Team decisions: midday dwell share 0.4 and 12:30–15:30 window; objective weights and
units in config; PF approximation; ageing hinge segments; perfect asset/PV profiles;
soft unmet-energy tradeoff; fallback cap interpretation. All remain PROPOSED.

Review corrections: EV energy delivery is capped at `ev_yard.battery_usable_kwh`
across both presence windows. A larger requested need remains unmet and is reported,
not reduced to make completion look better. Completion excludes boundary/gap-truncated
sessions and reports their counts and energies separately. The runner emits
INSUFFICIENT_FLEX for realised headroom excess even when the forecast was optimistic.
Objective time conversions are named `dispatch.weights.step_hours` and
`step_minutes`; they must match the physical 15-minute grid. Fairness cost is
weight [INR/min²] × positive excess rolling burden [min] × curtailed step [min].

Generate timing, fallback and escalation evidence with
`.venv/bin/python scripts/audit_dispatch.py --workers 1`. Optional scenario names
limit the audit; outputs include per-scenario manifests and `audit.json`. Plan
percentiles exclude outage/no-solve steps and include verification time. Do not run
this workload concurrently with timing-sensitive tests. The overload/20%-participation
regression uses all three design days and a 0.1 s solver budget to exercise fail-safe
behaviour; production scenarios retain their configured solve budget.

## Break-it evidence

The automated break-it suite under `tests/breakit/` pushes one failure family at a time past its
design point and asserts the behaviour this page and the technical contract require: normal
control inside the criterion, an explicit `INSUFFICIENT_FLEX` escalation, or a logged
`OPTIMISER_FALLBACK` / `hold_last` plan. The generated table is
[docs/validation/break_it.md](validation/break_it.md) (`make breakit`; never hand-written) and is
**SYNTHETIC**. Each row carries the clause it tests; a failed expectation fails the generator and
the test suite.

Covered families: thermal extremes (40, 44 and 48 °C design days, the last physically beyond the
normal criterion), demand and forecast shocks (all 20 e-rickshaws present at full need, an 8 °C
too-cool ambient forecast, a household_scale 1.5 overload with 20 % opt-in, all endpoints offline or
non-consenting), optimiser failures (runner-injected timeout every step, a 1 µs HiGHS budget,
infeasible 100 kWh EV requests, greedy failure), and battery limits (no battery, SoC at and near
`soc_min` during an outage, an impossible reserve).

Uncovered gaps, stated plainly:

- The runner exposes ambient-forecast error but no PV-forecast error knob, so the bad-forecast
  case stresses `ambient_forecast.bias_c` only. A wrong PV signal is not wired through
  `run_scenario`.
- Verification uses the forecast ambient. The report re-checks the same planned profile against
  the actual ambient as evidence, but the control loop has no actual-ambient feedback within one
  planning step. A bad ambient forecast can still under-protect; the observed case stayed inside
  the criterion, which is not a guarantee.
- Cases are one design day or one planning step, not Monte Carlo realisations. A pass is not a
  probability of failure.
- The battery is a simulator: no protection relay, PCS dynamics or thermal runaway. The outage
  cases verify the SoC and critical-bus rules only.
- T1 emergency curtailment (`EMERGENCY_LIMITS`, ≤ 15 min continuous) is not exercised. The suite
  asserts that normal-mode plans never target T0/T1.
- `ev_yard.arrival_window` and `ev_yard.departure_window` are documented config leaves but the
  generator does not read them; the EV surge means 20/20 vehicles present with unmet need at the
  peak, not a literal simultaneous arrival.
- The fail-safe boundary is a deterministic node budget, `dispatch.solver_mip_max_nodes` (1000 HiGHS
  nodes; M1, 2026-11-06). A solve that exhausts it falls back to `fallback_greedy` with a
  node-budget reason. The wall-clock limit `dispatch.solver_timeout_s` (120 s, was 5 s) is only a
  safety net against a stalled solve; its fallback reason says "wall-clock". The 5 s wall-clock
  boundary this bullet used to describe made outcomes depend on hardware and concurrent load. The
  break-it planning cases still use a 30 s wall-clock limit in the test environment, and
  `solver_timeout` forces the fallback with a 1e-6 s limit.
- Solver runtime grows with the number of binary opt-in circuits. A 20 % opt-in variant of the EV
  surge case hit the old 5 s wall-clock limit and returned `fallback_greedy` with a valid, logged
  plan. That run predates the node budget and has not been repeated under it. The committed case
  uses 10 % opt-in so it exercises normal planning; the timeout path is covered by the dedicated
  optimiser-failure cases.
