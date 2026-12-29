"""Verification tests for Challenge 03 solution brief and SGAM SVG diagram."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GEN_SCRIPT = ROOT / "scripts" / "gen_sgam_diagram.py"
SVG_PATH = ROOT / "docs" / "submission" / "assets" / "sgam-flows.svg"
BRIEF_PATH = ROOT / "docs" / "challenge03-solution-brief.md"

REQUIRED_NUMBERS = (
    "78,128",
    "40,000",
    "6.93",
    "0.542",
    "18.21",
    "17.86",
    "18.29",
    "1.9 MB",
    "14.2 ms",
    "0.91",
    "825.6",
)

PROHIBITED_CLAIMS = (
    "184% ROI",
    "guaranteed",
    "IEC 62443 certified",
    "beats Chronos-2",
    "field-proven",
)


def test_sgam_svg_is_byte_deterministic() -> None:
    proc = subprocess.run(
        [sys.executable, str(GEN_SCRIPT), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"gen_sgam_diagram.py --check failed: {proc.stderr or proc.stdout}"


def test_sgam_svg_content_and_no_external_urls() -> None:
    assert SVG_PATH.exists(), f"Missing {SVG_PATH}"
    svg = SVG_PATH.read_text(encoding="utf-8")

    # Strip only the standard SVG XML namespace before checking for external URLs.
    scrubbed = svg.replace('xmlns="http://www.w3.org/2000/svg"', "")
    urls = re.findall(r"https?://\S+", scrubbed, flags=re.IGNORECASE)
    assert not urls, f"External URLs found in {SVG_PATH}: {urls}"

    assert "SGAM" in svg
    assert "Data" in svg
    assert "Energy" in svg
    assert "Money" in svg
    assert "no Schneider Electric partnership" in svg


def test_challenge03_brief_numbers_and_claims_guard() -> None:
    assert BRIEF_PATH.exists(), f"Missing {BRIEF_PATH}"
    text = BRIEF_PATH.read_text(encoding="utf-8")

    missing = [num for num in REQUIRED_NUMBERS if num not in text]
    assert not missing, f"Missing required verified numbers in brief: {missing}"

    lowered = text.lower()
    found_prohibited = [phrase for phrase in PROHIBITED_CLAIMS if phrase.lower() in lowered]
    assert not found_prohibited, f"Prohibited claims found in brief: {found_prohibited}"
