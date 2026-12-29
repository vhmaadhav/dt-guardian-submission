from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WIREFRAMES_HTML = ROOT / "docs" / "ux-wireframes.html"
OWNERSHIP_MD = ROOT / "docs" / "ownership-and-fairness.md"

PROHIBITED_PHRASES = [
    "184% ROI",
    "guaranteed",
    "IEC 62443 certified",
    "Schneider partnership",
    "field-proven",
]


def test_ux_wireframes_offline_no_external_urls() -> None:
    html = WIREFRAMES_HTML.read_text(encoding="utf-8")
    external_refs = re.findall(r"""(?:src|href)\s*=\s*["']https?://[^"']+["']""", html, re.I)
    assert external_refs == [], f"Found external CDN/URL references: {external_refs}"
    assert "http://" not in html.lower()
    assert "https://" not in html.lower()


def test_ux_wireframes_required_personas_and_features() -> None:
    html = WIREFRAMES_HTML.read_text(encoding="utf-8")
    required_markers = [
        "ILLUSTRATIVE UX MOCKUP",
        "DISCOM Feeder Engineer",
        "Local SHG / Lineman Operator",
        "Low-Income Resident",
        "Stop-the-Line",
        "QR Asset-Twin",
        "हिन्दी",
        "₹6.93",
        "not a resident bill",
        "OVER_TEMP_RISK",
        "VOLTAGE_VIOLATION",
        "REVERSE_FLOW",
        "INSUFFICIENT_FLEX",
        "DATA_QUALITY_DEGRADED",
    ]
    missing = [m for m in required_markers if m.lower() not in html.lower()]
    assert missing == [], f"Missing required UX wireframe markers: {missing}"


def test_ownership_doc_exact_sourced_numbers_and_gates() -> None:
    doc = OWNERSHIP_MD.read_text(encoding="utf-8")
    required_tokens = [
        "40,000",
        "26,188",
        "6.93",
        "1,750",
        "0.542",
        "Gate 0",
        "Gate 1",
        "Gate 2",
        "PROPOSED",
        "not a resident bill",
    ]
    missing = [t for t in required_tokens if t not in doc]
    assert missing == [], f"Missing sourced numbers or gates in ownership doc: {missing}"


def test_no_prohibited_claims_in_ux_or_ownership_docs() -> None:
    for path in (WIREFRAMES_HTML, OWNERSHIP_MD):
        text = path.read_text(encoding="utf-8")
        found = [p for p in PROHIBITED_PHRASES if p.lower() in text.lower()]
        assert found == [], f"Prohibited claim(s) {found} found in {path.name}"
