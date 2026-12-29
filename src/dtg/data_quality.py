"""DCAM-style telemetry quality gates, tamper-evident audit chain, PII minimizer, and Event Frames.

Design references (alignment only — NOT certified):
- Schneider Electric *Guide to Value-Driven Grid Data Management* (998-2095-09-25-21AR0-EN):
  pp. 102–103 (IEC 62443-4-1 SDL / IEC 62351 / privacy principles), p. 116 (Asset Framework &
  Event Frames), pp. 120–121 (DCAM data governance).
- Real-data failure modes observed in this repository:
  - DTM transformer dataset (``docs/benchmarks/dtm-thermal.md``): ~248 deg C oil spikes, long
    missing gaps, phase-voltage dropouts (< 100 V), and stuck whole-degree readings.
  - Slovenia STREAM sealed test (``docs/benchmarks/up-forecaster.md``): solar-exporting feeders
    whose signed daily mean crosses zero, producing NaN/inf in ratio features.

All functions in this module are pure, local, offline-first, and depend only on the Python
standard library and NumPy.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np

QualityMode = Literal["normal", "degraded_conservative", "hold_last"]
FlagSeverity = Literal["warning", "degrade", "hold_last"]

GENESIS_HASH = "0" * 64

# Canonical PI-style Event Frame definitions (aligned to Asset Framework + Event Frames concepts).
EVENT_FRAME_TAXONOMY: dict[str, dict[str, Any]] = {
    "OVER_TEMP_RISK": {
        "template": "DTG.Thermal.OverTempRisk",
        "asset_element": "DT/WindingThermal",
        "category": "escalation",
        "severity": "critical",
        "trigger": "Estimated top-oil or hot-spot temperature approaching or exceeding configured limit.",
        "source_signals": ("top_oil_c", "hot_spot_c", "thermal", "ageing"),
        "default_action": "operator_review",
        "offline_behavior": "Tighten dispatch envelope locally; escalate if thermal headroom is exhausted.",
        "description": (
            "Model-estimated transformer thermal stress event (note: hot-spot temperature is a model "
            "estimate, not a direct winding measurement)."
        ),
    },
    "VOLTAGE_VIOLATION": {
        "template": "DTG.PowerQuality.VoltageViolation",
        "asset_element": "DT/LVBus",
        "category": "escalation",
        "severity": "warning",
        "trigger": "Bus voltage exits configured statutory/operating band (voltage_high or voltage_low).",
        "source_signals": ("voltage_v", "voltage_high", "voltage_low", "VOLTAGE"),
        "default_action": "operator_review",
        "offline_behavior": "Record binding constraint locally and request operator/tap review.",
        "description": "LV feeder voltage excursion detected on the DT secondary or monitored feeder node.",
    },
    "REVERSE_FLOW": {
        "template": "DTG.PowerFlow.ReverseFlow",
        "asset_element": "DT/PrimaryInterface",
        "category": "escalation",
        "severity": "warning",
        "trigger": "Sustained negative net load (PV/DER export exceeding local DT demand).",
        "source_signals": ("load_kva", "reverse_flow", "REVERSE_FLOW"),
        "default_action": "operator_review",
        "offline_behavior": "Avoid signed-mean ratio division; shift flexible demand toward export hours.",
        "description": (
            "Prosumer net export event where power flows from LV feeder back through the transformer."
        ),
    },
    "OUTAGE_IMMINENT": {
        "template": "DTG.Supply.OutageImminent",
        "asset_element": "DT/CriticalBus",
        "category": "supply",
        "severity": "critical",
        "trigger": "Upstream voltage collapse, supply interruption warning, or critically low reserve SoC.",
        "source_signals": ("supply_available", "voltage_v", "bess_soc", "OUTAGE_START"),
        "default_action": "operator_review",
        "offline_behavior": (
            "Hold T0 critical-bus reserve; hardware interlocks remain outside software control."
        ),
        "description": "Imminent or active upstream supply loss threatening critical-bus continuity.",
    },
    "INSUFFICIENT_FLEX": {
        "template": "DTG.Dispatch.InsufficientFlex",
        "asset_element": "DT/FlexPool",
        "category": "escalation",
        "severity": "critical",
        "trigger": "Available opt-in/direct flexibility cannot hold DT loading at or below the kVA cap.",
        "source_signals": ("kva_cap", "forecast_kva", "INSUFFICIENT_FLEX"),
        "default_action": "reinforcement_review",
        "offline_behavior": "Keep T0/T1 protected, apply best-effort relief, and log explicit escalation.",
        "description": (
            "Dispatchable flexibility exhausted against DT constraint. Repeated frames indicate the "
            "utility should evaluate asset reinforcement."
        ),
    },
    "DATA_QUALITY_DEGRADED": {
        "template": "DTG.Ingestion.DataQualityDegraded",
        "asset_element": "DT/TelemetryGate",
        "category": "data_quality",
        "severity": "warning",
        "trigger": "Telemetry fails DCAM range, spike, flatline, or missing-data ingestion checks.",
        "source_signals": ("oil_temp_c", "ambient_temp_c", "load_kva", "voltage_v", "METER_FAULT"),
        "default_action": "operator_review",
        "offline_behavior": (
            "Quarantine suspect samples; switch to degraded_conservative or hold_last local mode."
        ),
        "description": (
            "Ingestion data-quality event flagging invalid sensor spikes, flatlines, voltage dropouts, "
            "or excessive missing telemetry."
        ),
    },
}

# Explicit household/customer PII denylist (DPDP-aligned defense-in-depth, matched case-insensitively).
DENIED_PII_KEYS: frozenset[str] = frozenset(
    {
        "home_id",
        "household_id",
        "meter_id",
        "smart_meter_id",
        "customer_id",
        "customer_name",
        "consumer_id",
        "consumer_no",
        "name",
        "phone",
        "phone_number",
        "mobile",
        "email",
        "address",
        "postal_code",
        "pincode",
        "aadhaar",
        "pan",
        "gps",
        "lat",
        "lon",
        "latitude",
        "longitude",
        "per_home_kw",
        "per_home_kva",
        "feeder_homes",
        "household_loads",
        "account_no",
        "ip_address",
    }
)

# Aggregate DT-level allowlist matching dt-constraint.schema.json plus quality/event-frame metadata.
ALLOWED_DT_KEYS: frozenset[str] = frozenset(
    {
        "action_required",
        "ambient_c",
        "audit_hash",
        "base_load_source",
        "basis",
        "bess_soc",
        "binding_constraint",
        "category",
        "code",
        "config_sha256",
        "controller",
        "cooling",
        "count",
        "counts",
        "details",
        "dt",
        "dt_id",
        "dt_kva",
        "end",
        "estimated",
        "event_frame",
        "event_frames",
        "event_type",
        "events",
        "excluded_event_counts",
        "explanation",
        "field",
        "flags",
        "forecast_kva",
        "forecaster",
        "frame_name",
        "generator",
        "generator_git_sha",
        "heat_alert",
        "horizon",
        "hot_spot_c",
        "hv_kv",
        "id",
        "issued_at",
        "kva_cap",
        "kva_cap_thermal",
        "load_kva",
        "load_label",
        "lv_kv",
        "message",
        "message_type",
        "missing_share",
        "n_steps",
        "oil_temp_c",
        "p10",
        "p50",
        "p90",
        "provenance",
        "quality_flags",
        "quality_mode",
        "quality_report",
        "quarantined_count",
        "rating_kva",
        "reason",
        "reasons",
        "recommended_mode",
        "run_git_dirty",
        "run_git_sha",
        "run_id",
        "run_manifest_sha256",
        "scenario",
        "schema_version",
        "seed",
        "severity",
        "share",
        "start",
        "status",
        "step_minutes",
        "steps",
        "supply_available",
        "synthetic_loads",
        "t",
        "template",
        "thermal",
        "thermal_profile",
        "thermal_state_basis",
        "timestamp",
        "top_oil_c",
        "type",
        "vector_group",
        "zero_crossing_detected",
    }
)


@dataclass(frozen=True)
class QualityThresholds:
    """Thresholds for DCAM-style DT telemetry ingestion checks.

    Defaults follow the DTM cleaning rules documented in ``docs/benchmarks/dtm-thermal.md``
    (oil 5–100 °C, ambient 5–50 °C, >8 K local-median spike, voltage <100 V dropout).
    """

    oil_min_c: float = 5.0
    oil_max_c: float = 100.0
    ambient_min_c: float = 5.0
    ambient_max_c: float = 50.0
    voltage_min_v: float = 100.0
    voltage_max_v: float = 500.0
    spike_delta_k: float = 8.0
    spike_window: int = 5
    flatline_window: int = 8
    flatline_atol: float = 1e-9
    missing_hold_last_share: float = 0.50
    zero_crossing_mean_ratio: float = 0.10


@dataclass(frozen=True)
class QualityFlag:
    """One DCAM data-quality finding emitted during telemetry ingestion."""

    code: str
    severity: FlagSeverity
    field: str
    count: int
    share: float
    message: str


@dataclass(frozen=True)
class QualityReport:
    """Result of validating one DT telemetry frame before forecasting or dispatch."""

    recommended_mode: QualityMode
    flags: tuple[QualityFlag, ...]
    quarantined_mask: np.ndarray
    quarantined_count: int
    missing_count: int
    missing_share: float
    n_steps: int
    counts: dict[str, int]
    reasons: tuple[str, ...]
    zero_crossing_detected: bool
    event_frame: str | None


def _as_float_array(values: Sequence[float] | np.ndarray, name: str) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    if arr.ndim != 1:
        raise ValueError(f"{name} must be 1-D, got shape {arr.shape}")
    return arr


def _rolling_neighbour_spike_mask(values: np.ndarray, *, window: int, delta_k: float) -> np.ndarray:
    """True where a finite sample deviates by > ``delta_k`` from its neighbours' median."""
    n = values.size
    mask = np.zeros(n, dtype=bool)
    if n < 3 or window < 3:
        return mask
    half = window // 2
    for i in range(n):
        xi = values[i]
        if not math.isfinite(xi):
            continue
        lo = max(0, i - half)
        hi = min(n, i + half + 1)
        neighbours = [float(values[j]) for j in range(lo, hi) if j != i and math.isfinite(values[j])]
        if len(neighbours) < 2:
            continue
        med = float(np.median(neighbours))
        if abs(xi - med) > delta_k:
            mask[i] = True
    return mask


