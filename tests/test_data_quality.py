"""Unit tests for DCAM data-quality gates, AuditChain, PII minimization, and Event Frames."""

from __future__ import annotations

import copy
import json

import numpy as np
import pytest

from dtg.data_quality import (
    DENIED_PII_KEYS,
    EVENT_FRAME_TAXONOMY,
    AuditChain,
    QualityThresholds,
    assess_telemetry_quality,
    minimize_pii_payload,
)


def _clean_frame(n: int = 24) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    t = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    oil = 48.0 + 6.0 * np.sin(t)
    amb = 30.0 + 4.0 * np.sin(t - 0.5)
    load = 120.0 + 35.0 * np.sin(t + 0.3)
    volt = 230.0 + 3.0 * np.cos(t)
    return oil, amb, load, volt


class TestAssessTelemetryQuality:
    def test_clean_telemetry_is_normal(self) -> None:
        oil, amb, load, volt = _clean_frame()
        report = assess_telemetry_quality(oil, amb, load, volt)
        assert report.recommended_mode == "normal"
        assert report.flags == ()
        assert report.quarantined_count == 0
        assert not report.quarantined_mask.any()
        assert report.missing_count == 0
        assert report.missing_share == 0.0
        assert not report.zero_crossing_detected
        assert report.event_frame is None

    def test_dtm_248c_oil_spike_quarantined_degraded(self) -> None:
        oil, amb, load, volt = _clean_frame()
        oil[10] = 248.0
        report = assess_telemetry_quality(oil, amb, load, volt)
        assert report.recommended_mode == "degraded_conservative"
        assert report.event_frame == "DATA_QUALITY_DEGRADED"
        assert report.quarantined_mask[10]
        assert report.quarantined_count == 1
        codes = {f.code for f in report.flags}
        assert "OUT_OF_RANGE_OIL" in codes
        assert "ROLLING_MEDIAN_SPIKE" in codes
        assert any("oil_temp_c" in r for r in report.reasons)

    def test_in_range_rolling_median_spike_quarantined(self) -> None:
        oil, amb, load, _ = _clean_frame()
        oil[8] += 15.0  # stays within [5, 100] deg C, but > 8 K from neighbours
        report = assess_telemetry_quality(oil, amb, load)
        assert report.recommended_mode == "degraded_conservative"
        assert report.quarantined_mask[8]
        assert report.quarantined_count == 1
        assert {f.code for f in report.flags} == {"ROLLING_MEDIAN_SPIKE"}

    def test_ambient_and_voltage_out_of_range(self) -> None:
        oil, amb, load, volt = _clean_frame()
        amb[3] = 55.0
        volt[5] = 85.0  # DTM-style < 100 V dropout
        volt[15] = 620.0
        report = assess_telemetry_quality(oil, amb, load, volt)
        assert report.recommended_mode == "degraded_conservative"
        codes = {f.code for f in report.flags}
        assert {"OUT_OF_RANGE_AMBIENT", "LOW_VOLTAGE_DROPOUT", "OUT_OF_RANGE_VOLTAGE"}.issubset(codes)
        assert report.quarantined_mask[3]
        assert report.quarantined_mask[5]
        assert report.quarantined_mask[15]

    def test_voltage_optional_415v_line_to_line_accepted(self) -> None:
        oil, amb, load, _ = _clean_frame()
        volt_ll = 415.0 + 5.0 * np.sin(np.linspace(0.0, 2.0, oil.size))
        report = assess_telemetry_quality(oil, amb, load, volt_ll)
        assert report.recommended_mode == "normal"

    def test_over_half_missing_triggers_hold_last(self) -> None:
        oil, amb, load, _ = _clean_frame(20)
        oil[:11] = np.nan  # 55% missing
        report = assess_telemetry_quality(oil, amb, load)
        assert report.recommended_mode == "hold_last"
        assert report.event_frame == "DATA_QUALITY_DEGRADED"
        assert report.missing_count == 11
        assert report.missing_share == pytest.approx(0.55)
        assert any(f.code == "MISSING_NONFINITE" and f.severity == "hold_last" for f in report.flags)

    def test_moderate_missing_and_inf_triggers_degraded(self) -> None:
        oil, amb, load, _ = _clean_frame(20)
        oil[2] = np.nan
        load[4] = np.inf
        report = assess_telemetry_quality(oil, amb, load)
        assert report.recommended_mode == "degraded_conservative"
        assert report.missing_count == 2
        assert report.quarantined_mask[2]
        assert report.quarantined_mask[4]

    def test_flatline_stuck_sensor_triggers_hold_last(self) -> None:
        oil, amb, load, _ = _clean_frame(24)
        oil[6:14] = 42.0  # 8 consecutive identical samples
        report = assess_telemetry_quality(oil, amb, load, thresholds=QualityThresholds(flatline_window=8))
        assert report.recommended_mode == "hold_last"
        assert report.event_frame == "DATA_QUALITY_DEGRADED"
        assert any(f.code == "FLATLINE_STUCK" and f.field == "oil_temp_c" for f in report.flags)
        assert report.quarantined_mask[6:14].all()

    def test_zero_crossing_net_solar_export_flagged(self) -> None:
        oil, amb, _, _ = _clean_frame(24)
        t = np.linspace(0.0, 2.0 * np.pi, 24, endpoint=False)
        net_export_load = 40.0 * np.sin(t)  # mean ~ 0.0, swings -40 to +40
        report = assess_telemetry_quality(oil, amb, net_export_load)
        assert report.zero_crossing_detected is True
        assert report.recommended_mode == "normal"  # valid export data is warned, not quarantined
        assert report.quarantined_count == 0
        flag = next(f for f in report.flags if f.code == "ZERO_CROSSING_MEAN")
        assert flag.severity == "warning"
        assert flag.field == "load_kva"

    def test_empty_frame_and_mismatched_lengths(self) -> None:
        empty = assess_telemetry_quality([], [], [])
        assert empty.recommended_mode == "hold_last"
        assert empty.n_steps == 0
        with pytest.raises(ValueError, match="lengths must match"):
            assess_telemetry_quality([40.0, 41.0], [30.0], [100.0, 101.0])
        with pytest.raises(ValueError, match="voltage_v length"):
            assess_telemetry_quality([40.0, 41.0], [30.0, 31.0], [100.0, 101.0], [230.0])


