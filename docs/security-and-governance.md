# Security, Data Governance, and Safety Boundaries

> **Compliance disclaimer:** DT Guardian is **aligned to IEC 62443-4-1 SDL, IEC 62351, and India
> DPDP Act principles — it is NOT certified**. Nothing in this repository claims IEC 62443
> certification, protection-relay certification, legal/regulatory compliance sign-off, or
> endorsement/integration by Schneider Electric.

Architectural concepts follow Schneider Electric's *Guide to Value-Driven Grid Data Management*
(`998-2095-09-25-21AR0-EN.pdf`): pp. 102–103 (secure development lifecycle, transport security,
privacy), p. 116 (Asset Framework and Event Frames), and pp. 120–121 (DCAM-style data governance).

Implemented locally in [`src/dtg/data_quality.py`](../src/dtg/data_quality.py) with unit tests in
[`tests/test_data_quality.py`](../tests/test_data_quality.py).

## 1. Compact STRIDE Threat Model

| STRIDE | Threat in DT Guardian | Mitigation / Control | Status & Residual Risk |
|---|---|---|---|
| **S — Spoofing** | Forged DT meter telemetry or spoofed upstream setpoints | Optional mutual TLS (mTLS) / IEC 62351-aligned authentication on any future uplink; local ingestion rejects implausible values via DCAM bounds (`assess_telemetry_quality`) | Transport adapter is proposed only (`docs/interfaces.md`); physical meter tamper requires tamper-evident CT/meter seals |
| **T — Tampering** | Post-hoc edits to audit logs, telemetry archives, or OTA binaries | Append-only SHA-256 hash chain (`AuditChain`: `seq`, `prev_hash`, canonical JSON `payload`, `hash`); `verify()` catches edits, deletions, reordering, and forged digests | Local software primitive only; production requires signed firmware/OTA and write-once or HSM-backed key storage |
| **R — Repudiation** | Disputed load curtailment or undocumented T1/T2 action | Every dispatch action carries a `WhyRecord` (`src/dtg/dispatch/types.py`) chained with timestamps and provenance in `AuditChain` | Protects local record integrity once written; external timestamping is out of scope for prototype |
| **I — Info Disclosure** | Leaking household-level consumption, meter IDs, or personal contact data off the edge | Allowlist-based DPDP minimizer (`minimize_pii_payload`) retains only aggregate DT-level keys and recursively strips/refuses `home_id`, `meter_id`, `customer_name`, `phone`, `address`, `per_home_kw`, `feeder_homes`, etc. | Prototype publishes aggregate DT messages only (`ACTION` events stay local in `constraint.py`); consent workflows need utility governance |
| **D — Denial of Service** | Cloud/uplink outage, corrupted sensor feed, or solver stall | **Offline-first:** uplink loss never stops local planning; HiGHS node cap + greedy/`hold_last` fallbacks (`docs/safety.md`); DCAM gate shifts to `degraded_conservative` or `hold_last` on >50 % missing or flatlined data | Sustained hardware failure or >50 % loss degrades optimisation to conservative hold-last operation |
| **E — Elevation of Privilege** | Software bug or compromised process trying to shed T0 clinic/telecom loads | Software invariant `check_actions` forbids targeting `Tier.T0` (including `DR_REQUEST`) **plus** physical hardwired relay interlock outside software control (Section 2) | Software check is defense-in-depth only; physical interlock is mandatory before field energisation |

## 2. Hardware Relay Hard-Interlock Boundary

- **T0 critical loads** (clinic, telecom tower, emergency cooling centre on the critical bus) are
  never controllable decision variables in software (`src/dtg/dispatch/types.py:check_actions`).
- For any real field pilot, **software is not the final safety barrier**: T0 circuits must sit behind
  a physically wired critical-bus bypass / hardwired protection relay interlock that the edge
  controller cannot energise or trip.
- DT Guardian's thermal model, BESS logic, and dispatch optimiser are **not certified protection
  relays** and do not replace over-current, earth-fault, or thermal trip protection.