def _flatline_mask(values: np.ndarray, *, window: int, atol: float) -> np.ndarray:
    """True for every index inside a run of ``>= window`` identical finite readings."""
    n = values.size
    mask = np.zeros(n, dtype=bool)
    if n < window or window < 2:
        return mask
    run_start = 0
    while run_start < n:
        val = values[run_start]
        if not math.isfinite(val):
            run_start += 1
            continue
        run_end = run_start + 1
        while run_end < n and math.isfinite(values[run_end]) and abs(values[run_end] - val) <= atol:
            run_end += 1
        if run_end - run_start >= window:
            mask[run_start:run_end] = True
        run_start = run_end
    return mask


def assess_telemetry_quality(
    oil_temp_c: Sequence[float] | np.ndarray,
    ambient_temp_c: Sequence[float] | np.ndarray,
    load_kva: Sequence[float] | np.ndarray,
    voltage_v: Sequence[float] | np.ndarray | None = None,
    *,
    thresholds: QualityThresholds | None = None,
) -> QualityReport:
    """Run DCAM-style ingestion checks on one DT telemetry frame.

    ``load_kva`` accepts either signed net ``load_kw`` or ``load_kva`` (negative = net solar export).
    Returns a :class:`QualityReport` with a ``quarantined_mask`` marking suspect steps and a
    ``recommended_mode`` of ``"normal"``, ``"degraded_conservative"``, or ``"hold_last"``.
    """
    cfg = thresholds or QualityThresholds()
    oil = _as_float_array(oil_temp_c, "oil_temp_c")
    amb = _as_float_array(ambient_temp_c, "ambient_temp_c")
    load = _as_float_array(load_kva, "load_kva")

    n = oil.size
    if amb.size != n or load.size != n:
        raise ValueError(
            f"telemetry lengths must match: oil_temp_c={n}, ambient_temp_c={amb.size}, load_kva={load.size}"
        )

    fields: list[tuple[str, np.ndarray]] = [
        ("oil_temp_c", oil),
        ("ambient_temp_c", amb),
        ("load_kva", load),
    ]
    volt: np.ndarray | None = None
    if voltage_v is not None:
        volt = _as_float_array(voltage_v, "voltage_v")
        if volt.size != n:
            raise ValueError(f"voltage_v length {volt.size} does not match frame length {n}")
        fields.append(("voltage_v", volt))

    if n == 0:
        flag = QualityFlag(
            code="MISSING_NONFINITE",
            severity="hold_last",
            field="frame",
            count=0,
            share=1.0,
            message="Empty telemetry frame; holding last safe local state.",
        )
        return QualityReport(
            recommended_mode="hold_last",
            flags=(flag,),
            quarantined_mask=np.zeros(0, dtype=bool),
            quarantined_count=0,
            missing_count=0,
            missing_share=1.0,
            n_steps=0,
            counts={"missing_steps": 0, "quarantined_steps": 0},
            reasons=(flag.message,),
            zero_crossing_detected=False,
            event_frame="DATA_QUALITY_DEGRADED",
        )

    flags: list[QualityFlag] = []
    reasons: list[str] = []
    counts: dict[str, int] = {}
    quarantined = np.zeros(n, dtype=bool)
    any_missing = np.zeros(n, dtype=bool)
    hold_last_triggered = False

    # 1. Missing / non-finite share across all supplied telemetry channels.
    for field_name, arr in fields:
        bad = ~np.isfinite(arr)
        if bad.any():
            cnt = int(bad.sum())
            any_missing |= bad
            quarantined |= bad
            counts[f"missing_{field_name}"] = cnt
    missing_count = int(any_missing.sum())
    missing_share = missing_count / n
    counts["missing_steps"] = missing_count
    if missing_count > 0:
        sev: FlagSeverity = "hold_last" if missing_share > cfg.missing_hold_last_share else "degrade"
        if sev == "hold_last":
            hold_last_triggered = True
        msg = f"{missing_count}/{n} steps ({missing_share:.1%}) contain missing or non-finite values" + (
            f" (exceeds {cfg.missing_hold_last_share:.0%} hold_last limit)." if sev == "hold_last" else "."
        )
        flags.append(QualityFlag("MISSING_NONFINITE", sev, "frame", missing_count, missing_share, msg))
        reasons.append(msg)

    # 2. Physical range checks (catches DTM-style ~248 deg C oil spikes and bogus readings).
    oil_oor = np.isfinite(oil) & ((oil < cfg.oil_min_c) | (oil > cfg.oil_max_c))
    if oil_oor.any():
        cnt = int(oil_oor.sum())
        quarantined |= oil_oor
        counts["out_of_range_oil"] = cnt
        peak = float(np.max(np.abs(oil[oil_oor])))
        msg = (
            f"{cnt}/{n} oil_temp_c readings outside [{cfg.oil_min_c:g}, {cfg.oil_max_c:g}] deg C "
            f"(max |value|={peak:.1f} deg C)."
        )
        flags.append(QualityFlag("OUT_OF_RANGE_OIL", "degrade", "oil_temp_c", cnt, cnt / n, msg))
        reasons.append(msg)

    amb_oor = np.isfinite(amb) & ((amb < cfg.ambient_min_c) | (amb > cfg.ambient_max_c))
    if amb_oor.any():
        cnt = int(amb_oor.sum())
        quarantined |= amb_oor
        counts["out_of_range_ambient"] = cnt
        msg = (
            f"{cnt}/{n} ambient_temp_c readings outside [{cfg.ambient_min_c:g}, {cfg.ambient_max_c:g}] deg C."
        )
        flags.append(QualityFlag("OUT_OF_RANGE_AMBIENT", "degrade", "ambient_temp_c", cnt, cnt / n, msg))
        reasons.append(msg)

    if volt is not None:
        volt_low = np.isfinite(volt) & (volt < cfg.voltage_min_v)
        if volt_low.any():
            cnt = int(volt_low.sum())
            quarantined |= volt_low
            counts["voltage_dropout"] = cnt
            msg = f"{cnt}/{n} voltage_v readings below {cfg.voltage_min_v:g} V (possible dropout/outage)."
            flags.append(QualityFlag("LOW_VOLTAGE_DROPOUT", "degrade", "voltage_v", cnt, cnt / n, msg))
            reasons.append(msg)

        volt_high = np.isfinite(volt) & (volt > cfg.voltage_max_v)
        if volt_high.any():
            cnt = int(volt_high.sum())
            quarantined |= volt_high
            counts["out_of_range_voltage"] = cnt
            msg = f"{cnt}/{n} voltage_v readings above {cfg.voltage_max_v:g} V (implausible LV measurement)."
            flags.append(QualityFlag("OUT_OF_RANGE_VOLTAGE", "degrade", "voltage_v", cnt, cnt / n, msg))
            reasons.append(msg)

    # 3. Rolling-median spike check (> 8 K from local neighbours by default).
    for field_name, arr in (("oil_temp_c", oil), ("ambient_temp_c", amb)):
        spikes = _rolling_neighbour_spike_mask(arr, window=cfg.spike_window, delta_k=cfg.spike_delta_k)
        if spikes.any():
            cnt = int(spikes.sum())
            quarantined |= spikes
            counts[f"spike_{field_name}"] = cnt
            msg = (
                f"{cnt}/{n} {field_name} readings deviate by >{cfg.spike_delta_k:g} K "
                f"from local median (window={cfg.spike_window})."
            )
            flags.append(QualityFlag("ROLLING_MEDIAN_SPIKE", "degrade", field_name, cnt, cnt / n, msg))
            reasons.append(msg)

    # 4. Stuck / flatlined sensor detection.
    for field_name, arr in fields:
        flat = _flatline_mask(arr, window=cfg.flatline_window, atol=cfg.flatline_atol)
        if flat.any():
            cnt = int(flat.sum())
            quarantined |= flat
            hold_last_triggered = True
            counts[f"flatline_{field_name}"] = cnt
            msg = (
                f"{field_name} flatlined for {cnt}/{n} steps "
                f"(run >= {cfg.flatline_window} identical readings)."
            )
            flags.append(QualityFlag("FLATLINE_STUCK", "hold_last", field_name, cnt, cnt / n, msg))
            reasons.append(msg)

    # 5. Zero-crossing signed mean check (Slovenia solar-export net-load warning).
    zero_crossing_detected = False
    finite_load = load[np.isfinite(load)]
    if finite_load.size > 0 and float(finite_load.min()) < 0.0 and float(finite_load.max()) > 0.0:
        signed_mean = float(np.mean(finite_load))
        abs_mean = float(np.mean(np.abs(finite_load)))
        if abs_mean > 0.0 and abs(signed_mean) <= cfg.zero_crossing_mean_ratio * abs_mean:
            zero_crossing_detected = True
            counts["zero_crossing_load"] = int((finite_load < 0.0).sum())
            msg = (
                f"Signed mean load ({signed_mean:.3f}) is near zero relative to mean |load| "
                f"({abs_mean:.3f}) across prosumer export/import swings; avoid dividing ratio "
                "features by signed mean."
            )
            flags.append(
                QualityFlag(
                    "ZERO_CROSSING_MEAN",
                    "warning",
                    "load_kva",
                    counts["zero_crossing_load"],
                    counts["zero_crossing_load"] / n,
                    msg,
                )
            )
            reasons.append(msg)

    quarantined_count = int(quarantined.sum())
    counts["quarantined_steps"] = quarantined_count

    if hold_last_triggered or quarantined_count == n:
        recommended_mode: QualityMode = "hold_last"
    elif quarantined_count > 0:
        recommended_mode = "degraded_conservative"
    else:
        recommended_mode = "normal"

    event_frame = None if recommended_mode == "normal" else "DATA_QUALITY_DEGRADED"
    return QualityReport(
        recommended_mode=recommended_mode,
        flags=tuple(flags),
        quarantined_mask=quarantined,
        quarantined_count=quarantined_count,
        missing_count=missing_count,
        missing_share=missing_share,
        n_steps=n,
        counts=counts,
        reasons=tuple(reasons),
        zero_crossing_detected=zero_crossing_detected,
        event_frame=event_frame,
    )


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False)


