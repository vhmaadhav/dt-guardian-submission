"""Tests for PROPOSED OpenADR 3, CSIP-AUS, and CIM/Event-Frame reference adapters."""

from __future__ import annotations

import copy
import json
import urllib.error
import urllib.request
from datetime import datetime

import pytest

from dtg.data_quality import EVENT_FRAME_TAXONOMY, AuditChain
from dtg.interface.cim_map import (
    PROPOSED_DISCLAIMER,
    build_cim_asset_descriptor,
    map_events_to_frames,
)
from dtg.interface.openadr3_adapter import (
    _sha256_hex,
    serve_doe_loopback,
    to_csip_aus_der_controls,
    to_openadr3_event,
)


def _sample_constraint_msg(*, basis: str = "rolling_t0", with_insufficient_flex: bool = True) -> dict:
    events = [
        {
            "t": "2025-05-15T18:15:00+05:30",
            "type": "HEAT_ALERT",
            "category": "demand_response",
            "code": None,
            "action_required": "shed_or_shift_request",
            "explanation": "Heat-alert day (level orange, source manual).",
        },
        {
            "t": "2025-05-15T18:45:00+05:30",
            "type": "OUTAGE_START",
            "category": "supply",
            "code": None,
            "action_required": "operator_review",
            "explanation": "Upstream supply interrupted (60 min).",
        },
        {
            "t": "2025-05-15T18:45:00+05:30",
            "type": "OUTAGE_END",
            "category": "supply",
            "code": None,
            "action_required": "none",
            "explanation": "Upstream supply restored.",
        },
    ]
    if with_insufficient_flex:
        events.insert(
            1,
            {
                "t": "2025-05-15T18:15:00+05:30",
                "type": "ESCALATION",
                "category": "escalation",
                "code": "INSUFFICIENT_FLEX",
                "action_required": "reinforcement_review",
                "explanation": "Available flexibility could not hold DT loading at or below the kVA cap.",
                "details": {"actual_kva": 170.0, "headroom_kva": 166.5},
            },
        )
    return {
        "schema_version": "0.1.0",
        "message_type": "dt_constraint",
        "status": "PROPOSED",
        "dt": {
            "id": "DT-IND-042",
            "rating_kva": 200.0,
            "hv_kv": 11.0,
            "lv_kv": 0.433,
            "cooling": "ONAN",
            "vector_group": "Dyn11",
            "thermal_profile": "iec_60076_7",
        },
        "issued_at": "2025-05-15T18:00:00+05:30",
        "horizon": {
            "step_minutes": 15,
            "n_steps": 4,
            "start": "2025-05-15T18:00:00+05:30",
            "end": "2025-05-15T19:00:00+05:30",
            "basis": basis,
        },
        "thermal_state_basis": "model estimate, not measured",
        "steps": [
            {
                "t": "2025-05-15T18:00:00+05:30",
                "kva_cap": 190.5,
                "kva_cap_thermal": 190.5,
                "forecast_kva": {"p10": 140.0, "p50": 150.0, "p90": 165.0},
                "thermal": {"hot_spot_c": 80.25, "top_oil_c": 60.5, "estimated": True},
                "binding_constraint": "none",
                "supply_available": True,
                "heat_alert": False,
            },
            {
                "t": "2025-05-15T18:15:00+05:30",
                "kva_cap": 166.5,
                "kva_cap_thermal": 185.0,
                "forecast_kva": {"p10": 155.0, "p50": 165.0, "p90": 175.0},
                "thermal": {"hot_spot_c": 88.0, "top_oil_c": 66.0, "estimated": True},
                "binding_constraint": "thermal",
                "supply_available": True,
                "heat_alert": True,
            },
            {
                "t": "2025-05-15T18:30:00+05:30",
                "kva_cap": 150.0,
                "kva_cap_thermal": 150.0,
                "forecast_kva": {"p10": 135.0, "p50": 145.0, "p90": 155.0},
                "thermal": {"hot_spot_c": 82.0, "top_oil_c": 63.0, "estimated": True},
                "binding_constraint": "thermal",
                "supply_available": True,
                "heat_alert": False,
            },
            {
                "t": "2025-05-15T18:45:00+05:30",
                "kva_cap": None,
                "kva_cap_thermal": None,
                "forecast_kva": {"p10": 120.0, "p50": 130.0, "p90": 140.0},
                "thermal": {"hot_spot_c": None, "top_oil_c": None, "estimated": True},
                "binding_constraint": "none",
                "supply_available": False,
                "heat_alert": False,
            },
        ],
        "events": events,
        "provenance": {"synthetic_loads": True, "controller": "dt_guardian"},
    }


