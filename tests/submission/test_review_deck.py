"""Check the internal presentation against the local freeze without a browser in CI."""

import importlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def deck():
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(ROOT / "scripts"))
        build = importlib.import_module("build_review_deck")
        pages, logo = build.slides()
        return dict(zip((re.search('id="([^"]+)"', p)[1] for p in pages), pages, strict=True)), build, logo


def test_offline_delivery_and_architecture(deck):
    pages, build, logo = deck
    assert len(pages) == 12
    full = build.document(list(pages.values()), logo)
    assert "<script" not in full
    assert "http" not in full.replace("http://www.w3.org/2000/svg", "").replace("http-equiv", "")
    assert not re.search(r"@@|/Users/|18\.6.day|file:/{2}", full)
    diagram = build.document([pages["architecture"]], logo)
    for term in ("Power", "Data", "Operator", "Funding", "DISCOM", "no forecast", "No live switching"):
        assert term in diagram
    assert diagram.count("<section") == 1


def test_service_deltas_and_two_replay_moments(deck):
    pages, _, _ = deck
    chart = pages["comparison"]
    assert chart.count('class="bar"') == 12
    assert chart.count("47.80") == 3
    for term in ("13.67", "19.17", "30.69", "7.20", "11.38", "40 complete", "20 partial", "28.5 kWh"):
        assert term in chart
    assert "05:00–10:00" in pages["pumps"] and "no catch-up" in pages["pumps"]
    for term in ("simple timer", "232.16", "2.76", "2.32", "1.16", "no charger control"):
        assert term in pages["pumps"]
    assert "10:15" in pages["pumps"] and "188.53" in pages["pumps"]
    for term in ("15:30", "15:45", "15 kW", "7.51 kWh", "11.08 kWh", "10.28", "65.94", "hashes differ"):
        assert term in pages["restoration"]


def test_limitations_and_payer_boundaries(deck):
    pages, _, _ = deck
    assert pages["solar-trace"].count("<polyline") == 10
    assert "zero pump-hours" in pages["solar-test"]
    assert "6 of 12" in pages["limits"]
    assert "5,824" in pages["water"] and "61 / 104" in pages["water"]
    for term in ("40,000", "420,000", "580,375", "1,000,375", "7,263", "25,698", "charger retrofits"):
        assert term in pages["cost"]
    assert "dt_guardian optimiser" in pages["roles"]
    assert "8 of 40 eligible EV sessions" in pages["roles"] and "15.27 kWh" in pages["roles"]
    assert "0 kVA from the cut" in pages["restoration"]
    for term in ("Weeks 1–2", "Weeks 3–8", "95% usable", "fresh consent"):
        assert term in pages["trial"]


def test_unalerted_gap_requires_real_absence_of_warnings(deck):
    _, build, _ = deck
    source = ROOT / "review/reserve"
    summary = build.archive.load(source / "summary.json")
    trace = build.archive.load(source / "trace.json")
    trace["policies"][build.LOCAL][18]["alerts"].append("INSUFFICIENT_FLEX")
    with pytest.raises(ValueError, match="unalerted"):
        build.reserve_data(summary, trace)
