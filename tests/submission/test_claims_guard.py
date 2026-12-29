"""Regression guard enforcing Round-1/Round-2 claims discipline on judge-facing text."""

from __future__ import annotations

import csv
import html
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Unconditionally forbidden Round-1 claims and stale implementation descriptions.
BANNED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("3.1x ageing claim", re.compile(r"\b3\.1\s*[x×]", re.IGNORECASE)),
    ("0.32x ageing claim", re.compile(r"\b0\.32\s*[x×]", re.IGNORECASE)),
    ("600 failures avoided claim", re.compile(r"\b600\s+(?:transformer\s+|dt\s+)?failures\b", re.IGNORECASE)),
    ("8 kt CO2 claim", re.compile(r"\b8\s*kt\b", re.IGNORECASE)),
    ("28,000 INR ROI claim", re.compile(r"\b28,?000\b")),
    (
        "CO2 tonnage savings claim",
        re.compile(r"\b(?:kt\s*co[2₂]|co[2₂]\s*saved|tonnes?\s+(?:of\s+)?co[2₂]|tco[2₂])\b", re.IGNORECASE),
    ),
    ("25.7 h essential supply-loss claim", re.compile(r"\b25\.7\s*h\b", re.IGNORECASE)),
    ("6.9 h essential supply-loss claim", re.compile(r"\b6\.9\s*h\b", re.IGNORECASE)),
    ("9 h above 140 C claim", re.compile(r"\b9\s*h\s+above\s+140\b", re.IGNORECASE)),
    ("1.2 million DT failures claim", re.compile(r"\b1\.2\s+million\b", re.IGNORECASE)),
    ("15 million DT denominator claim", re.compile(r"\b15\s+million\b", re.IGNORECASE)),
    ("'none we found' absolute novelty", re.compile(r"\bnone\s+we\s+found\b", re.IGNORECASE)),
    ("'only we' absolute novelty", re.compile(r"\bonly\s+we\b", re.IGNORECASE)),
    ("'nobody acts on' absolute novelty", re.compile(r"\bnobody\s+acts\s+on\b", re.IGNORECASE)),
    ("'nobody does this' absolute novelty", re.compile(r"\bnobody\s+does\s+this\b", re.IGNORECASE)),
    ("unsupported 'no diesel' claim", re.compile(r"\bno\s+diesel\b", re.IGNORECASE)),
    ("'field-validated' claim", re.compile(r"\bfield[- ]validated\b", re.IGNORECASE)),
    ("AutoGrid integration claim", re.compile(r"\bautogrid(?:\s+integration)?\b", re.IGNORECASE)),
    ("stale HTTP/JSON replay server description", re.compile(r"http/json\s+replay\s+server", re.IGNORECASE)),
    ("stale HTML/JS/CSS canvas replay description", re.compile(r"\bcanvas\s+replay\b", re.IGNORECASE)),
    (
        "false 'dashboard are not demonstrated' claim",
        re.compile(r"dashboard\s+are\s+not\s+demonstrated", re.IGNORECASE),
    ),
)

PITCH_PATTERNS = (
    ("unsupported baseline claim", re.compile(r"no\s+simple\s+baseline\s+achieves\s+this", re.I)),
    ("promised uptime", re.compile(r"clinic\s*(?:&|and)\s*telecom\s+stay\s+on\b", re.I)),
    ("promised continuity", re.compile(r"critical loads stay on through", re.I)),
    (
        "withdrawn battery threshold",
        re.compile(r"\b18\.6\b|break_even_(?:long_)?outage_days(?:_per_year)?\b"),
    ),
    ("battery payback", re.compile(r"(?:battery|resilience)\S*\s+tier\s+pays\s+back", re.I)),
    ("wrong stress period", re.compile(r"\b(?:on|in) (?:a|the) (?:six|6)[- ]hour (?:stress )?outage", re.I)),
)


# Phrases permitted ONLY on explicit negation/disclaimer lines.
CONTEXTUAL_BANNED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CO2 tonnage mention outside disclaimer", re.compile(r"\bco[2₂]\s*tonnage\b", re.IGNORECASE)),
    ("140 C threshold mention outside disclaimer", re.compile(r"\b140\s*°?\s*c\b", re.IGNORECASE)),
)
DISCLAIMER_LINE_RE = re.compile(
    r"\b(?:what\s+we\s+never\s+claim|no\s+co[2₂]|never\s+claim|not\s+claimed)\b",
    re.IGNORECASE,
)


def find_claim_violations(text: str, *, source: str = "<text>") -> list[str]:
    """Return human-readable violation descriptions for any banned claim found in ``text``."""
    violations: list[str] = []
    text = html.unescape(text)
    for label, pattern in BANNED_PATTERNS + PITCH_PATTERNS:
        for match in pattern.finditer(text):
            lineno = text[: match.start()].count("\n") + 1
            violations.append(f"{source}:{lineno}: {label} ({match.group(0)!r})")
    for lineno, line in enumerate(text.splitlines(), start=1):
        if DISCLAIMER_LINE_RE.search(line):
            continue
        for label, pattern in CONTEXTUAL_BANNED_PATTERNS:
            match = pattern.search(line)
            if match:
                violations.append(f"{source}:{lineno}: {label} ({match.group(0)!r})")
    return violations


@pytest.mark.parametrize("path", ["README.md", "review/README.md", "review/deck/slides.html.in"])
def test_judge_facing_text_has_no_banned_claims(path: str) -> None:
    violations = find_claim_violations((ROOT / path).read_text(encoding="utf-8"), source=path)
    assert not violations, "Claims guard violations:\n" + "\n".join(violations)


