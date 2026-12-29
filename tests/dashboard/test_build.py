"""Offline replay dashboard: builds from a tiny hand-made run directory, with no network references."""

import json
import re

import numpy as np
import pandas as pd
import pytest

from dtg.dashboard.build import build_dashboard, main

PANELS = ("panel-loading", "panel-thermal", "panel-flex", "panel-critical", "panel-kpis", "panel-events")
COLUMNS = (
    "ambient_c,ambient_fc_c,pv_kw,dt_p_kw,dt_q_kvar,dt_kva,dt_kva_pu,top_oil_c,hot_spot_c,rel_ageing,"
    "loss_of_life_h,headroom_kva,headroom_kva_applied,fc_p10_kva,fc_p50_kva,fc_p90_kva,tod_price_inr_kwh,"
    "supply_available,heat_alert,bess_soc,bess_p_kw,critical_served_kw,critical_unserved_kw,curtailed_kw,"
    "shifted_kw,v_min_pu,v_max_pu,losses_kw,v_proxy_max_pu,v_proxy_min_pu,reverse_flow_kw,binding_constraint,"
    "unserved_kw,bau_kva,bau_p_kw,ev_kw,flex_kw,solver_status"
).split(",")


def leaf(v):
    return {"value": v, "unit": "-", "source": "test fixture"}


def make_run(root, *, kva_scale=1.0, controller="dt_guardian", synthetic=True, hot_limit=111.0, empty=()):
    root.mkdir(parents=True)
    n = 8
    index = pd.date_range("2025-05-15 18:00", periods=n, freq="15min", tz="Asia/Kolkata")
    rng = np.arange(n, dtype=float)
    data = {c: np.full(n, np.nan) for c in COLUMNS}
    kva = (150 + 10 * rng) * kva_scale
    data.update(
        ambient_c=38 - 0.2 * rng,
        ambient_fc_c=38 - 0.2 * rng,
        pv_kw=np.zeros(n),
        dt_kva=kva,
        dt_kva_pu=kva / 200,
        top_oil_c=70 + rng,
        hot_spot_c=90 + 2 * rng,
        rel_ageing=0.2 + 0.01 * rng,
        loss_of_life_h=0.05 * (rng + 1),
        headroom_kva=np.full(n, 180.0),
        headroom_kva_applied=np.full(n, 180.0),
        fc_p10_kva=kva - 5,
        fc_p50_kva=kva,
        fc_p90_kva=kva + 5,
        bess_soc=np.linspace(0.9, 0.5, n),
        bess_p_kw=np.full(n, 5.0),
        critical_served_kw=np.full(n, 8.0),
        critical_unserved_kw=np.zeros(n),
        curtailed_kw=np.where(rng > 4, 3.0, 0.0),
        shifted_kw=np.where(rng > 3, 2.0, 0.0),
        unserved_kw=np.zeros(n),
        bau_kva=kva + 10,
        ev_kw=np.full(n, 4.0),
        flex_kw=np.full(n, 6.0),
    )
    frame = pd.DataFrame(data, index=index.rename("timestamp"))
    frame["supply_available"] = [True] * 5 + [False, False, True]
    frame["heat_alert"] = False
    frame["binding_constraint"] = "thermal"
    frame["solver_status"] = "optimal"
    for col in empty:
        frame[col] = np.nan
    frame.to_csv(root / "timeseries.csv")
    events = [
        {"payload": {"synthetic_loads": synthetic}, "t": "2025-05-15T18:00:00+05:30", "type": "BLOCK_START"},
        {
            "payload": {
                "load_id": "EV-01",
                "kind": "shift",
                "kw": -3.3,
                "tier": "T3",
                "why": "<script>alert(1)</script> peak ahead",
                "realised_kw": -3.3,
            },
            "t": "2025-05-15T18:45:00+05:30",
            "type": "ACTION",
        },
        {
            "payload": {"code": "INSUFFICIENT_FLEX", "message": "realised DT kVA exceeds applied headroom"},
            "t": "2025-05-15T19:00:00+05:30",
            "type": "ESCALATION",
        },
    ]
    (root / "events.jsonl").write_text("".join(json.dumps(e, sort_keys=True) + "\n" for e in events))
    summary = {
        "label": "quick summary",
        "synthetic_loads": synthetic,
        "peak_kva": float(kva.max()),
        "peak_pu": float(kva.max() / 200),
        "max_hot_spot_c": 104.0,
        "loss_of_life_h": 0.4,
        "critical_unserved_kwh": 0.0,
        "curtailed_kwh": 2.25,
        "shifted_kwh": 2.0,
        "ev_completion_pct": None,
        "hours_above_120c": 0.0,
    }
    (root / "summary.json").write_text(json.dumps(summary))
    criterion = {"normal_top_oil_max_c": leaf(105.0)}
    if hot_limit is not None:
        criterion["normal_hot_spot_max_c"] = leaf(hot_limit)
    manifest = {
        "scenario": {
            "name": "fixture",
            "variant": "DT-REF",
            "description": "hand-built test fixture",
            "days": {"synthetic": {"tmax": 44, "tmin": 30, "n": 1}},
            "controller": {"name": controller},
        },
        "seed": 1,
        "git_sha": "0123456789abcdef",
        "git_dirty": False,
        "config_sha256": "f" * 64,
        "controller": controller,
        "controller_label": controller,
        "headroom_quantile": 0.9,
        "resolved_config": {
            "transformer": {
                "id": leaf("DT-TEST"),
                "rating_kva": leaf(200),
                "thermal_profile": leaf("is1180_eel2_200kva"),
            },
            "thermal_criterion": criterion,
            "dispatch": {"fairness_min_curtailment_kwh": leaf(1.0)},
        },
    }
    (root / "manifest.json").write_text(json.dumps(manifest))
    pd.DataFrame(
        {
            "load_id": ["HH-1-AC", "HH-2-AC"],
            "tier": ["T2", "T2"],
            "curtailed_min": [30.0, 15.0],
            "curtailed_kwh": [1.5, 0.75],
            "max_continuous_min": [30.0, 15.0],
            "max_daily_min": [30.0, 15.0],
        }
    ).to_csv(root / "curtailment_by_load.csv", index=False)
    return root


