"""PROPOSED lightweight CIM & IEC 61850-7-420 naming/mapping helpers (stdlib only).

PROPOSED reference adapter — not certified, not a Schneider Electric integration.

Design references (alignment only — NOT certified, NO vendor integration):
- Schneider Electric *Guide to Value-Driven Grid Data Management* (998-2095-09-25-21AR0-EN),
  pp. 26, 84, 102–103, 116 (Asset Framework, Event Frames, interoperability concepts).
- IEC 61968 / IEC 61970 Common Information Model (CIM) placeholder object naming
  (``PowerTransformer``, ``PowerTransformerEnd``, ``VoltageLevel``, ``UsagePoint``).
- IEC 61850-7-420 DER logical-node tags (``DGEN``, ``DBAT``, ``DEVC``).

All functions are pure, offline-first, and depend only on the Python standard library and
:mod:`dtg.data_quality`. MRIDs are deterministic UUIDv5 placeholders derived from ``dt_id`` and
must never be mistaken for authoritative utility asset-registry identifiers.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from typing import Any

from dtg.data_quality import EVENT_FRAME_TAXONOMY

PROPOSED_DISCLAIMER = "PROPOSED reference adapter — not certified, not a Schneider Electric integration"

# Fixed UUID namespace for deterministic placeholder MRIDs (not a registered utility authority).
DTG_CIM_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "urn:dt-guardian:cim:proposed:v0.1")

# Placeholder IEC 61850-7-420 logical-node metadata for distribution-transformer flexibility assets.
IEC_61850_DER_LOGICAL_NODES: tuple[dict[str, str], ...] = (
    {
        "ln_class": "DGEN",
        "standard": "IEC 61850-7-420",
        "role": "Distributed generation / PV inverter aggregate tag (placeholder)",
    },
    {
        "ln_class": "DBAT",
        "standard": "IEC 61850-7-420",
        "role": "Battery energy storage / critical-bus reserve tag (placeholder)",
    },
    {
        "ln_class": "DEVC",
        "standard": "IEC 61850-7-420",
        "role": "DER controller / flexible load aggregation tag (placeholder)",
    },
)

# Mapping from DT Guardian constraint/run event codes & types to canonical EVENT_FRAME_TAXONOMY keys.
_EVENT_TO_FRAME_KEY: dict[str, str] = {
    "INSUFFICIENT_FLEX": "INSUFFICIENT_FLEX",
    "HEAT_ALERT": "OVER_TEMP_RISK",
    "OUTAGE_START": "OUTAGE_IMMINENT",
    "OUTAGE_IMMINENT": "OUTAGE_IMMINENT",
    "METER_FAULT": "DATA_QUALITY_DEGRADED",
    "DATA_QUALITY_DEGRADED": "DATA_QUALITY_DEGRADED",
    "OVER_TEMP_RISK": "OVER_TEMP_RISK",
    "OVER_TEMP": "OVER_TEMP_RISK",
    "THERMAL": "OVER_TEMP_RISK",
    "AGEING": "OVER_TEMP_RISK",
    "VOLTAGE_VIOLATION": "VOLTAGE_VIOLATION",
    "VOLTAGE_HIGH": "VOLTAGE_VIOLATION",
    "VOLTAGE_LOW": "VOLTAGE_VIOLATION",
    "VOLTAGE": "VOLTAGE_VIOLATION",
    "REVERSE_FLOW": "REVERSE_FLOW",
}


@dataclass(frozen=True)
class CimObjectRef:
    """One lightweight CIM placeholder object reference."""

    cim_class: str
    mrid: str
    name: str
    placeholder: bool = True


def _deterministic_mrid(*parts: str) -> str:
    """Return a deterministic ``urn:uuid:...`` placeholder MRID derived from ``parts``."""
    seed = ":".join(parts)
    return f"urn:uuid:{uuid.uuid5(DTG_CIM_NAMESPACE, seed)}"


def _require_dt_id(dt_meta: dict[str, Any]) -> str:
    if not isinstance(dt_meta, dict):
        raise ValueError("dt_meta must be a dict")
    raw = dt_meta.get("id") or dt_meta.get("dt_id")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("dt_meta must contain a non-empty 'id' or 'dt_id' string")
    return raw.strip()


def build_cim_asset_descriptor(dt_meta: dict[str, Any]) -> dict[str, Any]:
    """Map DT metadata to lightweight CIM placeholder MRIDs and IEC 61850-7-420 DER tags.

    Accepts the ``dt`` object from a DT Guardian constraint message (``id``, ``rating_kva``,
    ``hv_kv``, ``lv_kv``, ``cooling``, ``vector_group``, ``thermal_profile``). All MRIDs are
    deterministic UUIDv5 placeholders derived from ``dt_id``.
    """
    dt_id = _require_dt_id(dt_meta)
    rating_kva = dt_meta.get("rating_kva")
    hv_kv = dt_meta.get("hv_kv")
    lv_kv = dt_meta.get("lv_kv")

    transformer = CimObjectRef(
        cim_class="PowerTransformer",
        mrid=_deterministic_mrid("PowerTransformer", dt_id),
        name=dt_id,
    )
    hv_end = {
        **asdict(
            CimObjectRef(
                cim_class="PowerTransformerEnd",
                mrid=_deterministic_mrid("PowerTransformerEnd", dt_id, "1"),
                name=f"{dt_id}-HV",
            )
        ),
        "endNumber": 1,
        "ratedS_kva": float(rating_kva) if isinstance(rating_kva, int | float) else None,
        "ratedU_kv": float(hv_kv) if isinstance(hv_kv, int | float) else None,
    }
    lv_end = {
        **asdict(
            CimObjectRef(
                cim_class="PowerTransformerEnd",
                mrid=_deterministic_mrid("PowerTransformerEnd", dt_id, "2"),
                name=f"{dt_id}-LV",
            )
        ),
        "endNumber": 2,
        "ratedS_kva": float(rating_kva) if isinstance(rating_kva, int | float) else None,
        "ratedU_kv": float(lv_kv) if isinstance(lv_kv, int | float) else None,
    }
    hv_level = {
        **asdict(
            CimObjectRef(
                cim_class="VoltageLevel",
                mrid=_deterministic_mrid("VoltageLevel", dt_id, "HV"),
                name=f"{dt_id}-HV-Level",
            )
        ),
        "nominal_kv": float(hv_kv) if isinstance(hv_kv, int | float) else None,
    }
    lv_level = {
        **asdict(
            CimObjectRef(
                cim_class="VoltageLevel",
                mrid=_deterministic_mrid("VoltageLevel", dt_id, "LV"),
                name=f"{dt_id}-LV-Level",
            )
        ),
        "nominal_kv": float(lv_kv) if isinstance(lv_kv, int | float) else None,
    }
    usage_point = asdict(
        CimObjectRef(
            cim_class="UsagePoint",
            mrid=_deterministic_mrid("UsagePoint", dt_id),
            name=f"{dt_id}-AggregatePoint",
        )
    )

    return {
        "status": "PROPOSED",
        "proposed_only": True,
        "disclaimer": PROPOSED_DISCLAIMER,
        "standards_alignment": ["IEC 61968", "IEC 61970", "IEC 61850-7-420"],
        "mrid_basis": "deterministic UUIDv5 placeholder (not utility master MRID)",
        "dt_id": dt_id,
        "power_transformer": {
            **asdict(transformer),
            "cooling": dt_meta.get("cooling"),
            "vector_group": dt_meta.get("vector_group"),
            "thermal_profile": dt_meta.get("thermal_profile"),
        },
        "power_transformer_ends": [hv_end, lv_end],
        "voltage_levels": {"hv": hv_level, "lv": lv_level},
        "usage_point": usage_point,
        "iec61850_logical_nodes": [dict(node) for node in IEC_61850_DER_LOGICAL_NODES],
    }


def _resolve_frame_key(event: dict[str, Any]) -> str | None:
    """Resolve a DT Guardian constraint event to a key in ``EVENT_FRAME_TAXONOMY``."""
    for field in ("code", "event_frame", "type", "event_type"):
        raw = event.get(field)
        if not isinstance(raw, str) or not raw.strip():
            continue
        candidate = raw.strip().upper()
        if candidate in EVENT_FRAME_TAXONOMY:
            return candidate
        if candidate in _EVENT_TO_FRAME_KEY:
            return _EVENT_TO_FRAME_KEY[candidate]
    return None


def map_events_to_frames(events: list[dict[str, Any]], dt_id: str) -> list[dict[str, Any]]:
    """Convert DT Guardian constraint events into PI-style Event Frames.

    Uses :data:`dtg.data_quality.EVENT_FRAME_TAXONOMY` as the single source of truth for
    templates, asset elements, categories, and severities. Events with no taxonomy mapping
    (for example informational ``OUTAGE_END``) are omitted rather than invented.
    """
    if not isinstance(dt_id, str) or not dt_id.strip():
        raise ValueError("dt_id must be a non-empty string")
    clean_dt_id = dt_id.strip()

    frames: list[dict[str, Any]] = []
    for idx, event in enumerate(events):
        if not isinstance(event, dict):
            continue
        frame_key = _resolve_frame_key(event)
        if frame_key is None:
            continue
        spec = EVENT_FRAME_TAXONOMY[frame_key]
        timestamp = event.get("t") or event.get("timestamp")
        source_type = event.get("type") or event.get("event_type")
        source_code = event.get("code")
        frame_id = _deterministic_mrid(
            "EventFrame",
            clean_dt_id,
            frame_key,
            str(timestamp or ""),
            str(source_type or ""),
            str(source_code or ""),
            str(idx),
        )
        frames.append(
            {
                "frame_id": frame_id,
                "frame_name": frame_key,
                "template": spec["template"],
                "asset_element": spec["asset_element"],
                "asset_path": f"{clean_dt_id}/{spec['asset_element']}",
                "dt_id": clean_dt_id,
                "timestamp": timestamp,
                "category": spec["category"],
                "severity": spec["severity"],
                "source_event_type": source_type,
                "source_code": source_code,
                "action_required": event.get("action_required") or spec["default_action"],
                "explanation": event.get("explanation") or spec["description"],
                "offline_behavior": spec["offline_behavior"],
                "proposed_only": True,
            }
        )
    return frames