@pytest.mark.parametrize("basis", ["rolling_t0", "lookahead"])
def test_to_openadr3_event_supports_both_bases(basis):
    msg = _sample_constraint_msg(basis=basis, with_insufficient_flex=True)
    event = to_openadr3_event(msg, program_id="dtg-test-prog")

    assert event["objectType"] == "EVENT"
    assert event["programID"] == "dtg-test-prog"
    assert event["horizon_basis"] == basis
    assert event["proposed_only"] is True
    assert event["disclaimer"] == PROPOSED_DISCLAIMER
    assert event["intervalPeriod"] == {"start": "2025-05-15T18:00:00+05:30", "duration": "PT15M"}

    descriptors = event["payloadDescriptors"]
    assert {"payloadType": "IMPORT_CAPACITY_LIMIT", "units": "KVA"} in descriptors
    assert {"payloadType": "SIMPLE"} in descriptors

    intervals = event["intervals"]
    assert len(intervals) == 4
    assert intervals[0]["payloads"] == [
        {"type": "IMPORT_CAPACITY_LIMIT", "values": [190.5]},
        {"type": "SIMPLE", "values": [0]},
    ]
    assert intervals[1]["payloads"] == [
        {"type": "IMPORT_CAPACITY_LIMIT", "values": [166.5]},
        {"type": "SIMPLE", "values": [3]},
    ]
    assert intervals[2]["payloads"] == [
        {"type": "IMPORT_CAPACITY_LIMIT", "values": [150.0]},
        {"type": "SIMPLE", "values": [1]},
    ]
    # None kva_cap step omits IMPORT_CAPACITY_LIMIT rather than emitting null
    assert intervals[3]["payloads"] == [{"type": "SIMPLE", "values": [0]}]


def test_to_openadr3_event_without_insufficient_flex_omits_simple():
    msg = _sample_constraint_msg(with_insufficient_flex=False)
    event = to_openadr3_event(msg)
    assert event["payloadDescriptors"] == [{"payloadType": "IMPORT_CAPACITY_LIMIT", "units": "KVA"}]
    assert all(p["type"] == "IMPORT_CAPACITY_LIMIT" for iv in event["intervals"] for p in iv["payloads"])
    assert event["priority"] == 5


def test_to_openadr3_event_rejects_invalid_basis():
    msg = _sample_constraint_msg(basis="invalid_basis")
    with pytest.raises(ValueError, match="unsupported horizon.basis"):
        to_openadr3_event(msg)


def test_pii_stripping_removes_all_household_fields():
    msg = _sample_constraint_msg()
    msg["home_id"] = "HOME-SECRET-99"
    msg["customer_name"] = "Asha Rao"
    msg["steps"][0]["per_home_kw"] = {"H1": 3.4, "H2": 1.2}
    msg["events"][0]["details"] = {
        "home_id": "HOME-42",
        "customer_name": "Ravi Kumar",
        "per_home_kw": [2.5, 4.1],
    }

    event = to_openadr3_event(msg)
    serialized = json.dumps(event)

    for forbidden in (
        "home_id",
        "customer_name",
        "per_home_kw",
        "HOME-SECRET-99",
        "Asha Rao",
        "HOME-42",
        "Ravi Kumar",
    ):
        assert forbidden not in serialized

    assert event["pii_minimized"] is True
    assert event["pii_stripped_count"] >= 5


def test_csip_aus_der_controls_math_and_validation():
    msg = _sample_constraint_msg()
    pf = 0.9
    controls = to_csip_aus_der_controls(msg, power_factor=pf)

    # Step 3 has kva_cap=None so only 3 DERControls are emitted.
    assert len(controls) == 3
    expected_caps = [190.5, 166.5, 150.0]
    for ctrl, cap, step in zip(controls, expected_caps, msg["steps"][:3], strict=True):
        ap = ctrl["DERControlBase"]["csipaus:opModImpLimW"]
        watts = ap["value"] * (10 ** ap["multiplier"])
        assert isinstance(ap["value"], int)
        assert isinstance(ap["multiplier"], int)
        # ActivePower is in W: kva_cap * pf * 1000 == value * 10**multiplier
        assert watts == pytest.approx(cap * pf * 1000.0)
        assert ctrl["interval"]["duration"] == 900
        assert ctrl["interval"]["start"] == int(datetime.fromisoformat(step["t"]).timestamp())
        assert ctrl["power_factor_assumption"] == pf
        assert ctrl["proposed_only"] is True
        assert ctrl["units"] == "W"

    # Reject invalid power factors loudly.
    for bad_pf in (0.0, -0.5, 1.01, float("nan"), float("inf"), True):
        with pytest.raises(ValueError, match="power_factor"):
            to_csip_aus_der_controls(msg, power_factor=bad_pf)


