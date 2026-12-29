"""Unit and CLI smoke tests for ``dtg.network.feeder_analytics``."""

from __future__ import annotations

import copy
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from dtg.config import load_assumptions, repo_root
from dtg.data_quality import EVENT_FRAME_TAXONOMY
from dtg.network.feeder_analytics import (
    SEGMENT_APPROACHING,
    SEGMENT_BELOW,
    SEGMENT_BRIDGE,
    TIER_0_LABEL,
    TIER_1_LABEL,
    TIER_12_LABEL,
    aggregate_feeder,
    classify_segment,
    compute_dt_row_from_arrays,
    lookup_grid_co2_factor,
    lv_line_loss_proxy_kw,
    recommend_tier,
)
from dtg.simulator.network import VoltageModel


def _cfg() -> dict:
    return copy.deepcopy(load_assumptions())


class TestSegmentationAndTiers:
    @pytest.mark.parametrize(
        ("peak_pu", "expected_segment", "expected_tier"),
        [
            (0.0, SEGMENT_BELOW, TIER_0_LABEL),
            (0.7999, SEGMENT_BELOW, TIER_0_LABEL),
            (0.80, SEGMENT_APPROACHING, TIER_1_LABEL),
            (0.85, SEGMENT_APPROACHING, TIER_1_LABEL),
            (0.90, SEGMENT_APPROACHING, TIER_1_LABEL),
            (0.9001, SEGMENT_BRIDGE, TIER_12_LABEL),
            (1.50, SEGMENT_BRIDGE, TIER_12_LABEL),
        ],
    )
    def test_segment_and_tier_boundaries(
        self, peak_pu: float, expected_segment: str, expected_tier: str
    ) -> None:
        seg = classify_segment(peak_pu)
        assert seg == expected_segment
        assert recommend_tier(seg) == expected_tier

    def test_non_finite_peak_raises(self) -> None:
        with pytest.raises(ValueError, match="finite"):
            classify_segment(float("nan"))


class TestLossesAndMonotonicity:
    def test_copper_and_lv_proxy_losses_are_monotonic_in_load(self) -> None:
        cfg = _cfg()
        low = compute_dt_row_from_arrays(
            dt_id="DT-LOW",
            p_kw=np.full(4, 60.0),
            q_kvar=np.full(4, 20.0),
            kva_pu=np.full(4, 0.35),
            ambient_c=np.full(4, 35.0),
            hot_spot_c=np.full(4, 70.0),
            cfg=cfg,
        )
        mid = compute_dt_row_from_arrays(
            dt_id="DT-MID",
            p_kw=np.full(4, 150.0),
            q_kvar=np.full(4, 50.0),
            kva_pu=np.full(4, 0.85),
            ambient_c=np.full(4, 35.0),
            hot_spot_c=np.full(4, 95.0),
            cfg=cfg,
        )
        high = compute_dt_row_from_arrays(
            dt_id="DT-HIGH",
            p_kw=np.full(4, 240.0),
            q_kvar=np.full(4, 80.0),
            kva_pu=np.full(4, 1.30),
            ambient_c=np.full(4, 35.0),
            hot_spot_c=np.full(4, 130.0),
            cfg=cfg,
        )
        assert 0.0 < low.dt_copper_loss_kwh < mid.dt_copper_loss_kwh < high.dt_copper_loss_kwh
        assert 0.0 < low.lv_line_loss_proxy_kwh < mid.lv_line_loss_proxy_kwh < high.lv_line_loss_proxy_kwh
        assert high.total_loss_proxy_kwh == pytest.approx(
            high.dt_copper_loss_kwh + high.lv_line_loss_proxy_kwh
        )
        assert "not OpenDSS" in high.lv_loss_method
        assert "not OpenDSS" in high.hosting_method

    def test_lv_loss_proxy_matches_resistance_scaling(self) -> None:
        cfg = _cfg()
        vmodel = VoltageModel.from_config(cfg)
        p = np.array([100.0, -50.0])
        q = np.array([30.0, 10.0])
        loss_1 = lv_line_loss_proxy_kw(p, q, vmodel)
        loss_2 = lv_line_loss_proxy_kw(2.0 * p, 2.0 * q, vmodel)
        np.testing.assert_allclose(loss_2, 4.0 * loss_1)


