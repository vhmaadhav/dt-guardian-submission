"""Render the 12-slide presentation and the architecture diagram.

PYTHONPATH=src .venv/bin/python scripts/build_review_deck.py
Requires Chrome or Chromium and Poppler. Uses only verified local tables and artwork.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import review_economics
import review_reserve as archive
import review_solar
import review_unmanaged
import verify_service

ROOT = Path(__file__).resolve().parents[1]
DECK = ROOT / "review/deck"
OUT = ROOT / "outputs/review"
DEMO = ROOT / "review/demo"
SOLAR = ROOT / "review/solar"
SIMPLE, TARIFF, LOCAL = POLICIES = ("reserve_only", "reserve_tariff", "reserve_flex")
LABELS = ("Simple recharge", "Tariff timing", "DT Guardian")
PUMP, EV, PEAK, SHORT = ("pump_shortfall_h", "ev_unmet_kwh", "peak_kva", "essential_eens_kwh")
ENERGY = "tod_energy_cost_inr"
ARROW = (
    '<svg viewBox="0 0 48 24" fill="none" aria-hidden="true"><path d="M2 12H44M34 3L44 12L34 21" '
    'stroke="#086a50" stroke-width="2.6" stroke-linejoin="round"/></svg>'
)


def table(header, rows, highlighted=(), style=""):
    head = "".join(f'<th scope="col">{label}</th>' for label in header)
    body = ""
    for i, row in enumerate(rows):
        archive.require(len(row) == len(header), "Column count changed")
        body += '<tr class="primary">' if i in highlighted else "<tr>"
        body += "".join(f"<td>{v}</td>" for v in row) + "</tr>"
    return f'<table class="{style}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def comparison(means):
    header = [
        "Schedule",
        "Missed<br>pump-hours",
        "Unmet EV<br>energy (kWh)",
        "Peak load<br>(kVA)",
        "Critical shortfall<br>(kWh)",
    ]
    fields = (PUMP, EV, PEAK, SHORT)
    results = []
    for policy, name in zip(POLICIES, LABELS, strict=True):
        row = [name]
        for field in fields:
            values = [means[p][field] for p in POLICIES]
            value = means[policy][field]
            pct = 100 * value / max(values)
            row.append(f'<div class="bar"><i style="width:{pct:.4f}%"></i><span>{value:.2f}</span></div>')
        results.append(row)
    return table(header, results, [2], "bars")


def svg(width, height, desc, parts):
    return (
        f'<svg role="img" aria-label="{html.escape(desc)}" viewBox="0 0 {width} {height}">'
        + "".join(parts)
        + "</svg>"
    )


def text(x, y, label, anchor="start", style=""):
    return f'<text x="{x:.2f}" y="{y:.2f}" text-anchor="{anchor}" {style}>{html.escape(str(label))}</text>'


def line(x1, y1, x2, y2, color="var(--line)", width=1, attrs=""):
    return f'<path d="M{x1:.2f} {y1:.2f}L{x2:.2f} {y2:.2f}" stroke="{color}" stroke-width="{width}" {attrs}/>'


def rect(x, y, w, h, fill):
    return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{fill}"/>'


def series(points, color, attrs=""):
    coords = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
    return (
        f'<polyline points="{coords}" stroke="{color}" stroke-width="3" fill="none" '
        f'stroke-linejoin="round" {attrs}/>'
    )


AXIS = 'class="axis"'
BOLD = 'font-weight="700"'
GREEN = 'fill="var(--green)" font-weight="700"'


def outage_bands(grid, x, y, height):
    result = []
    start = None
    for step, on in enumerate([*grid, True]):
        if not on and start is None:
            start = step
        if on and start is not None:
            result.append(rect(x(start), y, x(step) - x(start), height, "var(--shading)"))
            start = None
    return result


def pump_chart(trace):
    def x(i):
        return 171 + 433 * i / 96

    parts = outage_bands([s["supply"] for s in trace[LOCAL][:96]], x, 49, 197)
    parts += [text(0, 24, "Pumps running", style=BOLD), text(690, 24, "Gap (h)", "end", BOLD)]
    for tick in range(0, 25, 4):
        a = x(4 * tick)
        parts += [line(a, 49, a, 246), text(a, 271, f"{tick:02}", "middle", AXIS)]
    for j, policy in enumerate(POLICIES):
        steps = trace[policy][:96]
        y = 103 + j * 70
        parts += [
            line(x(0), y, x(96), y),
            text(0, y - 11, LABELS[j], style=GREEN if j == 2 else ""),
            text(161, y + 4, 0, "end", AXIS),
            text(161, y - 35, 4, "end", AXIS),
        ]
        missing = sum(max(0, 4 - h) for h in steps[-1]["pump_today_h"])
        parts.append(text(670, y - 11, f"{missing:.0f}", "end", BOLD))
        color = ["#69897e", "#875e91", "var(--green)"][j]
        for i, s in enumerate(steps):
            height = 10 * sum(kw > 0 for kw in s["pump_kw"])
            if height:
                parts.append(rect(x(i), y - height, x(i + 1) - x(i) + 0.12, height, color))
    parts += [
        text(x(40), 34, "10:00", "middle", BOLD),
        line(x(40), 40, x(40), 246, "var(--ink)", 2, 'stroke-dasharray="4 3"'),
        text(x(48), 300, "Hour of day (IST)", "middle", AXIS),
    ]
    return svg(700, 307, "Day one pump counts and missed pump-hours by schedule", parts)


def battery_chart(trace):
    def x(i):
        return 54 + 612 * i / 20

    def y(kwh):
        return 258 - 6.65 * kwh

    steps = trace[LOCAL][244:264]
    levels = [s["battery_before_kwh"] for s in steps] + [steps[-1]["battery_after_kwh"]]
    parts = outage_bands([s["supply"] for s in steps], x, 55, 203)
    parts += [text(0, 25, "Stored energy (kWh)", style=BOLD)]
    for t in range(0, 31, 10):
        parts += [text(41, y(t) + 6, t, "end", AXIS), line(54, y(t), 666, y(t))]
    for hour in range(6):
        parts.append(text(x(hour * 4), 283, f"{13 + hour}:00", "middle", AXIS))
    parts.append(text(x(10), 309, "Time (IST)", "middle", AXIS))
    parts.append(series([(x(i), y(v)) for i, v in enumerate(levels)], "var(--green)"))
    for i, shift, dy, anchor in [(10, -10, 21, "end"), (11, 11, -10, "start")]:
        a, b = x(i), y(levels[i])
        parts.append(f'<circle cx="{a}" cy="{b}" r="5" fill="var(--green)"/>')
        parts.append(text(a + shift, b + dy, f"{levels[i]:.2f} kWh", anchor, GREEN))
    parts += [
        text(x(10.5), 32, "15:30–15:45", "middle", GREEN),
        line(x(10.5), 42, x(10.5), 155, "var(--green)", 1.5, 'stroke-dasharray="4 4"'),
    ]
    return svg(700, 315, "Battery energy during the two imposed cuts, from 13:00 to 18:00", parts)


def solar_chart(day):
    rows = [
        ("Solar (kW)", "pv_kw", 120),
        ("Grid draw (kW)", "net_kw", 220),
        ("Load (kVA)", "loading_kva", 240),
        ("Charge (%)", "soc", 100),
        ("Pumps (kW)", "pump_kw", 15),
    ]

    def x(i):
        return 200 + 547 * i / 96

    parts = outage_bands(day["grid"], x, 5, 353)
    for hour in range(0, 25, 4):
        parts.extend(
            (line(x(hour * 4), 5, x(hour * 4), 358), text(x(hour * 4), 383, f"{hour:02}", "middle", AXIS))
        )
    for j, (label, field, maximum) in enumerate(rows):
        bottom = 61 + 74 * j
        parts.extend(
            (
                text(0, bottom - 17, label, style=BOLD),
                text(189, bottom + 4, 0, "end", AXIS),
                text(189, bottom - 46, maximum, "end", AXIS),
                line(200, bottom, 747, bottom),
            )
        )
        for k, policy in enumerate([LOCAL, TARIFF]):
            values = day["policies"][policy][field]
            factor = 100 if field == "soc" else 1
            archive.require(
                len(values) == 96
                and (-10 if field == "net_kw" else 0) <= min(values) <= max(values) * factor <= maximum,
                "Solar axis",
            )
            # Each value spans one quarter-hour. Charge is measured at the interval end.
            points = [
                (x(i + offset), bottom - 53 * v * factor / maximum)
                for i, v in enumerate(values)
                for offset in (0, 1)
            ]
            parts.append(
                series(points, "#80518c" if k else "var(--green)", 'stroke-dasharray="6 5"' if k else "")
            )
    parts.append(text(x(48), 407, "Hour of day (IST)", "middle", AXIS))
    return svg(770, 413, "Five aligned solar, grid, transformer, battery and pump traces", parts)


def reserve_data(summary, replay):
    groups = summary["families"]
    family = groups["clustered"]
    means = family["means"]
    simple, tariff, local = (means[p] for p in POLICIES)
    for p in POLICIES:
        record = means[p]
        archive.require(
            family["n"] == 12
            and record["pump_excess_h"] == 0
            and record["final_battery_kwh"] == 28.5
            and record["ev_eligible_sessions_n"] == 40
            and record["ev_truncated_sessions"] == 20
            and family["counts"][p]["over_criterion"] == 0
            and record[SHORT] == local[SHORT]
            and record["pv_self_consumption_kwh"] == local["pv_self_consumption_kwh"],
            "Reserve claim changed",
        )
    stat = family["paired"][SIMPLE][PUMP]
    steps = replay["policies"]
    for p in POLICIES:
        s = steps[p]
        archive.require(
            s[40]["charge_kw"] == 15
            and sum(s[40]["pump_kw"]) == (14.8 if p == LOCAL else 0)
            and s[254]["charge_kw"] == 15
            and not any(s[254]["pump_kw"])
            and s[254]["ev_kw"] == 0
            and s[254]["meter_kva"] == 0,
            "Replay actions no longer match",
        )
        archive.require(
            [v["battery_after_kwh"] for v in s[244:264]]
            == [v["battery_after_kwh"] for v in steps[LOCAL][244:264]],
            "Different battery paths",
        )
    archive.require(
        [sum(4 - h for h in s["pump_today_h"]) for s in steps[TARIFF][95::96]] == [10, 9, 0]
        and all(summary["at_minimum"][p] == 36 for p in POLICIES)
        and summary["interrupted_worlds"] == 36,
        "Check tariff deficits or battery bound",
    )
    timer = review_unmanaged.verify()
    archive.require(
        timer[PUMP] == local[PUMP] == 0
        and timer[SHORT] == local[SHORT]
        and timer["final_battery_kwh"] == local["final_battery_kwh"]
        and timer[PEAK] > local[PEAK]
        and timer[EV] > local[EV],
        "Revisit timer comparison",
    )
    local_run = summary["example"][LOCAL]
    eligible = local_run["ev_eligible_sessions_n"]
    missed = eligible * (100 - local_run["ev_completion_pct"]) / 100
    archive.require(
        eligible == 40 and missed == 8 and not any(r["alerts"] for r in steps[LOCAL]),
        "Recheck unalerted charging shortfalls",
    )
    first = steps[LOCAL][40]
    chart = table(
        ["Schedule", "Clustered<br>cost (₹)", "Clustered<br>&gt;200 kVA", "Legacy<br>&gt;120 °C"],
        [
            [
                name,
                f"{means[p][ENERGY]:,.2f}",
                f"{family['counts'][p]['over_rating']} / 12",
                f"{groups['legacy']['counts'][p]['over_120c']} / 12",
            ]
            for p, name in zip(POLICIES, LABELS, strict=True)
        ],
        [2],
    )
    return dict(
        comparison=comparison(means),
        timer_peak=f"{timer[PEAK]:.2f}",
        timer_ev=f"{timer[EV]:.2f}",
        peak_gain=f"{timer[PEAK] - local[PEAK]:.2f}",
        ev_gain=f"{timer[EV] - local[EV]:.2f}",
        unalerted=f"{missed:.0f} of {eligible:.0f}",
        missed_energy=f"{local_run[EV]:.2f}",
        simple_h=f"{simple[PUMP] - local[PUMP]:.2f}",
        lower=f"{simple[PEAK] - local[PEAK]:.2f}",
        lo=f"{-stat['ci_high']:.2f}",
        hi=f"{-stat['ci_low']:.2f}",
        tariff_h=f"{tariff[PUMP] - local[PUMP]:.2f}",
        ev=f"{tariff[EV] - local[EV]:.2f}",
        higher=f"{local[PEAK] - tariff[PEAK]:.2f}",
        pump_chart=pump_chart(steps),
        pv=f"{first['pv_kw']:.2f}",
        meter=f"{first['meter_kva']:.2f}",
        base=f"{first['base_kva']:.2f}",
        available=f"{first['available_kva']:.2f}",
        actual=f"{first['actual_kva']:.2f}",
        battery_chart=battery_chart(steps),
        second_cut=f"{sum(s['shortfall_kwh'] for s in steps[LOCAL][255:264]):.2f}",
        example=f"{summary['example'][LOCAL][SHORT]:.2f}",
        samepv=f"{local['pv_self_consumption_kwh']:.2f}",
        over=family["counts"][LOCAL]["over_rating"],
        hot=groups["legacy"]["counts"][LOCAL]["over_120c"],
        thermal_table=chart,
        simple_cost=f"{local[ENERGY] - simple[ENERGY]:.2f}",
        tariff_cost=f"{local[ENERGY] - tariff[ENERGY]:.2f}",
        long=f"{groups['long']['means'][LOCAL][SHORT]:.2f}",
        alert_kva=f"{replay['failure']['step']['actual_kva']:.2f}",
    )


def solar_data():
    review_solar.verify()
    day = archive.load(SOLAR / "traces.json")["scenarios"]["re_cloud_ramp"]
    local = day["policies"][LOCAL]
    rows = archive.load(SOLAR / "summary.json")["paired"]
    matrix = []
    for r in rows:
        archive.require(
            r["fallback_n"] == r[PUMP] == r["minutes_over_normal_criterion_min"] == 0
            and r["final_bess_soc"] == 0.95,
            "Solar trial outcome changed",
        )
        if r["grid_case"] == "outage":
            name = "Tariff timing" if r["controller"] == TARIFF else "Local scheduling"
            metrics = (PUMP, SHORT, PEAK, "max_hot_spot_c", "pv_self_consumption_kwh", "losses_kwh")
            matrix.append([name, r["pv_case"].capitalize(), *[f"{r[key]:.2f}" for key in metrics]])
    archive.require(len(rows) == 8 and len(matrix) == 4, "Incomplete solar comparison")
    chart = table(
        [
            "Schedule",
            "Solar input",
            "Missed<br>pump-hours",
            "Critical gap<br>(kWh)",
            "Peak<br>(kVA)",
            "Hot spot<br>(°C)",
            "PV used<br>on site (kWh)",
            "Copper loss<br>(kWh)",
        ],
        matrix,
        [1, 3],
    )
    return dict(
        solar_chart=solar_chart(day),
        solar_table=chart,
        pv15=f"{local['pv_kw'][60]:.2f}",
        pv16=f"{local['pv_kw'][64]:.2f}",
        net15=f"{local['net_kw'][60]:.2f}",
        net16=f"{local['net_kw'][64]:.2f}",
        potential=f"{rows[0]['pv_potential_kwh']:.2f}",
    )


def service_data():
    verified = verify_service.report()
    archive.require(not verified["meter_test_passed"], "Water conclusion changed")
    pairs = archive.records(ROOT / "results/service_v1/pairs.csv")
    matrix = []
    for arm, label in zip("BCD", ("Day timer", "Tank sensing", "Tank + meter"), strict=True):
        rows = [r for r in pairs if r["solar"] == "actual" and r["controller"] == arm]
        windows = sum(int(r["windows"]) for r in rows)
        misses = sum(int(r["misses"]) for r in rows)
        stock = sum(float(r["end_deficit_h"]) > 0 for r in rows)
        archive.require(len(rows) == 104 and windows == 5824, "Water denominator changed")
        matrix.append([label, misses, f"{stock} / 104"])
    archive.require(
        [row[1] for row in matrix] == [540, 69, 68]
        and [row[2] for row in matrix] == ["32 / 104", "44 / 104", "61 / 104"],
        "Water results changed",
    )
    return dict(
        water_table=table(["Rule", "Missed collections", "Reserve deficits"], matrix, [1]),
        windows=f"{windows:,}",
    )


def cost_data():
    figures = review_economics.compute()
    costs = figures["affordability.csv"]
    central = costs[1]
    funding = figures["funding.csv"][1]
    archive.require(
        central["households"] == 315
        and central["replacements"] == 1
        and central["mixed_with_storage_inr"] == 1000375
        and central["pumps_inr"] == 40000
        and all(not r["writes_allowed"] for r in figures["access.csv"]),
        "Installation assumptions changed",
    )
    matrix = []
    for name, key, annual in [
        ("Controls for four pumps", "pumps_inr", "pumps_inr_yr"),
        ("Pump controls + 20 charger retrofits", "mixed_controls_inr", "mixed_controls_inr_yr"),
        ("Optional 30 kWh battery", "storage_inr", None),
        ("Mixed loads with battery", "mixed_with_storage_inr", None),
    ]:
        amounts = [f"{r[key]:,.0f}" for r in costs]
        annual_cost = (
            f"{central[annual]:,.0f}"
            if annual
            else "Separate budget"
            if key == "storage_inr"
            else "Needs quotes"
        )
        matrix.append([name, *amounts, annual_cost])
    chart = table(
        ["Configuration", "Low upfront", "Central upfront", "High upfront", "Central per year"], matrix, [3]
    )
    return dict(
        cost_table=chart,
        month=f"{central['pumps_inr_hh_month']:.2f}",
        gap=f"{funding['stress_pooled_gap_inr']:,.0f}",
        gap_no_share=f"{funding['stress_no_transfer_gap_inr']:,.0f}",
        pv_cost=f"{central['storage_present_10yr_inr']:,.0f}",
    )


def slides():
    summary, trace = archive.review()
    logo = re.search(r"<svg\b.*?</svg>", (DEMO / "page.html.in").read_text(), re.S).group()
    values = {
        **reserve_data(summary, trace),
        **solar_data(),
        **service_data(),
        **cost_data(),
        "logo": logo,
        "scene": (DEMO / "neighbourhood.svg").read_text(),
        "arrow": ARROW,
    }
    template = (DECK / "slides.html.in").read_text()
    content = re.sub(r"@@(\w+)@@", lambda m: str(values[m[1]]), template)
    pages = re.findall(r"<section\b.*?</section>", content, re.S)
    archive.require(len(pages) == 12 and "@@" not in content, "Unexpected content or length")
    return pages, logo


def document(pages, logo, probe=False):
    report = []
    for n, page in enumerate(pages, 1):
        index = f"{n:02}" if len(pages) > 1 else "DT Guardian"
        footer = f'</i><span class="mark">Prototype Round &nbsp; {index}{logo}</span></footer>'
        report.append(page.replace("<footer>", "<footer><i>").replace("</footer>", footer))
    script = f"<script>{(DECK / 'check.js').read_text()}</script>" if probe else ""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'\">"
        "<title>DT Guardian, Prototype Round</title>"
        f"<style>{(DECK / 'layout.css').read_text()}</style></head><body>{''.join(report)}{script}"
        "</body></html>"
    )


def chrome(source, *args):
    mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    candidates = [os.environ.get("CHROME_BIN"), mac, "google-chrome", "chromium", "chromium-browser"]
    binary = next((p for p in candidates if p and shutil.which(p)), None)
    if not binary:
        raise RuntimeError("Set CHROME_BIN to a local Chrome or Chromium executable")
    with tempfile.TemporaryDirectory(dir=source.parent) as profile:
        return subprocess.run(
            [
                binary,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--disable-background-networking",
                "--disable-sync",
                "--disable-component-update",
                "--host-resolver-rules=MAP * ~NOTFOUND",
                "--disable-default-apps",
                f"--user-data-dir={profile}",
                *args,
                source.resolve().as_uri(),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout


def render():
    pages, logo = slides()
    qa = OUT / "deck-qa"
    qa.mkdir(parents=True, exist_ok=True)
    (architecture,) = [p for p in pages if 'id="architecture"' in p]
    with tempfile.TemporaryDirectory(dir=qa) as tmp:
        stage = Path(tmp)
        for name, selection in [("DT-Guardian", pages), ("architecture", [architecture])]:
            source = stage / ("deck.html" if len(selection) > 1 else "architecture.html")
            source.write_text(document(selection, logo, True))
            dom = chrome(source, "--dump-dom")
            check = re.search(r"<title>CHECK(.*?)</title>", dom, re.S)
            if not check or (errors := json.loads(html.unescape(check[1]))):
                raise ValueError(errors if check else "Layout probe failed")
            source.write_text(document(selection, logo))
            pdf = stage / f"{name}.pdf"
            chrome(source, "--no-pdf-header-footer", f"--print-to-pdf={pdf}")
            archive.require(
                len(re.findall(rb"/Type\s*/Page\b", pdf.read_bytes())) == len(selection),
                f"Check page count of {name}",
            )
            subprocess.run(["pdftotext", "-layout", pdf, qa / f"{name}.txt"], check=True)
        subprocess.run(
            [
                "pdftoppm",
                "-singlefile",
                "-png",
                "-r",
                "192",
                stage / "architecture.pdf",
                stage / "architecture",
            ],
            check=True,
        )
        subprocess.run(["pdftoppm", "-png", "-r", "96", stage / "DT-Guardian.pdf", qa / "page"], check=True)
        for filename in ["deck.html", "DT-Guardian.pdf", "architecture.png", "architecture.pdf"]:
            (stage / filename).replace(OUT / filename)
            print("Wrote", OUT / filename)


if __name__ == "__main__":
    render()
