# Reference neighbourhood (DT-REF)

Status: PROPOSED

Issue #8. Every number here is mirrored in [`config/assumptions.yaml`](../config/assumptions.yaml) (see [`docs/assumptions.md`](assumptions.md)).
Tags: each value's evidence tier (A, A-derived, B, C or none) and source are in [`config/assumptions.yaml`](../config/assumptions.yaml) and summarised in [`docs/research/evidence-2026-10-21.md`](research/evidence-2026-10-21.md). Values with tier `none` have no validated source. `TBD` marks values not given.

## Purpose

One reference distribution transformer (DT) and the low-voltage neighbourhood it serves. It is the digital twin used by the scenario simulator (#22 to #25) and the LV network model (#47).

## Reference transformer: DT-REF

- 200 kVA, 11/0.433 kV, ONAN mineral oil, Dyn11, 3-phase 4-wire.
- Location archetype: peri-urban Uttar Pradesh (Lucknow climate).
- Three LV feeders:
  - **F1:** residential-heavy.
  - **F2:** mixed; shops and the e-rickshaw charging yard.
  - **F3:** residential, water pumps and the critical bus (clinic, telecom tower).
- Customers: 340 connections (315 households and 25 shops).

## Customers and loads

| Class | Count | Typical connected load | Notes | Tier | Control level |
|---|---|---|---|---|---|
| Low-income households | 195 | Fans, cooler, lights, fridge (some); about 0.4 to 0.6 kW diversified evening (placeholder 0.5 kW) | Temperature-sensitive cooling; air cooler in 19 % of households (BEE/CLASP 2024 Composite zone, #94) | T2 comfort (household) | Behavioural (DR request); 10% opt-in circuit (cooler) |
| Middle-income households | 90 | 1 split AC 1.5 kW + base 0.6 kW (placeholder, range 0.4 to 0.8) | Strongly temperature-sensitive; AC in about 37 % of these households so that AC reaches 14 % of all 315 households (BEE/CLASP 2024 Composite zone, #94) | T2 | 25% opt-in AC circuit, rest behavioural |
| Higher-use households | 30 | 2 ACs at 1.5 kW each (placeholder, range 1.0 to 2.0) + base 0.9 kW (placeholder, range 0.6 to 1.2) | Ratings are placeholders until calibration (#25); AC in about 37 % of these households, two units per AC household | T2 | 40% opt-in AC circuit, rest behavioural |
| Shops / small businesses | 25 | 0.5 to 1.5 kW (placeholder 1.0 kW); refrigeration in some | Open till about 22:00 | T1 livelihood | Behavioural only; refrigeration never curtailed |
| E-rickshaw charging yard | 1 yard, 20 vehicles | Charger 1.0 to 1.5 kW each (placeholder 1.25); battery 5 to 7 kWh usable (placeholder 6); daily need 4 to 6 kWh (placeholder 5) | Arrival 19:00 to 22:30, departure 06:00 to 08:00 (`verify #17`). Today: plug in on arrival | T3 time-flexible | Direct (yard EVSE controller) |
| Water pumps | 4 x 3.7 kW (5 HP) | Must run 4 h/day each, within 05:00 to 22:00 | Community water supply | T3 | Direct |
| Primary health clinic | 1 | 5 kW (cold chain, lights, equipment) | | T0 critical | On protected critical bus |
| Telecom tower | 1 | 3 kW | | T0 | On critical bus |
| Community / street lighting | 1 aggregate | 4 kW, dusk to dawn | | T1 | Not curtailed |

Tiers apply to loads and services, not to people.

Households: 315 (195 + 90 + 30). With 25 shops, that is 340 customer connections. The e-rickshaw yard, pumps, clinic, telecom tower and street lighting are additional utility-side connections.

### Rooftop PV

- 40 kWp aggregate across about 20 households (PM Surya Ghar-style), net-metered.
- Creates a midday surplus, then the evening ramp as PV output drops.

### Power factors (`verify #17`)

| Load | Power factor |
|---|---|
| Households | 0.90 |
| AC / cooler | 0.85 |
| Shops | 0.90 |
| EV chargers | 0.95 |
| Pumps | 0.80 |
| PV | 1.0 |
| Clinic | 0.9 (coordinator placeholder) |
| Telecom tower | 0.95 (coordinator placeholder) |
| Street lighting | 0.95 (coordinator placeholder) |

### Phase allocation

Spread single-phase customers roughly evenly across the three phases. Pumps and the yard are three-phase.

## Control levels

| Level | Meaning | Who |
|---|---|---|
| **Direct** | DT Guardian commands the device or its controller directly. | EVSE / e-rickshaw yard controller, pumps, community loads, utility-approved endpoints |
| **Opt-in circuit** | Controlled at circuit level, only where the premises has a smart relay, smart appliance or controllable sub-circuit and the customer has opted in. | Opted-in households (shares in the table above) |
| **Behavioural** | Requests and alerts only (demand-response request). No remote selective shedding. | Everyone else |

**Rule:** DT Guardian never assumes it can selectively shed an appliance it cannot physically control.

Opt-in share = fraction of households in that class (confirmed). Behavioural requests are not counted as control.

## Calibration target (not an input)

- Design hot day: ambient maximum about 44 °C, evening about 36 °C.
- Uncontrolled P50 peak: about 240 to 250 kVA around 21:00 to 22:00 (about 1.2 to 1.25 pu of 200 kVA).
- The simulator parameters are tuned to hit this. The tuning is recorded in [`docs/assumptions.md`](assumptions.md).
- Placeholder point values until calibration (#25): 245 kVA and 1.225 pu (midpoints of the ranges).
- #94 keeps 245 kVA as the scenario stress level. The measured eMARC Uttar Pradesh household level
  implies a lower design-hot peak (about 180 kVA, 0.90 pu at the measured household night mean); that
  alternative is reported in `config/calibration_record.yaml`. Household shape, summer level and appliance shares now come from
  measured eMARC and CLASP/BEE data; see [`docs/data-emarc.md`](data-emarc.md).

## Lightly loaded variant: DT-LIGHT

Same DT with 200 customers, no e-rickshaw yard. Uncontrolled peak about 0.6 to 0.7 pu (placeholder 0.65). Used to show "do not deploy here" (#60).

Mix: 130 low-income, 40 middle-income and 10 higher-use households (180), 20 shops, 2 pumps, no yard. Same critical loads as DT-REF (clinic, telecom tower). Street lighting is not stated for DT-LIGHT (to confirm).

## Single-line sketch

```
 11 kV ──► DT-REF  200 kVA · 11/0.433 kV · ONAN · Dyn11 · 3-phase 4-wire
                │ 0.433 kV LV bus
   ┌────────────┼──────────────────────────────────┐
   F1           F2                                 F3
   residential  mixed: shops (25),                 residential,
   heavy        e-rickshaw yard (20 vehicles)      pumps (4 x 3.7 kW),
                                                   critical bus feed
                                                        │
                                       [protected transfer / isolation point]
                                                        │
                                             critical bus
                                              ├── clinic (5 kW)
                                              └── telecom tower (3 kW)
                                                        │
                                             optional BESS + grid-forming PCS
                                             (simulated only, #49)
```

PV (40 kWp) is split 50% F1 and 50% F3. Street lighting (4 kW) is on F3.

## Placeholders (replace at calibration, #25)

Each placeholder is a midpoint or a coordinator value, and is marked in `config/assumptions.yaml` with a note.

- Ranged loads: low-income 0.5 kW, shops 1.0 kW, charger 1.25 kW, battery 6 kWh, daily need 5 kWh.
- Base loads: middle-income 0.6 kW, higher-use 0.9 kW. Higher-use AC: 1.5 kW each.
- Power factors: clinic 0.9, telecom tower 0.95, street lighting 0.95.
- Calibration peak: 245 kVA (1.225 pu); DT-LIGHT peak 0.65 pu.

## Open items

1. Household split across feeders (F1, F2, F3): `TBD`.
2. Street lighting in DT-LIGHT: not stated; to confirm.