class TestVoltageViolationsAndEventFrames:
    def test_voltage_violation_minutes_and_all_event_frames(self) -> None:
        cfg = _cfg()
        row = compute_dt_row_from_arrays(
            dt_id="DT-STRESS",
            p_kw=np.array([320.0, 320.0, -20.0, 100.0]),
            q_kvar=np.array([150.0, 150.0, 0.0, 20.0]),
            kva_pu=np.array([1.6, 1.6, 0.2, 0.5]),
            ambient_c=np.full(4, 42.0),
            hot_spot_c=np.array([125.0, 118.0, 70.0, 80.0]),
            cfg=cfg,
            v_proxy_min_pu=np.array([0.92, 0.96, 0.99, 0.97]),
            v_proxy_max_pu=np.array([1.01, 1.07, 1.02, 1.00]),
            insufficient_flex_count=2,
            baseline_peak_kva=360.0,
        )
        # Step 0 violates low (<0.94), step 1 violates high (>1.06) -> 2 * 15 min = 30 min.
        assert row.voltage_violation_min == pytest.approx(30.0)
        assert row.v_min_pu == pytest.approx(0.92)
        assert row.v_max_pu == pytest.approx(1.07)
        assert set(row.event_frame_codes) == {
            "OVER_TEMP_RISK",
            "VOLTAGE_VIOLATION",
            "REVERSE_FLOW",
            "INSUFFICIENT_FLEX",
        }
        for frame in row.event_frames:
            assert frame.code in EVENT_FRAME_TAXONOMY
            assert frame.template == EVENT_FRAME_TAXONOMY[frame.code]["template"]

    def test_co2_is_none_when_config_has_no_sourced_leaf(self) -> None:
        cfg = _cfg()
        factor, reason = lookup_grid_co2_factor(cfg)
        assert factor is None
        assert "config/assumptions.yaml" in reason
        row = compute_dt_row_from_arrays(
            dt_id="DT-CO2",
            p_kw=np.full(4, 100.0),
            q_kvar=np.full(4, 20.0),
            kva_pu=np.full(4, 0.55),
            ambient_c=np.full(4, 30.0),
            hot_spot_c=np.full(4, 70.0),
            cfg=cfg,
        )
        assert row.co2_avoided_kg is None
        assert "config/assumptions.yaml" in row.co2_reason


class TestAggregateFeederAndTriage:
    def test_triage_order_and_paired_deltas(self) -> None:
        cfg = _cfg()
        base_light = compute_dt_row_from_arrays(
            dt_id="DT-LIGHT",
            p_kw=np.full(4, 100.0),
            q_kvar=np.full(4, 20.0),
            kva_pu=np.full(4, 0.60),
            ambient_c=np.full(4, 32.0),
            hot_spot_c=np.full(4, 75.0),
            cfg=cfg,
        )
        base_approach = compute_dt_row_from_arrays(
            dt_id="DT-APP",
            p_kw=np.full(4, 160.0),
            q_kvar=np.full(4, 40.0),
            kva_pu=np.full(4, 0.85),
            ambient_c=np.full(4, 38.0),
            hot_spot_c=np.full(4, 95.0),
            cfg=cfg,
        )
        base_bridge = compute_dt_row_from_arrays(
            dt_id="DT-BR",
            p_kw=np.full(4, 280.0),
            q_kvar=np.full(4, 90.0),
            kva_pu=np.full(4, 1.45),
            ambient_c=np.full(4, 42.0),
            hot_spot_c=np.full(4, 140.0),
            cfg=cfg,
            v_proxy_min_pu=np.full(4, 0.91),
            v_proxy_max_pu=np.full(4, 1.00),
        )
        managed_bridge = compute_dt_row_from_arrays(
            dt_id="DT-BR",
            p_kw=np.full(4, 220.0),
            q_kvar=np.full(4, 70.0),
            kva_pu=np.full(4, 1.15),
            ambient_c=np.full(4, 42.0),
            hot_spot_c=np.full(4, 118.0),
            cfg=cfg,
            v_proxy_min_pu=np.full(4, 0.95),
            v_proxy_max_pu=np.full(4, 1.00),
            baseline_peak_kva=base_bridge.peak_kva,
        )
        managed_approach = compute_dt_row_from_arrays(
            dt_id="DT-APP",
            p_kw=np.full(4, 140.0),
            q_kvar=np.full(4, 35.0),
            kva_pu=np.full(4, 0.78),
            ambient_c=np.full(4, 38.0),
            hot_spot_c=np.full(4, 88.0),
            cfg=cfg,
            baseline_peak_kva=base_approach.peak_kva,
        )
        summary = aggregate_feeder(
            [base_light, managed_approach, managed_bridge],
            baseline_rows=[base_light, base_approach, base_bridge],
        )
        assert summary.triage_order[0] == "DT-BR"
        assert summary.triage_order[-1] == "DT-LIGHT"
        assert summary.total_loss_saving_kwh is not None and summary.total_loss_saving_kwh > 0.0
        assert summary.voltage_violation_delta_min == pytest.approx(-60.0)
        assert summary.voltage_violation_reduction_min == pytest.approx(60.0)
        assert summary.hosting_headroom_uplift_kw > 0.0
        assert summary.co2_avoided_kg is None


def test_cli_writer_smoke(tmp_path: Path) -> None:
    out_dir = tmp_path / "feeder_out"
    cmd = [
        sys.executable,
        str(repo_root() / "scripts" / "eval_feeder_stress.py"),
        "--controllers",
        "no_control",
        "--days",
        "1",
        "--out",
        str(out_dir),
    ]
    proc = subprocess.run(cmd, cwd=repo_root(), capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr

    csv_path = out_dir / "feeder_stress.csv"
    md_path = out_dir / "feeder_stress.md"
    manifest_path = out_dir / "manifest.json"
    assert csv_path.exists() and md_path.exists() and manifest_path.exists()

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["synthetic"] is True
    assert manifest["hide_future_outages"] is True
    assert hashlib.sha256(csv_path.read_bytes()).hexdigest() == manifest["csv_sha256"]

    md_text = md_path.read_text(encoding="utf-8")
    assert "SYNTHETIC" in md_text
    assert "lumped radial proxy (not OpenDSS)" in md_text

    with csv_path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 4
    assert {r["dt_id"] for r in rows} == {"DT-1", "DT-2", "DT-3", "DT-4"}
    assert all(r["co2_avoided_kg"] == "" for r in rows)
