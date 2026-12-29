"""PROPOSED OpenADR 3.0/3.1 & CSIP-AUS reference adapters (stdlib only).

PROPOSED reference adapter — not certified, not a Schneider Electric integration.

Converts DT Guardian's per-DT constraint message (``dt-constraint.schema.json``) into:
- An OpenADR 3.0/3.1-style ``event`` payload carrying ``IMPORT_CAPACITY_LIMIT`` in ``KVA``
  (plus ``SIMPLE`` shedding level 0–3 when ``INSUFFICIENT_FLEX`` is present), CIM placeholder
  metadata, and PI-style Event Frames, after passing inputs through
  :func:`dtg.data_quality.minimize_pii_payload`.
- CSIP-AUS ``csipaus:opModImpLimW`` ``ActivePower`` DER controls with an **explicit**
  ``power_factor`` (``0 < pf <= 1``) so the kVA→W assumption is never hidden.
- A tiny loopback-only HTTP server bound strictly to ``127.0.0.1:0`` serving
  ``/openadr3/v3/events`` and ``/healthz`` with ``X-DTG-Audit-Hash``.

The controller never depends on these adapters (offline-first). Design references:
``docs/interfaces.md`` and SE Grid Data Management PDF (998-2095-09-25-21AR0-EN, pp. 26, 84,
102–103, 116).
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from dtg.data_quality import AuditChain, minimize_pii_payload
from dtg.interface.cim_map import (
    PROPOSED_DISCLAIMER,
    build_cim_asset_descriptor,
    map_events_to_frames,
)

SUPPORTED_HORIZON_BASES = frozenset({"rolling_t0", "lookahead"})
DEFAULT_STEP_MINUTES = 15
_S_PER_MINUTE = 60


def _canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _sha256_hex(obj: Any) -> str:
    return hashlib.sha256(_canonical_json_bytes(obj)).hexdigest()


def _parse_iso_aware(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO 8601 timestamp string")
    dt = datetime.fromisoformat(value.strip())
    if dt.tzinfo is None:
        raise ValueError(f"{field} timestamp {value!r} must be timezone-aware")
    return dt


def _event_is_insufficient_flex(event: dict[str, Any]) -> bool:
    code = str(event.get("code") or "").strip().upper()
    etype = str(event.get("type") or "").strip().upper()
    return code == "INSUFFICIENT_FLEX" or etype == "INSUFFICIENT_FLEX"


def _simple_level_for_step(
    step: dict[str, Any],
    *,
    insufficient_flex_times: set[str],
) -> int:
    """Map one DT step to an OpenADR 3 ``SIMPLE`` integer level in ``0..3``."""
    step_t = step.get("t")
    if isinstance(step_t, str) and step_t in insufficient_flex_times:
        return 3
    if step.get("heat_alert") is True:
        return 2
    binding = str(step.get("binding_constraint") or "none").strip().lower()
    if binding != "none":
        return 1
    return 0


def _validate_and_sanitize(msg: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(msg, dict):
        raise ValueError("msg must be a dict")
    sanitized, stripped = minimize_pii_payload(msg)
    dt = sanitized.get("dt")
    if not isinstance(dt, dict) or not str(dt.get("id") or "").strip():
        raise ValueError("constraint message must include dt.id")
    horizon = sanitized.get("horizon")
    if not isinstance(horizon, dict):
        raise ValueError("constraint message must include horizon")
    basis = horizon.get("basis")
    if basis not in SUPPORTED_HORIZON_BASES:
        raise ValueError(
            f"unsupported horizon.basis {basis!r}; expected one of {sorted(SUPPORTED_HORIZON_BASES)}"
        )
    steps = sanitized.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("constraint message must include a non-empty steps list")
    return sanitized, stripped


def to_openadr3_event(
    msg: dict[str, Any],
    program_id: str = "dtg-local-doe",
    *,
    sign_chain: AuditChain | None = None,
) -> dict[str, Any]:
    """Convert a DT Guardian constraint message into a PROPOSED OpenADR 3.0/3.1-style event.

    Supports both ``horizon.basis == "rolling_t0"`` and ``horizon.basis == "lookahead"``.
    Inputs are passed through :func:`dtg.data_quality.minimize_pii_payload` before building
    the event so no household/customer PII leaves the distribution transformer. Stripped key
    names are intentionally omitted from the output (only ``pii_stripped_count`` is reported).

    When ``sign_chain`` is provided, a tamper-evident summary record containing the canonical
    SHA-256 of the event payload is appended and ``audit_hash`` / ``audit_seq`` are attached.
    """
    if not isinstance(program_id, str) or not program_id.strip():
        raise ValueError("program_id must be a non-empty string")

    sanitized, stripped = _validate_and_sanitize(msg)
    dt = sanitized["dt"]
    dt_id = str(dt["id"]).strip()
    horizon = sanitized["horizon"]
    basis = str(horizon["basis"])
    steps: list[dict[str, Any]] = sanitized["steps"]
    events: list[dict[str, Any]] = list(sanitized.get("events") or [])

    step_minutes = int(horizon.get("step_minutes") or DEFAULT_STEP_MINUTES)
    if step_minutes < 1:
        raise ValueError(f"horizon.step_minutes must be >= 1, got {step_minutes}")
    duration_iso = f"PT{step_minutes}M"

    start_iso = str(horizon.get("start") or sanitized.get("issued_at") or steps[0]["t"])
    _parse_iso_aware(start_iso, "horizon.start")
    issued_at = str(sanitized.get("issued_at") or start_iso)

    insufficient_flex_times = {
        str(ev["t"])
        for ev in events
        if isinstance(ev, dict) and _event_is_insufficient_flex(ev) and "t" in ev
    }
    has_insufficient_flex = any(isinstance(ev, dict) and _event_is_insufficient_flex(ev) for ev in events)

    payload_descriptors: list[dict[str, Any]] = [
        {"payloadType": "IMPORT_CAPACITY_LIMIT", "units": "KVA"},
    ]
    if has_insufficient_flex:
        payload_descriptors.append({"payloadType": "SIMPLE"})

    intervals: list[dict[str, Any]] = []
    for idx, step in enumerate(steps):
        if not isinstance(step, dict) or "t" not in step:
            raise ValueError(f"step[{idx}] must be a dict containing timestamp 't'")
        step_t = str(step["t"])
        _parse_iso_aware(step_t, f"steps[{idx}].t")
        payloads: list[dict[str, Any]] = []
        kva_cap = step.get("kva_cap")
        if isinstance(kva_cap, int | float) and not isinstance(kva_cap, bool) and math.isfinite(kva_cap):
            payloads.append({"type": "IMPORT_CAPACITY_LIMIT", "values": [float(kva_cap)]})
        if has_insufficient_flex:
            level = _simple_level_for_step(step, insufficient_flex_times=insufficient_flex_times)
            payloads.append({"type": "SIMPLE", "values": [level]})
        intervals.append(
            {
                "id": idx,
                "intervalPeriod": {"start": step_t, "duration": duration_iso},
                "payloads": payloads,
            }
        )

    cim_asset = build_cim_asset_descriptor(dt)
    event_frames = map_events_to_frames(events, dt_id)

    event_payload: dict[str, Any] = {
        "objectType": "EVENT",
        "programID": program_id.strip(),
        "eventName": f"{dt_id}-{basis}-{issued_at}",
        "priority": 1 if has_insufficient_flex else 5,
        "targets": [{"type": "TRANSFORMER", "values": [dt_id]}],
        "intervalPeriod": {"start": start_iso, "duration": duration_iso},
        "payloadDescriptors": payload_descriptors,
        "intervals": intervals,
        "horizon_basis": basis,
        "thermal_state_basis": sanitized.get("thermal_state_basis", "model estimate, not measured"),
        "status": "PROPOSED",
        "proposed_only": True,
        "disclaimer": PROPOSED_DISCLAIMER,
        "cim_asset": cim_asset,
        "event_frames": event_frames,
        "pii_minimized": True,
        "pii_stripped_count": len(stripped),
    }

    if sign_chain is not None:
        if not isinstance(sign_chain, AuditChain):
            raise TypeError("sign_chain must be an AuditChain or None")
        payload_digest = _sha256_hex(event_payload)
        record = sign_chain.append(
            {
                "event_type": "OPENADR3_EVENT_EXPORT",
                "program_id": event_payload["programID"],
                "event_name": event_payload["eventName"],
                "dt_id": dt_id,
                "horizon_basis": basis,
                "issued_at": issued_at,
                "n_intervals": len(intervals),
                "has_insufficient_flex": has_insufficient_flex,
                "proposed_only": True,
                "payload_sha256": payload_digest,
            }
        )
        event_payload["audit_hash"] = record.hash
        event_payload["audit_seq"] = record.seq

    return event_payload


def _encode_active_power_w(watts: float) -> dict[str, int]:
    """Encode active power in watts as IEEE 2030.5 ``ActivePower`` (``value``, ``multiplier``)."""
    if not math.isfinite(watts) or watts < 0:
        raise ValueError(f"active power limit must be finite and non-negative, got {watts!r}")
    value = round(watts)
    multiplier = 0
    while value != 0 and value % 10 == 0 and multiplier < 3:
        value //= 10
        multiplier += 1
    return {"value": int(value), "multiplier": multiplier}


def to_csip_aus_der_controls(msg: dict[str, Any], *, power_factor: float) -> list[dict[str, Any]]:
    """Convert DT ``kva_cap`` steps into CSIP-AUS ``csipaus:opModImpLimW`` DERControl dicts.

    Requires an explicit ``power_factor`` in ``(0, 1]`` so the apparent-to-active power
    assumption (``P_W = kva_cap * 1000 * power_factor``) is never hidden. Note that
    ``ActivePower`` uses base unit **watts (W)**, so ``value * 10**multiplier`` equals
    ``kva_cap * power_factor * 1000`` (equivalently ``(value * 10**multiplier) / 1000`` kW).

    Steps whose ``kva_cap`` is ``None`` or non-finite are skipped. Inputs are sanitized via
    :func:`dtg.data_quality.minimize_pii_payload`.
    """
    if isinstance(power_factor, bool) or not isinstance(power_factor, int | float):
        raise ValueError(f"power_factor must be a number in (0, 1], got {power_factor!r}")
    pf = float(power_factor)
    if not math.isfinite(pf) or pf <= 0.0 or pf > 1.0:
        raise ValueError(f"power_factor must satisfy 0 < power_factor <= 1, got {power_factor!r}")

    sanitized, _ = _validate_and_sanitize(msg)
    dt_id = str(sanitized["dt"]["id"]).strip()
    horizon = sanitized["horizon"]
    step_minutes = int(horizon.get("step_minutes") or DEFAULT_STEP_MINUTES)
    if step_minutes < 1:
        raise ValueError(f"horizon.step_minutes must be >= 1, got {step_minutes}")
    duration_s = step_minutes * _S_PER_MINUTE

    issued_iso = str(sanitized.get("issued_at") or sanitized["steps"][0]["t"])
    creation_time = int(_parse_iso_aware(issued_iso, "issued_at").timestamp())

    controls: list[dict[str, Any]] = []
    for idx, step in enumerate(sanitized["steps"]):
        if not isinstance(step, dict) or "t" not in step:
            raise ValueError(f"step[{idx}] must be a dict containing timestamp 't'")
        kva_cap = step.get("kva_cap")
        if kva_cap is None or isinstance(kva_cap, bool) or not isinstance(kva_cap, int | float):
            continue
        cap = float(kva_cap)
        if not math.isfinite(cap) or cap < 0.0:
            raise ValueError(f"step[{idx}].kva_cap must be finite and non-negative, got {kva_cap!r}")

        step_start = int(_parse_iso_aware(str(step["t"]), f"steps[{idx}].t").timestamp())
        watts = cap * pf * 1000.0
        active_power = _encode_active_power_w(watts)
        mrid_seed = hashlib.sha256(f"{dt_id}:{step_start}:{duration_s}:{pf}".encode()).hexdigest()[:32]

        controls.append(
            {
                "mRID": mrid_seed.upper(),
                "description": f"DT {dt_id} import cap (PROPOSED)",
                "creationTime": creation_time,
                "EventStatus": {
                    "currentStatus": 0,
                    "dateTime": creation_time,
                    "potentiallySuperseded": False,
                },
                "interval": {
                    "start": step_start,
                    "duration": duration_s,
                },
                "DERControlBase": {
                    "csipaus:opModImpLimW": active_power,
                },
                "power_factor_assumption": pf,
                "source_kva_cap": cap,
                "units": "W",
                "proposed_only": True,
                "disclaimer": PROPOSED_DISCLAIMER,
            }
        )
    return controls


class _LoopbackHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve_doe_loopback(payload: dict[str, Any]) -> tuple[ThreadingHTTPServer, int]:
    """Start a loopback-only HTTP server on ``127.0.0.1:0`` serving OpenADR 3 event JSON.

    Endpoints:
    - ``GET /openadr3/v3/events``: returns ``[payload]`` with ``X-DTG-Audit-Hash`` header.
    - ``GET /healthz``: returns ``{"status": "ok", "proposed_only": true, ...}``.

    Starts a daemon thread calling ``serve_forever()``. Callers must stop and release the
    socket with ``server.shutdown()`` followed by ``server.server_close()`` in a ``finally``
    block.
    """
    if not isinstance(payload, dict):
        raise ValueError("payload must be a dict")

    events_body = _canonical_json_bytes([payload])
    health_body = _canonical_json_bytes(
        {
            "status": "ok",
            "service": "dtg-openadr3-loopback",
            "proposed_only": True,
        }
    )
    not_found_body = _canonical_json_bytes({"error": "not_found"})

    raw_audit = payload.get("audit_hash")
    audit_hash = raw_audit if isinstance(raw_audit, str) and raw_audit.strip() else _sha256_hex(payload)

    class _Handler(BaseHTTPRequestHandler):
        def _send_json(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-DTG-Audit-Hash", audit_hash)
            self.send_header("X-DTG-Proposed-Only", "true")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/openadr3/v3/events":
                self._send_json(200, events_body)
            elif path == "/healthz":
                self._send_json(200, health_body)
            else:
                self._send_json(404, not_found_body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = _LoopbackHTTPServer(("127.0.0.1", 0), _Handler)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port
