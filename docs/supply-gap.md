# Renewable supply gap at DT level

Status: PROPOSED

Issue #9. Parameters: [`config/assumptions.yaml`](../config/assumptions.yaml), see [`docs/assumptions.md`](assumptions.md).
Tags: the tariff values are tier A (UPERC order) or tier C (press) as marked in [`config/assumptions.yaml`](../config/assumptions.yaml);
`TBD` marks values not given.

## Decision

A "supply gap" at the DT is detected from three signals together:

1. **Upstream supply availability.** DISCOM rostering and upstream outage events, from the outage generator (#24). Binary (available or not), or a kVA cap.
2. **Grid time-of-day (ToD) signal.** The UPERC FY2025-26 order (22 Nov 2025) sets the ToD for LMV-6 and HV-2
   (p.513). It is applied to the LMV-1 urban top energy slab, 6.50 INR/kWh (p.501), as the marginal base. The ToD is a
   proxy for the grid's cost pattern, not a measured renewable share:
   - Summer (April to September): 05:00 to 10:00 at -15 %; 19:00 to 03:00 at +15 %, wrapping past midnight. Other hours 0 %.
   - Winter (October to March): 17:00 to 23:00 at +15 %; 23:00 to 05:00 at -15 %. Other hours 0 %.
   - UP's own summer peak window (19:00 to 03:00, +15 %) matches the evening ramp in this document from 19:00 to 24:00
     and extends it 3 h into the night. It is a close match, not identical to the 18:00 to 24:00 ramp.
   - The grid ToD has **no midday discount**. It is an evening price signal. The midday incentive comes only from the EV
     rate below.
   - EV public charging (LMV-11 LT, 7.70 INR/kWh, p.520) has no time-of-day rate in the order. The 20 % discount in
     09:00 to 16:00 is **press-reported** (News18 4 Jul 2026, India Today 5 Jul 2026, citing a UP government statement).
     It is not in the UPERC order, and no GoUP, UPPCL or UPERC notification was found. It is an illustrative tariff
     until an official notification is located (tier C).
3. **Local net load.** DT kVA after rooftop PV. Midday surplus, then an evening ramp as PV output drops.

The ToD signal is a proxy. It is not a measured renewable share of the grid. Do not present it as one.

## Definition at DT level

A supply gap is a period in which demand exceeds what can be met within the transformer's thermal headroom using renewable-rich supply (solar window plus local PV).

In practice this is:

- the **18:00 to 24:00 ramp** (evening demand after PV has fallen), and
- any **upstream outage event** from signal 1.

## How the dispatcher uses each signal

| Signal | Dispatcher use |
|---|---|
| ToD / renewable window | Price in the energy-cost term of the objective. The EV price (press-reported 20 % discount at 09:00 to 16:00) moves EV charging into the solar window. The grid ToD moves pumps and other grid-priced load into the summer 05:00 to 10:00 and winter 23:00 to 05:00 discounts, and away from the evening surcharge. |
| Thermal headroom (from the thermal twin) | Hard constraint: `S_t ≤ S_thermally_safe,t`. Not a price. |
| Upstream outage | Switches critical-bus and BESS mode (protected transfer point). |
| Local net load | Forecast input. Sets when midday surplus and evening ramp occur. |

## Metric

**Renewable-aligned energy** = kWh of flexible load moved into 09:00 to 16:00, plus local PV self-consumption.

Reported with the baseline (no control) and against the fixed-kVA threshold controller (#54).

## Mapping to Challenge 3

Challenge 3 wording: "keep power dependable when renewable supply falls below demand."

| Challenge phrase | DT-level meaning in this design |
|---|---|
| Renewable supply falls below demand | Supply-gap periods above: evening ramp (18:00 to 24:00) and upstream outage events. |
| Keep power dependable | Demand is kept inside the transformer's thermal envelope, and critical loads (T0) are never curtailed. |
| Flexible demand | T3 EV and pump load moved into the solar window, subject to departure energy and pump run-hours. |

## Open items

- Evening surcharge: retired. It was a placeholder and is replaced by the UPERC ToD (summer 19:00 to 03:00 at +15 %).
- EV solar-window discount (20 %, 09:00 to 16:00): press-reported only. Locate the GoUP, UPPCL or UPERC notification
  before using it as an input in any deck figure (see `docs/research/primary-extracts.md`, section 4).
- Grid ToD has no midday discount. A grid-side renewable signal would need a different source (for example a measured
  renewable share); it is not in the UPERC order.
- Real-pilot source for the upstream outage and rostering schedule: confirm with DISCOM at webinar #19 (see [`technical-contract.md`](technical-contract.md)).