@pytest.fixture
def run_dir(tmp_path):
    return make_run(tmp_path / "run")


def embedded_data(page):
    match = re.search(r'<script type="application/json" id="dtg-data">(.*?)</script>', page, re.S)
    assert match
    return json.loads(match.group(1))


def test_builds_with_every_panel_and_banner(run_dir):
    page = build_dashboard(run_dir)
    for pid in PANELS:
        assert f'id="{pid}"' in page
    assert 'id="panel-compare"' not in page
    assert "SIMULATED — synthetic loads; synthetic design-day weather; not field data" in page
    assert 'id="synthetic-banner"' in page
    assert "DT-TEST" in page and "dt_guardian" in page and "run" in page
    assert 'id="cursor"' in page and 'id="play"' in page


def test_no_external_urls(run_dir, tmp_path):
    base = make_run(tmp_path / "base", controller="no_control")
    for page in (build_dashboard(run_dir), build_dashboard(run_dir, base)):
        assert not re.search(r"""(?:src|href)\s*=\s*["']?\s*(?:https?:)?//""", page, re.I)
        assert "http://" not in page and "https://" not in page
        assert "@import" not in page


def test_hot_spot_limit_comes_from_config(run_dir, tmp_path):
    page = build_dashboard(run_dir)
    assert "hot-spot limit 111 °C" in page
    assert "thermal_criterion.normal_hot_spot_max_c" in page
    assert "hot-spot limit 120" not in page
    missing = make_run(tmp_path / "nolimit", hot_limit=None)
    assert "No hot-spot limit found in the run manifest" in build_dashboard(missing)


def test_banner_follows_synthetic_flag(tmp_path):
    page = build_dashboard(make_run(tmp_path / "flag", synthetic=False))
    assert "SIMULATED — loads flagged non-synthetic by the run" in page
    assert "SIMULATED — synthetic loads" not in page