## 3. DCAM Data-Quality Gate Rules

`assess_telemetry_quality` validates each incoming DT telemetry frame before forecasting or
dispatch, directly addressing the real-data failures already encountered in this repository:

| Check | Rule (default) | Observed Repo Failure | Action / Mode |
|---|---|---|---|
| **Missing / non-finite** | `NaN`/`Inf` share across supplied channels | DTM dataset lost ~1100 h of training to long telemetry gaps ([`dtm-thermal.md`](benchmarks/dtm-thermal.md)) | `degraded_conservative` if > 0 % and ≤ 50 %; **`hold_last`** if > 50 % |
| **Oil / ambient range** | Oil `5–100 °C`; ambient `5–50 °C` | DTM oil indicator spiked to ~248 °C ([`dtm-thermal.md`](benchmarks/dtm-thermal.md)) | Quarantine offending steps; `degraded_conservative` |
| **Voltage sanity** | Optional `voltage_v` `< 100 V` or `> 500 V` | DTM phase voltage dropped below 100 V ([`dtm-thermal.md`](benchmarks/dtm-thermal.md)) | Quarantine offending steps; `degraded_conservative` |
| **Rolling-median spike** | `\|x[i] - median(neighbours)\| > 8 K` (window 5) | DTM sudden single-step sensor jumps | Quarantine offending steps; `degraded_conservative` |
| **Stuck / flatline** | `>= 8` consecutive identical finite readings | Frozen sensor registers / repeated whole-degree holds | Quarantine run; **`hold_last`** |
| **Zero-crossing signed mean** | Load crosses zero and `\|mean\| ≤ 0.10 × mean(\|x\|)` | Slovenia STREAM sealed test failed with `NaN` when `trend_1`/`trend_3` divided by zero-crossing signed daily mean on solar-exporting feeders ([`up-forecaster.md`](benchmarks/up-forecaster.md)) | Warning flag `ZERO_CROSSING_MEAN` (rows kept, not quarantined); ratio features must not divide by signed mean |

Any non-`normal` quality mode maps to the `DATA_QUALITY_DEGRADED` Event Frame.

## 4. Event-Frame Taxonomy & Optional Transport Boundary

`EVENT_FRAME_TAXONOMY` maps DT Guardian runtime events to PI-style Asset Framework Event Frames:

| Event Frame | Template | Asset Element | Severity | Default Action |
|---|---|---|---|---|
| `OVER_TEMP_RISK` | `DTG.Thermal.OverTempRisk` | `DT/WindingThermal` | critical | `operator_review` |
| `VOLTAGE_VIOLATION` | `DTG.PowerQuality.VoltageViolation` | `DT/LVBus` | warning | `operator_review` |
| `REVERSE_FLOW` | `DTG.PowerFlow.ReverseFlow` | `DT/PrimaryInterface` | warning | `operator_review` |
| `OUTAGE_IMMINENT` | `DTG.Supply.OutageImminent` | `DT/CriticalBus` | critical | `operator_review` |
| `INSUFFICIENT_FLEX` | `DTG.Dispatch.InsufficientFlex` | `DT/FlexPool` | critical | `reinforcement_review` |
| `DATA_QUALITY_DEGRADED` | `DTG.Ingestion.DataQualityDegraded` | `DT/TelemetryGate` | warning | `operator_review` |

**Optional `IEC 62351` / mTLS transport boundary:**
- Exporting DT-level constraint messages (`docs/interfaces.md`) or Event Frames off the edge is
  strictly **publish-only and optional**.
- If a future utility integration attaches an uplink, it should wrap the payload in mTLS /
  IEC 62351-aligned authenticated transport after passing through `minimize_pii_payload`.
- **Offline-first invariant:** loss of uplink, DNS, certificates, or downstream SCADA/ADMS consumers
  never blocks or alters local DT Guardian control decisions; events buffer locally in `AuditChain`.
