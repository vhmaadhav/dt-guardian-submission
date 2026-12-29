# Per-DT constraint interface (PROPOSED, roadmap B8)

> **Proposed interface — not implemented as a protocol adapter, not certified, no integration with any
> Schneider Electric product exists.** This page describes a file/REST message shape and how it *could* map
> onto public protocols. Nothing here is a protocol implementation, and nothing here implies a partnership.
> Status: PROPOSED (team decision pending).

- Schema: [`src/dtg/interface/dt-constraint.schema.json`](../src/dtg/interface/dt-constraint.schema.json) (JSON Schema
  draft 2020-12, `schema_version` `0.1.0`).
- Exporter: [`src/dtg/interface/constraint.py`](../src/dtg/interface/constraint.py), a pure function
  `build_message(run_dir, start=None, steps=None, generator_git_sha=None)` plus a CLI:

  ```bash
  PYTHONPATH=src python -m dtg.interface.constraint <run_dir> -o out.json [--start 2025-05-15T18:00:00+05:30] [--steps 96]
  ```

- Tests: [`tests/interface/test_dt_constraint.py`](../tests/interface/test_dt_constraint.py) use a small
  hand-built **synthetic** run directory. `jsonschema` is not a project dependency, so the test checks the
  schema keywords it uses with a small structural checker. A full draft 2020-12 validation runs only when
  `jsonschema` happens to be installed.

## What the message is

One message describes one distribution transformer (DT) over a window of 15-minute steps. It is exported
from a finished run directory (`timeseries.csv`, `events.jsonl`, `manifest.json`, `summary.json`):

| Field | Source in the run | Meaning |
|---|---|---|
| `dt` | `manifest.json` → `resolved_config.transformer` | id, `rating_kva`, HV/LV kV, cooling, vector group, thermal profile |
| `issued_at` | first selected `timestamp` | Simulated run time of the first step, not wall-clock export time |
| `horizon` | selected rows | `step_minutes` = 15, `n_steps`, `start`, `end` (exclusive), `basis` |
| `steps[].kva_cap` | `headroom_kva_applied` (falls back to `headroom_kva`) | Applied DT apparent-power cap, **kVA**, after any heat-alert tightening. `null` when the run computed no headroom (for example `no_control`, where the CSV cell is empty) |
| `steps[].kva_cap_thermal` | `headroom_kva` | Raw thermal headroom before tightening, kVA, or `null` |
| `steps[].forecast_kva` | `fc_p10_kva`, `fc_p50_kva`, `fc_p90_kva` | DT kVA forecast quantiles for the step |
| `steps[].thermal` | `hot_spot_c`, `top_oil_c` | End-of-step hot-spot and top-oil °C. **Model estimate, not measured** (`estimated: true`, and `thermal_state_basis` says so at the top level) |
| `steps[].binding_constraint` | `binding_constraint` | `thermal`, `ageing`, `reverse_flow`, `voltage_high`, `voltage_low` or `none` |
| `steps[].supply_available`, `steps[].heat_alert` | same columns | Upstream supply present; manual heat-alert step |
| `events[]` | `events.jsonl` | `ESCALATION` (for example `INSUFFICIENT_FLEX`), `HEAT_ALERT`, `OUTAGE_START`/`OUTAGE_END`, `COMMS_LOSS`, `OPTIMISER_FALLBACK`, `METER_FAULT`, each with `category`, `code`, `action_required` and a plain-language `explanation`. `INSUFFICIENT_FLEX` maps to `action_required: reinforcement_review`: the available flexibility could not hold the DT under its cap, and repeated occurrences mean the utility should review reinforcement |
| `excluded_event_counts` | `events.jsonl` | Counts of events that are not published: per-load `ACTION` (privacy and size), `FORECAST`, `BLOCK_START` |
| `provenance` | `manifest.json`, `summary.json`, git | `generator`, `generator_git_sha` (exporter checkout HEAD, or `null`), `run_git_sha`, `run_git_dirty`, `run_manifest_sha256` (SHA-256 of the `manifest.json` bytes), `config_sha256`, `run_id`, scenario, controller, forecaster, seed, and **`synthetic_loads`** carried from the run. The exporter refuses to build a message if the run does not record `synthetic_loads` |

**`horizon.basis = "rolling_t0"`.** A run log records, for each step, the value the controller used at
that step's own decision time (the first element of each rolling 24 h plan). So each step in an exported
message is a *t0* value, not part of a single look-ahead issued at `issued_at`. The schema reserves
`basis = "lookahead"` for a live controller that publishes its whole plan at once. The current exporter
does not emit it.

## Offline-first rule