def test_file_text_is_escaped_and_events_shown(run_dir):
    page = build_dashboard(run_dir)
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "INSUFFICIENT_FLEX" in page
    data = embedded_data(page)
    assert len(data["t"]) == 8
    # ACTION at 18:45 is step 3; ESCALATION at 19:00 is step 4.
    assert data["ev"]["3"][0][0] == "ACTION"
    assert data["ev"]["4"][0][0] == "ESCALATION"
    assert data["start"] == 7  # cursor starts at the peak-kVA step


def test_kpis_come_from_summary_and_fairness(run_dir):
    page = build_dashboard(run_dir)
    assert "220.0" in page  # peak_kva from summary.json
    assert "critical_unserved_kwh" in page
    assert "fairness_jain_index" in page
    assert "Hours with hot-spot above 120 °C" in page  # parsed from the summary key name
    assert "null in summary.json" in page  # ev_completion_pct is null


def test_compare_mode(run_dir, tmp_path):
    base = make_run(tmp_path / "base", kva_scale=1.2, controller="no_control")
    page = build_dashboard(run_dir, base)
    assert 'id="panel-compare"' in page
    assert "no_control (base) (baseline)" in page
    assert "baseline kVA (no_control)" in page
    assert "baseline hot-spot °C (no_control)" in page
    assert "baseline critical unserved kW (no_control)" in page
    assert "264.0" in page  # baseline peak_kva
    data = embedded_data(page)
    baseline = next(c for c in data["num"] if c["label"] == "Baseline DT loading")
    assert baseline["v"][0] == pytest.approx(180.0)


def test_svg_preserves_aspect_ratio_and_narrative_chapters(run_dir):
    page = build_dashboard(run_dir)
    assert 'preserveAspectRatio="none"' not in page
    assert 'preserveAspectRatio="xMidYMid meet"' in page
    assert "solar PV kW" in page
    data = embedded_data(page)
    labels = [ch["label"] for ch in data["chapters"]]
    assert "Peak Demand" in labels
    assert "First Action" in labels
    assert "Outage Start" in labels
    assert "Peak Hot-Spot" in labels


def test_nan_and_missing_columns_do_not_crash(tmp_path):
    empty = (
        "headroom_kva",
        "headroom_kva_applied",
        "bess_soc",
        "fc_p10_kva",
        "fc_p90_kva",
        "supply_available",
    )
    root = make_run(tmp_path / "nan", empty=empty)
    frame = pd.read_csv(root / "timeseries.csv", index_col=0).drop(columns=["ev_kw", "binding_constraint"])
    frame.to_csv(root / "timeseries.csv")
    (root / "curtailment_by_load.csv").unlink()
    page = build_dashboard(root)
    for pid in PANELS:
        assert f'id="{pid}"' in page
    assert "applied cap (thermal headroom) kVA (empty in this run)" in page
    assert "Battery SoC: column empty in this run" in page
    assert "fairness_jain_index" not in page


def test_deterministic_and_cli(run_dir, tmp_path):
    base = make_run(tmp_path / "base", controller="no_control")
    assert build_dashboard(run_dir) == build_dashboard(run_dir)
    assert build_dashboard(run_dir, base) == build_dashboard(run_dir, base)
    out = tmp_path / "dash.html"
    assert main([str(run_dir), "--compare", str(base), "-o", str(out)]) == 0
    assert out.read_bytes() == build_dashboard(run_dir, base).encode("utf-8")


def test_disjoint_days_are_marked_as_gaps(run_dir):
    frame = pd.read_csv(run_dir / "timeseries.csv", index_col=0)
    stamps = pd.to_datetime(frame.index, utc=True).tz_convert("Asia/Kolkata")
    later = np.arange(len(stamps)) >= 4  # the last four steps become a second, disjoint day
    frame.index = (stamps + pd.to_timedelta(np.where(later, 3, 0), unit="D")).rename("timestamp")
    frame.to_csv(run_dir / "timeseries.csv")
    page = build_dashboard(run_dir)
    assert "time gap: disjoint simulated days" in page
    assert "2 block(s)" in page
    assert "18 May" in page  # date label at the start of the second block