def test_audit_chain_signing_and_tamper_detection():
    msg = _sample_constraint_msg()
    chain = AuditChain()
    event = to_openadr3_event(msg, sign_chain=chain)

    assert len(chain) == 1
    assert event["audit_seq"] == 0
    assert event["audit_hash"] == chain.records[0].hash
    ok, err = chain.verify()
    assert ok is True and err is None

    # Recorded payload_sha256 matches the event without audit envelope fields.
    unsigned_view = {k: v for k, v in event.items() if k not in {"audit_hash", "audit_seq"}}
    assert chain.records[0].payload["payload_sha256"] == _sha256_hex(unsigned_view)

    # Tampering with serialized chain JSONL must fail verification.
    tampered_jsonl = chain.to_jsonl().replace("DT-IND-042", "DT-TAMPERED")
    tampered_chain = AuditChain.from_jsonl(tampered_jsonl)
    ok_bad, err_bad = tampered_chain.verify()
    assert ok_bad is False
    assert err_bad is not None and "hash mismatch" in err_bad


def test_cim_map_deterministic_mrids_and_event_frames():
    dt_meta = _sample_constraint_msg()["dt"]
    desc_a = build_cim_asset_descriptor(dt_meta)
    desc_b = build_cim_asset_descriptor(copy.deepcopy(dt_meta))
    desc_other = build_cim_asset_descriptor({**dt_meta, "id": "DT-IND-999"})

    assert desc_a == desc_b
    assert desc_a["proposed_only"] is True
    assert desc_a["disclaimer"] == PROPOSED_DISCLAIMER
    assert desc_a["power_transformer"]["mrid"].startswith("urn:uuid:")
    assert desc_a["power_transformer"]["mrid"] != desc_other["power_transformer"]["mrid"]
    assert len(desc_a["power_transformer_ends"]) == 2
    assert desc_a["usage_point"]["cim_class"] == "UsagePoint"
    assert desc_a["voltage_levels"]["hv"]["nominal_kv"] == 11.0
    assert desc_a["voltage_levels"]["lv"]["nominal_kv"] == 0.433
    assert {ln["ln_class"] for ln in desc_a["iec61850_logical_nodes"]} == {"DGEN", "DBAT", "DEVC"}

    events = _sample_constraint_msg()["events"]
    frames = map_events_to_frames(events, "DT-IND-042")
    frame_names = [f["frame_name"] for f in frames]
    # HEAT_ALERT -> OVER_TEMP_RISK, INSUFFICIENT_FLEX -> INSUFFICIENT_FLEX, OUTAGE_START -> OUTAGE_IMMINENT
    assert frame_names == ["OVER_TEMP_RISK", "INSUFFICIENT_FLEX", "OUTAGE_IMMINENT"]
    for frame in frames:
        spec = EVENT_FRAME_TAXONOMY[frame["frame_name"]]
        assert frame["template"] == spec["template"]
        assert frame["asset_element"] == spec["asset_element"]
        assert frame["severity"] == spec["severity"]
        assert frame["frame_id"].startswith("urn:uuid:")
        assert frame["proposed_only"] is True


def test_serve_doe_loopback_endpoints_and_audit_header():
    msg = _sample_constraint_msg()
    chain = AuditChain()
    event = to_openadr3_event(msg, sign_chain=chain)

    server, port = serve_doe_loopback(event)
    try:
        assert server.server_address[0] == "127.0.0.1"
        base = f"http://127.0.0.1:{port}"

        with urllib.request.urlopen(f"{base}/healthz", timeout=5) as resp:
            assert resp.status == 200
            assert resp.headers["X-DTG-Audit-Hash"] == event["audit_hash"]
            health = json.loads(resp.read().decode("utf-8"))
            assert health["status"] == "ok"
            assert health["proposed_only"] is True

        with urllib.request.urlopen(f"{base}/openadr3/v3/events", timeout=5) as resp:
            assert resp.status == 200
            assert resp.headers["X-DTG-Audit-Hash"] == event["audit_hash"]
            assert resp.headers["X-DTG-Proposed-Only"] == "true"
            body = json.loads(resp.read().decode("utf-8"))
            assert isinstance(body, list) and len(body) == 1
            assert body[0]["programID"] == "dtg-local-doe"
            assert body[0]["audit_hash"] == event["audit_hash"]

        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base}/nonexistent", timeout=5)
        assert exc_info.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
