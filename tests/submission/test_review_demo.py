"""Protect the self-contained replay, its evidence and the no-script fallback."""

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "review/demo"
SCRIPT = ROOT / "scripts/build_review_demo.py"
SPEC = importlib.util.spec_from_file_location("build_review_demo", SCRIPT)
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)


def test_build_is_reproducible_without_working_directory_or_packages(tmp_path):
    subprocess.run(
        [sys.executable, "-I", "-S", str(SCRIPT), "--out", str(tmp_path)],
        cwd=tmp_path,
        check=True,
    )
    for file in ["index.html", "fallback.html", "water-replay.html"]:
        assert (tmp_path / file).read_bytes() == (DEMO / file).read_bytes()


def test_fallback_uses_paired_unrounded_differences():
    page = (DEMO / "fallback.html").read_text()
    assert "<script" not in page and len(page) < 5000
    assert all(s in page for s in ("47.80", "13.67", "11.38", "30.69", "7.20", "229.84"))


def test_reject_unmatched_inputs(monkeypatch):
    original = build.rows
    samples = original("reserve/samples.csv")
    next(r for r in samples if r["world"] == "clustered_06" and r["policy"] == "reserve_only")[
        "inputs_sha256"
    ] = "0" * 64
    monkeypatch.setattr(
        build, "rows", lambda path: samples if path.endswith("samples.csv") else original(path)
    )
    with pytest.raises(ValueError, match="Unmatched"):
        build.archived()


def test_replay_has_no_remote_resources_or_missing_control():
    page = (DEMO / "index.html").read_text()
    assert build.QUESTION in page
    assert 'href="water-replay.html"' in page and 'href="fallback.html"' in page
    assert "default-src 'none'" in page
    assert not re.search(r'(?:href|src)="(?:/|https?:)|fetch\(|XMLHttpRequest|WebSocket\(|/Users/', page)
    controls = ("play", "reset", "baseline", "why", "override", "failure", "solarScrub", "family", "cost")
    assert all(f'id="{name}"' in page for name in controls)


def test_replay_embeds_exact_manifested_results():
    page = (DEMO / "index.html").read_text()
    data = json.loads(page.split('id="data" type="application/json">')[1].split("</script>")[0])
    for key, rel in (
        ("trace", "reserve/trace.json"),
        ("reserve", "reserve/summary.json"),
        ("solar", "solar/summary.json"),
        ("scenarios", "solar/traces.json"),
    ):
        source = ROOT / "review" / rel
        raw = source.read_bytes()
        manifest = json.loads((source.parent / "manifest.json").read_text())["sha256"]
        name = source.name if key in ("reserve", "trace") else "review/" + rel
        assert hashlib.sha256(raw).hexdigest() == manifest[name]
        parsed = json.loads(raw)
        assert data[key] == (parsed["scenarios"] if key == "scenarios" else parsed)
    assert all(len(steps) == 288 for steps in data["trace"]["policies"].values())
    for scenario in ("re_cloud_ramp", "re_monsoon_low_solar"):
        assert len(data["scenarios"][scenario]["policies"]) == 6
        assert len(data["scenarios"][scenario]["time"]) == 96


def test_water_replay_link_points_to_unchanged_study():
    page = (DEMO / "index.html").read_text()
    target = DEMO / "water-replay.html"
    assert f'href="{target.name}"' in page
    water = target.read_bytes()
    assert b'href="./index.html"' in water
    for addition in (build.PRIVACY, build.WATER_FOOTER):
        assert water.count(addition.encode()) == 1
        water = water.replace(addition.encode(), b"")
    assert water == (ROOT / "results/service_v1" / target.name).read_bytes()


def test_public_demo_disclosure_and_page_metadata():
    for name in ("index.html", "water-replay.html", "fallback.html"):
        page = (DEMO / name).read_text(encoding="utf-8")
        assert 'content="noindex,nofollow,noarchive"' in page
        assert 'name="referrer" content="no-referrer"' in page
        assert "Internal team review" not in page
    assert "AI-assisted simulation · No connection to live equipment" in (DEMO / "index.html").read_text()


def test_restoration_readings_are_stale_and_annotated():
    page = (DEMO / "index.html").read_text()
    data = json.loads(page.split('id="data" type="application/json">')[1].split("</script>")[0])
    steps = data["trace"]["policies"]["reserve_flex"]
    restored = [i for i in range(1, len(steps)) if steps[i]["supply"] and not steps[i - 1]["supply"]]
    assert len(restored) == 6 and data["trace"]["focus"] in restored
    assert all(steps[i]["meter_kva"] == 0 and steps[i]["actual_kva"] > 0 for i in restored)
    assert "Grid back · stale meter" in page and "Withheld" in page
    assert "wait for a fresh reading" in page.lower() and "Proposed safeguard" in page
    assert "05:00–10:00 IST with no catch-up" in page


def test_pump_cost_selects_opposite_net_benefit_bound():
    page = (DEMO / "index.html").read_text()
    data = json.loads(page.split('id="data" type="application/json">')[1].split("</script>")[0])
    pump = data["costs"]["lean_core_pumps"]
    # The cost dropdown is low-to-high. The net benefit columns are worst-to-best.
    cases = {"_low": ("_high", 8843), "": ("", -7263), "_high": ("_low", -46823)}
    for cost, (benefit, expected_net) in cases.items():
        label = cost or "''"
        assert f"{label}:'{benefit}'" in page
        assert round(pump["core_net_inr_yr" + benefit]) == expected_net
        assert pump["core_annual_inr" + cost] + pump["core_net_inr_yr" + benefit] == pytest.approx(
            pump["core_annual_inr"] + pump["core_net_inr_yr"]
        )