The controller **never needs this message, or any endpoint that carries it, to make a decision**. Every
control decision is computed locally from the DT meter, the local thermal model and the local forecaster
(see [`docs/technical-contract.md`](technical-contract.md)). The message is a *publish/consume* shape:

- **publish:** the edge writes it to a file or serves it as a REST response body for a utility, aggregator
  or dashboard to read;
- **consume (optional):** a downstream system may use it. If the consumer, the network or the endpoint is
  down, the controller behaves exactly the same.

No field in the message is an input to the controller.

## Mapping to public protocols (PROPOSED, not implemented)

Field and object names below were checked against the cited sources on 2026-11-06. Names that could not be
checked against a primary or authoritative source are marked **[unverified]**.

| DT Guardian concept | Protocol target | Verified names | Source |
|---|---|---|---|
| DT kVA cap per 15-min step (`steps[].kva_cap`) | **IEEE 2030.5** `DERControl` | `DERControl` extends `RandomizableEvent` (adds `randomizeDuration`, `randomizeStart`), which extends `Event` (`creationTime`, `EventStatus`, `interval`). `interval` is a `DateTimeInterval` (`start`, `duration`). `DERControl` carries a `DERControlBase` whose core elements include `opModMaxLimW` (`PerCent`: maximum active-power **generation** as a percentage of `setMaxW`), `opModTargetW` (`ActivePower`, W), `opModFixedW`, `opModConnect`, `opModEnergize`. `ActivePower` = `multiplier`, `value`. Controls are grouped under a `DERProgram` (`primacy`, `DERControlListLink`, `DefaultDERControlLink`) | [`sep.xsd` in epri-dev/IEEE-2030.5-Client](https://github.com/epri-dev/IEEE-2030.5-Client/blob/master/sep.xsd) (schema `version="2.0.4"`) |
| DT kVA cap as a site **import** limit | **CSIP-AUS** extension of 2030.5 `DERControlBase` | `opModImpLimW` (namespace `csipaus`, `ActivePower`, constraint on imported active power at the connection point). Related: `opModExpLimW`, `opModGenLimW`, `opModLoadLimW` | [bsgip/envoy-schema `sep2/der.py`](https://github.com/bsgip/envoy-schema/blob/main/src/envoy_schema/server/schema/sep2/der.py), used by the [bsgip/envoy](https://github.com/bsgip/envoy) CSIP-AUS server |
| Per-EVSE cap | **OCPP 2.0.1** `SetChargingProfileRequest` | `SetChargingProfileRequest` = `evseId`, `chargingProfile`. `ChargingProfileType` = `id`, `stackLevel`, `chargingProfilePurpose` (`ChargingStationExternalConstraints`, `ChargingStationMaxProfile`, `TxDefaultProfile`, `TxProfile`), `chargingProfileKind` (`Absolute`, `Recurring`, `Relative`), `validFrom`, `validTo`, `chargingSchedule`. `ChargingScheduleType` = `id`, `startSchedule`, `duration`, `chargingRateUnit` (`W`, `A`), `chargingSchedulePeriod`, `minChargingRate`. `ChargingSchedulePeriodType` = `startPeriod` (seconds from schedule start), `limit` (in `chargingRateUnit`), `numberPhases`, `phaseToUse`. `evseId = 0` with `ChargingStationMaxProfile` is an overall station limit | OCA JSON schema marked "OCPP 2.0.1 FINAL", as redistributed in [mobilityhouse/ocpp `v201/schemas/SetChargingProfileRequest.json`](https://github.com/mobilityhouse/ocpp/blob/master/ocpp/v201/schemas/SetChargingProfileRequest.json). Spec home: [Open Charge Alliance, OCPP](https://openchargealliance.org/protocols/open-charge-point-protocol/) |
| Shedding request / `INSUFFICIENT_FLEX` / heat-alert tightening | **OpenADR 3** `event` | `event` = `programID` (required), `eventName`, `priority`, `targets`, `payloadDescriptors`, `intervalPeriod`, `intervals` (required). `intervalPeriod` = `start`, `duration`, `randomizeStart`. `interval` = `id`, `intervalPeriod`, `payloads`. A payload is a `valuesMap` (`type`, `values`). `eventPayloadDescriptor` = `payloadType`, `units`, `currency` | OpenADR 3.0.1 OpenAPI, public copy: [grid-coordination/openadr3-specification `3.0.1/openadr3.yaml`](https://github.com/grid-coordination/openadr3-specification/blob/main/3.0.1/openadr3.yaml). The canonical `oadr3-org/specification` repository is members-only |
| Shedding request (payload types and units) | OpenADR 3 enumerations | Payload types `IMPORT_CAPACITY_LIMIT` ("maximum import level for the site", one float, meaning set by the descriptor's `units`), `EXPORT_CAPACITY_LIMIT`, `SIMPLE` (integer level 0–3), `ALERT_GRID_EMERGENCY`. Units include `KW` and `KVA` | 3.1.0 enumerations: [`event-interval-payloads.schema.yaml`](https://github.com/grid-coordination/openadr3-specification/blob/main/3.1.0/enumerations/event-interval-payloads.schema.yaml), [`units.schema.yaml`](https://github.com/grid-coordination/openadr3-specification/blob/main/3.1.0/enumerations/units.schema.yaml). That these enumerations are identical in the 3.0.x Definition document is **[unverified]** (the public copy has no 3.0.x Definition) |

### How a mapping would look (sketch, not implemented)

- **2030.5:** one `DERControl` per 15-minute step (`interval.start` = step `t`, `interval.duration` = 900 s)
  in a `DERProgram` for the DT's sites. Core 2030.5 `opModMaxLimW` is a *generation* limit as a percentage
  of `setMaxW`, so it is **not** a load or import cap and should not carry `kva_cap`. The closest verified
  field for a DT import cap is the CSIP-AUS extension `csipaus:opModImpLimW`. Whether the US SunSpec CSIP
  (California Rule 21) profile defines any import-limit control is **[unverified]**: the SunSpec CSIP
  implementation guide could not be fetched (HTTP 403). Which IEEE 2030.5 edition (2013 or 2018) the
  `version="2.0.4"` XSD corresponds to is also **[unverified]**. 2030.5 controls address DER/EndDevices at a
  site. Using them for a DT-level aggregate limit assumes an aggregator role, which is an open item.
- **OCPP 2.0.1:** DT Guardian today plans EV *sessions* (shift actions), and this v0.1 message does **not**
  contain per-EVSE caps. A future per-EVSE extension would map each EVSE's 15-minute caps to one
  `SetChargingProfileRequest` (`evseId` = EVSE, `chargingProfileKind` = `Absolute`, `startSchedule` =
  first step, one `chargingSchedulePeriod` per step with `startPeriod` = k × 900 and `limit` in `W`). Which
  `chargingProfilePurpose` fits a local EMS limit (`TxDefaultProfile`/`TxProfile` sent by the CSMS, or
  `ChargingStationExternalConstraints`) depends on the spec's normative text, which we have not read. The
  semantics of `ChargingStationExternalConstraints`, including whether a CSMS may set it, are **[unverified]**.
- **OpenADR 3:** one `event` per window. `intervalPeriod.duration` = `PT15M`, one `interval` per step, and
  a payload `{type: IMPORT_CAPACITY_LIMIT, values: [kva_cap]}` with an `eventPayloadDescriptor` of
  `{payloadType: IMPORT_CAPACITY_LIMIT, units: KVA}`. This is the only one of the three targets that can
  carry kVA directly. A behavioural shedding request (for example during `INSUFFICIENT_FLEX` or a heat
  alert) could use `SIMPLE` levels. Who is the VTN and who is the VEN (utility → DT Guardian, or
  DT Guardian → aggregators) is an open item.

## Open items (for the team; none decided here)

1. **kVA → W/A conversion.** The DT cap is *apparent* power (kVA). 2030.5 `ActivePower` is in W, and the
   OCPP `limit` is in W or A. Converting needs an explicit assumption, which we have **not** chosen:
   - a power factor `pf` gives `P_max = kva_cap × pf`. No value is proposed here. The run records realised
     `dt_p_kw` and `dt_q_kvar`, but a forward-looking cap needs a stated, sourced choice;
   - or reserve forecast reactive power: `P_max = sqrt(kva_cap² − Q_fc²)`. This needs a Q forecast, which
     the message does not carry today;
   - amperes also need voltage and phase count (for example the 0.433 kV LV side and `numberPhases`).
     OpenADR `units: KVA` avoids the conversion.
2. **Per-EVSE caps** are not in v0.1. They need a defined allocation of the DT cap to EVSEs.
3. **Live look-ahead.** A live edge would publish its full 24 h plan (`basis: lookahead`). The run exporter
   only has rolling t0 values.
4. **Transport and security** (file drop and REST path, TLS, auth) are not specified.
5. **Roles:** 2030.5 aggregator role; OpenADR VTN/VEN direction; OCPP CSMS vs local controller.
6. Verify the **[unverified]** items against the purchased or member-access specifications (IEEE 2030.5-2018,
   SunSpec CSIP guide, OCPP 2.0.1 Part 2 normative text, OpenADR 3.0 Definition) before any claim.