class TestAuditChain:
    def _sample_chain(self) -> AuditChain:
        chain = AuditChain()
        chain.append({"event": "FORECAST", "dt_id": "DT-01", "p50_kva": 142.5})
        chain.append({"event": "DISPATCH", "dt_id": "DT-01", "binding_constraint": "thermal"})
        chain.append({"event": "DATA_QUALITY_DEGRADED", "dt_id": "DT-01", "mode": "degraded_conservative"})
        return chain

    def test_valid_chain_and_jsonl_roundtrip(self) -> None:
        empty = AuditChain()
        assert empty.verify() == (True, None)
        assert empty.to_jsonl() == ""
        assert AuditChain.from_jsonl("").verify() == (True, None)

        chain = self._sample_chain()
        assert len(chain) == 3
        assert chain.verify() == (True, None)

        restored = AuditChain.from_jsonl(chain.to_jsonl())
        assert len(restored) == 3
        assert restored.verify() == (True, None)

    def test_caller_mutation_does_not_corrupt_chain(self) -> None:
        chain = AuditChain()
        payload = {"dt_id": "DT-01", "nested": {"k": 1}}
        chain.append(payload)
        payload["nested"]["k"] = 999
        assert chain.records[0].payload["nested"]["k"] == 1
        assert chain.verify() == (True, None)

    def test_tampered_payload_rejected(self) -> None:
        chain = self._sample_chain()
        lines = [json.loads(line) for line in chain.to_jsonl().splitlines()]
        lines[1]["payload"]["binding_constraint"] = "none"
        tampered = AuditChain.from_jsonl("\n".join(json.dumps(row) for row in lines))
        ok, err = tampered.verify()
        assert not ok
        assert err is not None and "hash mismatch" in err

    def test_deleted_row_rejected(self) -> None:
        chain = self._sample_chain()
        lines = chain.to_jsonl().splitlines()
        # Delete middle row
        deleted = AuditChain.from_jsonl("\n".join([lines[0], lines[2]]))
        ok, err = deleted.verify()
        assert not ok
        assert err is not None and "sequence mismatch" in err

        # Delete head row
        deleted_head = AuditChain.from_jsonl("\n".join(lines[1:]))
        ok_head, err_head = deleted_head.verify()
        assert not ok_head
        assert err_head is not None

    def test_reordered_rows_rejected(self) -> None:
        chain = self._sample_chain()
        lines = chain.to_jsonl().splitlines()
        reordered = AuditChain.from_jsonl("\n".join([lines[1], lines[0], lines[2]]))
        ok, err = reordered.verify()
        assert not ok
        assert err is not None

    def test_forged_hash_rejected(self) -> None:
        chain = self._sample_chain()
        lines = [json.loads(line) for line in chain.to_jsonl().splitlines()]
        lines[0]["hash"] = "a" * 64
        forged = AuditChain.from_jsonl("\n".join(json.dumps(row) for row in lines))
        ok, err = forged.verify()
        assert not ok
        assert err is not None and "hash mismatch" in err

    def test_rejects_nan_in_payload(self) -> None:
        chain = AuditChain()
        with pytest.raises(ValueError):
            chain.append({"value": float("nan")})


