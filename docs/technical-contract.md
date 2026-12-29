# DT Guardian — Technical Contract (Sprint 1 deliverable)

Status: PROPOSED

Issue #10.
All TBD cells from the earlier draft are resolved below. Tags `verify #16` and `verify #17` mark values not yet checked against a source.

| Item | Decision |
|---|---|
| Proposition | Offline-first edge controller converting a DT's thermal headroom into safe, fair, verifiable neighbourhood flexibility. |
| What it controls | EVSE / e-rickshaw charging yards, pumps, common/community loads, opted-in controllable circuits, optional BESS on a critical bus |
| What it does NOT control | Whole household services without an installed controllable endpoint; utility protection equipment; anything without consent |
| Inputs in prototype | Synthetic: DT P/Q (kVA), V, ambient temp, renewable/supply profile, load-class profiles, EV requests, outage events. Optional real: KPR campus meter export |
| Inputs required in a real pilot | DT-level 15-min P, Q, V per phase, plus top-oil temperature if available; ambient temperature; endpoint telemetry from controlled loads; DISCOM outage/rostering schedule. Revisit after webinar #19. |
| Transformer model + standard/version | IEC 60076-7:2018-style; cross-check IEEE C57.91-2025. Exact equations: IEC 60076-7 difference-equation method, see docs/thermal-method.md (#16). |
| Thermal operating criterion | Asset-specific, not a universal limit. Asset profile: ONAN distribution transformer, IEC 60076-7 loading limits (verify #16). **Normal cyclic loading:** hot-spot ≤ 120 °C, top-oil ≤ 105 °C, current ≤ 1.5 pu. **Long-time emergency** (only to protect T0/T1; logged and escalated): hot-spot ≤ 140 °C, top-oil ≤ 115 °C, current ≤ 1.8 pu. **Ageing budget:** rolling 24 h mean relative ageing ≤ 1.0 (verify #16). All limits are configurable per asset profile. No universal 140 °C. |
| Forecast target | DT kVA, 15-min, next 24 h, P50 + P90 |
| Uncertainty method | Quantile GBM + conformal calibration |
| Dispatch interval / horizon | 15 min / 24 h rolling (96 steps); re-plan every 15 min |
| Load priority tiers | T0 critical service · T1 livelihood · T2 comfort · T3 time-flexible (tiers on loads, not people) |
| Safety constraints | `S_t ≤ S_thermally_safe,t`; SoC limits; EV departure-energy deadlines; pump windows; curtailment limits per tier (below) |
| Max curtailment | **T0:** never curtailed by DT Guardian. **T1:** not curtailed in normal mode; emergency only, ≤ 15 min continuous. **T2 opt-in circuits:** ≤ 30 min continuous and ≤ 90 min/day each. **T3:** shifted freely; EV departure energy and pump daily run-hours must be met when physically feasible. Behavioural requests are not counted as control. |
| Fail-safe behaviour | **Comms loss:** DISCOM uplink lost → keep running on local rules and buffer reports. Endpoint link lost → treat endpoint as uncontrollable and assume worst-case (full) consumption. **Optimiser fail/timeout (5 s):** greedy priority heuristic; if that fails, hold last safe plan and apply fixed conservative cap of 0.9 pu to direct loads. All fallbacks are logged. **Insufficient flexibility:** escalation event "cannot keep DT inside envelope with available flexibility — reinforcement required". |
| Battery topology | Protected transfer/isolation → critical bus → BESS + grid-forming PCS (simulated only) |
| Primary baseline | No control; plus fixed-kVA threshold as main competitor |
| Primary success metric | Essential unserved energy / customer-minutes vs baseline; secondary loss-of-life proxy |
| Economic boundary | Core vs Resilience separate; deferral value only below augmentation threshold |
| Signature scenario | UP e-rickshaw charging shifted into 9 am–4 pm solar window |