def _record_hash(seq: int, prev_hash: str, payload: dict[str, Any]) -> str:
    body = _canonical_json({"seq": seq, "prev_hash": prev_hash, "payload": payload})
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _is_sha256_hex(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


@dataclass(frozen=True)
class AuditRecord:
    """One immutable entry in an append-only SHA-256 :class:`AuditChain`."""

    seq: int
    prev_hash: str
    payload: dict[str, Any]
    hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "prev_hash": self.prev_hash,
            "payload": self.payload,
            "hash": self.hash,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AuditRecord:
        required = {"seq", "prev_hash", "payload", "hash"}
        if not isinstance(data, dict) or not required.issubset(data):
            raise ValueError(f"audit record must be a dict containing keys {sorted(required)}")
        if not isinstance(data["seq"], int) or isinstance(data["seq"], bool):
            raise ValueError(f"audit record seq must be an int, got {data['seq']!r}")
        if not isinstance(data["prev_hash"], str) or not isinstance(data["hash"], str):
            raise ValueError("audit record prev_hash and hash must be strings")
        if not isinstance(data["payload"], dict):
            raise ValueError("audit record payload must be a JSON object")
        return cls(
            seq=data["seq"],
            prev_hash=data["prev_hash"],
            payload=json.loads(_canonical_json(data["payload"])),
            hash=data["hash"],
        )


class AuditChain:
    """Append-only SHA-256 hash chain over canonical JSON audit records.

    Detects payload edits, deletions, insertions, reordering, and forged hashes via :meth:`verify`.
    This is a local tamper-evidence primitive — not an accredited HSM or certified audit system.
    """

    def __init__(self, records: Sequence[AuditRecord] = ()) -> None:
        self._records: list[AuditRecord] = list(records)

    @property
    def records(self) -> tuple[AuditRecord, ...]:
        return tuple(self._records)

    def __len__(self) -> int:
        return len(self._records)

    def append(self, payload: dict[str, Any]) -> AuditRecord:
        """Append a JSON-safe deep copy of ``payload`` chained to the previous record's hash."""
        if not isinstance(payload, dict):
            raise ValueError("audit payload must be a dict")
        # Round-trip through canonical JSON to reject NaN/Inf and prevent caller-side mutation.
        frozen_payload = json.loads(_canonical_json(payload))
        seq = len(self._records)
        prev_hash = self._records[-1].hash if self._records else GENESIS_HASH
        digest = _record_hash(seq, prev_hash, frozen_payload)
        record = AuditRecord(seq=seq, prev_hash=prev_hash, payload=frozen_payload, hash=digest)
        self._records.append(record)
        return record

    def verify(self) -> tuple[bool, str | None]:
        """Verify sequence continuity, link hashes, and recomputed SHA-256 digests."""
        expected_prev = GENESIS_HASH
        for idx, rec in enumerate(self._records):
            if rec.seq != idx:
                return False, f"sequence mismatch at index {idx}: got seq={rec.seq}"
            if rec.prev_hash != expected_prev:
                return (
                    False,
                    f"prev_hash mismatch at seq={idx}: expected {expected_prev}, got {rec.prev_hash}",
                )
            if not _is_sha256_hex(rec.hash):
                return False, f"malformed hash at seq={idx}: {rec.hash!r}"
            try:
                recomputed = _record_hash(rec.seq, rec.prev_hash, rec.payload)
            except (TypeError, ValueError) as exc:
                return False, f"non-canonical payload at seq={idx}: {exc}"
            if rec.hash != recomputed:
                return False, f"hash mismatch at seq={idx}: expected {recomputed}, got {rec.hash}"
            expected_prev = rec.hash
        return True, None

    def to_jsonl(self) -> str:
        """Serialize the chain as newline-delimited canonical JSON."""
        if not self._records:
            return ""
        return "\n".join(_canonical_json(rec.to_dict()) for rec in self._records) + "\n"

    @classmethod
    def from_jsonl(cls, text: str) -> AuditChain:
        """Load records from JSONL without re-hashing so :meth:`verify` catches tampering."""
        records: list[AuditRecord] = []
        for line_no, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                raw = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON on audit line {line_no}: {exc}") from exc
            records.append(AuditRecord.from_dict(raw))
        return cls(records)


def _sanitize_value(
    value: Any,
    *,
    allowlist: frozenset[str],
    stripped: list[str],
    prefix: str,
) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            key_lower = key_str.lower()
            path = f"{prefix}.{key_str}" if prefix else key_str
            if key_lower in DENIED_PII_KEYS or key_lower not in allowlist:
                stripped.append(path)
                continue
            cleaned[key_str] = _sanitize_value(item, allowlist=allowlist, stripped=stripped, prefix=path)
        return cleaned
    if isinstance(value, list):
        return [
            _sanitize_value(item, allowlist=allowlist, stripped=stripped, prefix=f"{prefix}[{i}]")
            for i, item in enumerate(value)
        ]
    if isinstance(value, tuple):
        return [
            _sanitize_value(item, allowlist=allowlist, stripped=stripped, prefix=f"{prefix}[{i}]")
            for i, item in enumerate(value)
        ]
    return value


def minimize_pii_payload(
    record: dict[str, Any],
    *,
    extra_allowlist: Iterable[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Allowlist-based DPDP-aligned minimizer retaining only aggregate DT-level keys.

    Recursively drops household/customer identifiers (``home_id``, ``meter_id``, ``customer_name``,
    ``phone``, ``address``, ``per_home_kw``, ``feeder_homes``, etc.) and any key outside the
    aggregate DT allowlist. Does not mutate ``record``.

    Returns ``(sanitized_record, stripped_keys)``. Raises ``ValueError`` if ``extra_allowlist``
    attempts to permit a key in :data:`DENIED_PII_KEYS`.
    """
    if not isinstance(record, dict):
        raise ValueError("record must be a dict")
    allow = {k.lower() for k in ALLOWED_DT_KEYS}
    if extra_allowlist is not None:
        for key in extra_allowlist:
            lowered = str(key).lower()
            if lowered in DENIED_PII_KEYS:
                raise ValueError(f"refusing to allow denied PII key: {key!r}")
            allow.add(lowered)

    stripped: list[str] = []
    sanitized = _sanitize_value(record, allowlist=frozenset(allow), stripped=stripped, prefix="")
    return sanitized, sorted(stripped)