class TestMinimizePiiPayload:
    def test_preserves_aggregate_dt_fields_and_strips_pii(self) -> None:
        raw = {
            "dt_id": "DT-200-KVA-01",
            "timestamp": "2025-05-15T18:00:00+05:30",
            "kva_cap": 182.4,
            "forecast_kva": {"p10": 120.0, "p50": 145.0, "p90": 168.0},
            "thermal": {"hot_spot_c": 94.2, "top_oil_c": 71.0, "estimated": True},
            "binding_constraint": "thermal",
            "event_frames": ["OVER_TEMP_RISK"],
            "provenance": {"generator": "dtg", "synthetic_loads": True},
            "quality_mode": "normal",
            "home_id": "H-001",
            "meter_id": "SM-99182",
            "Customer_Name": "Asha Devi",
            "phone": "+91-9000000000",
            "address": "12 Gandhi Nagar",
            "per_home_kw": {"H-001": 2.4},
            "feeder_homes": ["H-001", "H-002"],
            "unknown_extra_field": "drop-me",
            "details": {
                "code": "INSUFFICIENT_FLEX",
                "meter_id": "nested-secret",
                "email": "user@example.com",
            },
        }
        snapshot = copy.deepcopy(raw)
        sanitized, stripped = minimize_pii_payload(raw)

        assert raw == snapshot  # original untouched
        assert sanitized == {
            "dt_id": "DT-200-KVA-01",
            "timestamp": "2025-05-15T18:00:00+05:30",
            "kva_cap": 182.4,
            "forecast_kva": {"p10": 120.0, "p50": 145.0, "p90": 168.0},
            "thermal": {"hot_spot_c": 94.2, "top_oil_c": 71.0, "estimated": True},
            "binding_constraint": "thermal",
            "event_frames": ["OVER_TEMP_RISK"],
            "provenance": {"generator": "dtg", "synthetic_loads": True},
            "quality_mode": "normal",
            "details": {"code": "INSUFFICIENT_FLEX"},
        }
        assert set(stripped) == {
            "Customer_Name",
            "address",
            "details.email",
            "details.meter_id",
            "feeder_homes",
            "home_id",
            "meter_id",
            "per_home_kw",
            "phone",
            "unknown_extra_field",
        }

    def test_refuses_denied_pii_in_extra_allowlist(self) -> None:
        for forbidden in ("home_id", "METER_ID", "phone"):
            assert forbidden.lower() in DENIED_PII_KEYS
            with pytest.raises(ValueError, match="denied PII key"):
                minimize_pii_payload({"dt_id": "DT-1"}, extra_allowlist=[forbidden])


class TestEventFrameTaxonomy:
    def test_required_event_frames_present_and_well_formed(self) -> None:
        required_frames = {
            "OVER_TEMP_RISK",
            "VOLTAGE_VIOLATION",
            "REVERSE_FLOW",
            "OUTAGE_IMMINENT",
            "INSUFFICIENT_FLEX",
            "DATA_QUALITY_DEGRADED",
        }
        assert required_frames.issubset(EVENT_FRAME_TAXONOMY)

        required_fields = {
            "template",
            "asset_element",
            "category",
            "severity",
            "trigger",
            "source_signals",
            "default_action",
            "offline_behavior",
            "description",
        }
        for name, spec in EVENT_FRAME_TAXONOMY.items():
            assert required_fields.issubset(spec), f"{name} missing fields"
            assert spec["severity"] in {"info", "warning", "critical"}
            assert spec["template"].startswith("DTG.")
            assert len(spec["source_signals"]) >= 1
            for text_key in ("asset_element", "category", "trigger", "default_action", "offline_behavior"):
                assert isinstance(spec[text_key], str) and spec[text_key].strip()