def test_claims_guard_rejects_injected_violations() -> None:
    bad_samples = [
        "## Slide 5 — No simple baseline achieves this",
        "Clinic & telecom stay ON",
        "Clinic &amp; telecom stay ON",
        "Battery payback at 18.6 long-outage days a year",
        "Break-even {{break_even_outage_days: results/evidence.csv}}",
        "In a six-hour outage the saving is 53.2%",
        "Ageing drops 3.1x to 0.32x.",
        "Prevents 600 failures and 600 transformer failures and saves 8 kt CO2.",
        "Saves ₹28,000 per DT.",
        "None we found can do this; only we can; nobody does this.",
        "Zero backup and no diesel needed.",
        "Field-validated with AutoGrid integration.",
        "Uses a built-in HTTP/JSON replay server and canvas replay.",
        "Hardware and the dashboard are not demonstrated here.",
        "Cuts CO2 tonnage across the feeder.",
        "Limits hot-spot to 140 °C.",
    ]
    for sample in bad_samples:
        assert find_claim_violations(sample), f"Expected violation for: {sample!r}"


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "review/README.md",
        "docs/challenge03-solution-brief.md",
        "docs/ux-wireframes.html",
        "docs/submission/assets/sgam-flows.svg",
        "docs/submission/assets/architecture.svg",
    ],
)
def test_current_pitch(path: str) -> None:
    text = html.unescape((ROOT / path).read_text(encoding="utf-8"))
    for label, pattern in PITCH_PATTERNS:
        assert not pattern.search(text), f"{path}: {label}"


def test_readme_table_matches_stored_runs() -> None:
    """Every figure in the README's main table is a mean of the stored clustered cases."""
    fields = ("pump_shortfall_h", "ev_unmet_kwh", "peak_kva", "essential_eens_kwh")
    sources = {
        "Simple recharge": ("results/reserve/samples.csv", "reserve_only"),
        "Recharge + tariff timing": ("results/reserve/samples.csv", "reserve_tariff"),
        "DT Guardian": ("results/reserve/samples.csv", "reserve_flex"),
        "Catch-up timer, no charger control": ("review/catchup/unmanaged.csv", "counter_no_ev_control"),
    }
    table = {}
    for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines():
        cells = [c.strip(" *") for c in line.strip("|").split("|")]
        if cells[0] in sources and len(cells) == 5:
            table[cells[0]] = tuple(float(c) for c in cells[1:])
    assert set(table) == set(sources)
    for label, (path, policy) in sources.items():
        with (ROOT / path).open(newline="", encoding="utf-8") as stream:
            rows = [r for r in csv.DictReader(stream) if r["policy"] == policy and "clustered" in r["world"]]
        assert len(rows) == 12, label
        means = tuple(round(sum(float(r[f]) for r in rows) / 12, 2) for f in fields)
        assert means == pytest.approx(table[label], abs=0.0051), label


def test_archived_period_and_recharge_tie() -> None:
    def rows(path: str) -> list[dict[str, str]]:
        with (ROOT / "results" / path).open(newline="", encoding="utf-8") as stream:
            return list(csv.DictReader(stream))

    scenario = "outage_6h_30kwh_busbar"
    case = {r["controller"]: r for r in rows("headline.csv") if r["scenario"] == scenario}
    assert {float(r["outage_min"]) for r in case.values()} == {1080}
    assert {float(r["bess_kwh"]) for r in case.values()} == {30}
    assert case["dt_guardian"]["forecaster"] == "quantile_gbm"
    for policy, value in (("no_control", 121.15), ("battery_only", 86.47), ("dt_guardian", 56.67)):
        assert round(float(case[policy]["essential_eens_kwh"]), 2) == value
    audit = rows("reserve/samples.csv")
    for policy in ("reserve_only", "reserve_tariff", "reserve_flex"):
        (anchor,) = [r for r in audit if r["world"] == scenario and r["policy"] == policy]
        assert int(anchor["steps"]) == 3 * 24 * 4
        assert round(float(anchor["essential_eens_kwh"]), 2) == 56.67
        interrupted = [r for r in audit if r["policy"] == policy and float(r["outage_min"]) > 0]
        assert len(interrupted) == 36
        for row in interrupted:
            assert float(row["essential_eens_kwh"]) == pytest.approx(float(row["minimum_eens_kwh"]))
    replay = rows("reserve/replay.csv")
    assert len(replay) == 40
    for row in replay:
        assert float(row["reserve_only_eens_kwh"]) == pytest.approx(
            float(row["historical_dt_guardian_eens_kwh"])
        )


def test_mockup_matches_baseline_and_residents_only_request_changes() -> None:
    import numpy as np

    from dtg.config import load_assumptions
    from dtg.simulator.loads import _pump_block

    text = (ROOT / "docs/ux-wireframes.html").read_text(encoding="utf-8")
    entries = re.findall(r'\["(P\d+)", "(\d+:\d+)", "(\d+:\d+)"\]', text)
    slots = np.arange(0, 24 * 60, 15)
    pumps, _ = _pump_block(load_assumptions(), 4, slots)
    assert len(entries) == len(pumps) == 4
    for (name, start, end), pump in zip(entries, pumps, strict=True):
        assert name == pump.id.replace("PUMP-", "P")
        lo, hi = (int(t[:2]) * 60 + int(t[3:]) for t in (start, end))
        assert hi - lo == 240
        assert np.array_equal(pump.p > 0, (slots >= lo) & (slots < hi))
    assert "0 kWh remaining" in text
    assert "water operator can veto" in text
    assert "Shared pump schedule unchanged" in text
    assert "toggleStopTheLine" not in text.split("function sendSms(kind)", 1)[1]
