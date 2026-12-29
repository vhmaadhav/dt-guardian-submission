"""Offline water-service views. Recompute inventory, then reconcile with each scored arm."""

import csv
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timedelta
from html import escape
from math import isclose, isfinite
from pathlib import Path

from dtg.simulator.water import WaterState, service_config

ARMS = {
    "A": "Current practice · मौजूदा समय",
    "B": "Day timer · टाइमर",
    "C": "Tank rule · टंकी नियम",
    "D": "Meter rule · मीटर नियम",
    "E": "Persistence · पूर्वानुमान",
    "E_model": "Load model · भार मॉडल",
}
KEYS = ("inputs_sha256", "week", "profile", "allowance", "solar")
LANES = range(4)


def _validate(rows, score, cfg):
    state = WaterState(cfg["profiles"][score["profile"]], cfg)
    if len(rows) % 96 or score["status"] != "ok":
        raise ValueError("expected complete scored days")
    origin = datetime.fromisoformat(rows[0]["timestamp"])
    if origin.time() != datetime.min.time() or origin.utcoffset() != timedelta(hours=5, minutes=30):
        raise ValueError("expected midnight IST")
    for t, row in enumerate(rows):
        slot = t % 96
        if row["timestamp"] != (origin + timedelta(minutes=15 * t)).isoformat():
            raise ValueError("non-contiguous trace")
        for field in ("requested", "on", "vetoed"):
            ids = row[field]
            if len(set(ids)) != len(ids) or any(i not in LANES for i in ids):
                raise ValueError("invalid lane")
        if (
            set(row["on"]) & set(row["vetoed"])
            or not (set(row["on"]) | set(row["vetoed"])) <= set(row["requested"])
            or (row["on"] and not row["grid"])
            or not isfinite(row["kva"])
        ):
            raise ValueError("invalid executed action or loading")
        if row["stock_start"] != state.stock or row["due"] != [i for i in LANES if slot in state.times[i]]:
            raise ValueError("inconsistent starting inventory or draw")
        short = state.advance(slot, [0.25 if i in row["on"] else 0 for i in LANES])
        if short != row["short_h"] or state.stock != row["stock_end"]:
            raise ValueError("inconsistent water accounting")
    totals = dict(
        **state.summary(),
        peak_kva=max(r["kva"] for r in rows),
        fixed_infeasible_steps=sum(r["fixed_infeasible"] for r in rows),
    )
    for k, v in totals.items():
        if not isclose(v, float(score[k]), abs_tol=1e-6):
            raise ValueError(f"trace differs from pairs.csv on {k}")


def _read(study):
    manifest = study / "manifest.json"
    if manifest.exists():
        hashes = json.loads(manifest.read_text())["outputs"]
        for name in ("pairs.csv", "decision_log.jsonl", "scores.json"):
            if name in hashes and hashlib.sha256((study / name).read_bytes()).hexdigest() != hashes[name]:
                raise ValueError(f"{name} checksum mismatch")
    groups = defaultdict(list)
    with (study / "decision_log.jsonl").open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            groups[row["controller"]].append(row)
    if len(groups) != 2 or not groups.keys() <= ARMS.keys():
        raise ValueError("expected a pair of known arms")
    first, second = groups.values()
    if [r["timestamp"] for r in first] != [r["timestamp"] for r in second]:
        raise ValueError("unpaired timestamps")
    with (study / "pairs.csv").open(encoding="utf-8") as f:
        scores = list(csv.DictReader(f))
    key = {k: str(first[0][k]) for k in KEYS}
    cfg = service_config()
    for arm, rows in groups.items():
        if any(str(row[k]) != v for row in rows for k, v in key.items()):
            raise ValueError("mismatched worlds")
        matches = [r for r in scores if r["controller"] == arm and all(r[k] == v for k, v in key.items())]
        if len(matches) != 1:
            raise ValueError("expected a unique matching score")
        _validate(rows, matches[0], cfg)
    return groups, cfg, scores


def _label(en, hi):
    return f'<span data-hi="{escape(hi)}">{escape(en)}</span>'


def _option(value, en, hi):
    return f'<option value="{escape(str(value))}" data-hi="{escape(hi)}">{escape(en)}</option>'


def _comparison(scores):
    """Group actual-PV rows by case. Never pool the smooth or zero-PV controls."""
    cases = {}
    inputs = {}
    arms = set()
    for r in scores:
        if r["solar"] != "actual":
            continue
        arm = r["controller"]
        if r["status"] != "ok" or arm not in ARMS:
            raise ValueError("incomplete outcome table")
        key = (int(r["week"]), r["profile"], r["allowance"])
        if inputs.setdefault(key, r["inputs_sha256"]) != r["inputs_sha256"]:
            raise ValueError("unmatched policy inputs")
        matched = cases.setdefault(key, {})
        if arm in matched:
            raise ValueError("duplicate policy outcome")
        misses, windows = int(r["misses"]), int(r["windows"])
        debt = float(r["end_deficit_h"])
        if windows <= 0 or not 0 <= misses <= windows or not isfinite(debt) or debt < 0:
            raise ValueError("invalid policy outcome")
        matched[arm] = [misses, windows, debt]
        arms.add(arm)
    if not cases or any(row.keys() != arms for row in cases.values()):
        raise ValueError("unmatched policy cases")
    if any(len({values[1] for values in row.values()}) != 1 for row in cases.values()):
        raise ValueError("inconsistent policy denominators")
    return [
        dict(week=week, profile=profile, cap=cap, policies=outcomes)
        for (week, profile, cap), outcomes in cases.items()
    ]


def _clock(t):
    return f"{t // 4:02}:{t % 4 * 15:02}"


def _ranges(slots):
    starts = [t for t in sorted(slots) if t - 1 not in slots]
    ends = [t + 1 for t in sorted(slots) if t + 1 not in slots]
    return ", ".join(f"{_clock(a)}–{_clock(b)}" for a, b in zip(starts, ends, strict=True)) or "—"


def _day(rows, cfg):
    lanes = []
    exceptions = []
    missed = windows = 0
    debt = runtime_gap = 0
    for i in LANES:
        active = {t for t, r in enumerate(rows) if i in r["on"]}
        due = [t for t, r in enumerate(rows) if i in r["due"]]
        required = len(due) * cfg["draw_size"]
        gap = max(0, cfg["initial_stock"] - rows[-1]["stock_end"][i])
        debt += gap
        cells = []
        marks = []
        for t in due:
            short = rows[t]["short_h"][i]
            windows += 1
            missed += int(short > 0)
            status = _label(f"{short:g} h short", f"{short:g} h कमी") if short else _label("Met", "पूरा")
            css = "miss" if short else "met"
            cells.append(f'<span class="{css}">{_clock(t)} &nbsp; {status}</span>')
            marks.append(f'<i class="{css}" style="left:{100 * t / 96}%"></i>')
            if short:
                exceptions.append(f"{_label('Lane', 'गली')} {i + 1} · {_clock(t)} · {status}")
        for label, field in [(_label("Veto", "रोक"), "vetoed"), (_label("Blocked", "अनुरोध रुका"), "blocked")]:
            slots = {
                t
                for t, r in enumerate(rows)
                if (
                    i in r["vetoed"]
                    if field == "vetoed"
                    else i in r["requested"] and i not in r["on"] and i not in r["vetoed"]
                )
            }
            if slots:
                exceptions.append(f"{label} · {_label('Lane', 'गली')} {i + 1} · {_ranges(slots)}")
        bars = "".join(f'<b style="left:{100 * t / 96}%"></b>' for t in sorted(active))
        runtime = len(active) / 4
        runtime_gap += max(0, required - runtime)
        lanes.append(f"""<tr><th scope="row">{_label("Lane", "गली")} {i + 1}</th>
        <td><div class="track" aria-hidden="true">{bars}{"".join(marks)}</div>
        <small>{_ranges(active)}</small></td><td>{runtime:g} / {required:g} h</td>
        <td>{"".join(cells)}</td><td>{gap:g} h</td></tr>""")
    total = sum(len(r["on"]) for r in rows) / 4
    unmet = sum(sum(r["short_h"]) for r in rows)
    required = windows * cfg["draw_size"]
    veto_count = sum(len(r["vetoed"]) for r in rows)
    veto_unit = "pump interval" if veto_count == 1 else "pump intervals"
    peak = max(r["kva"] for r in rows)
    fixed = {t for t, r in enumerate(rows) if r["fixed_infeasible"]}
    outage = {t for t, r in enumerate(rows) if not r["grid"]}
    operator = "".join(f"<li>{e}</li>" for e in exceptions)
    operator = operator or f"<li>{_label('No lane exceptions', 'कोई अपवाद नहीं')}</li>"
    table = f"""<table class="schedule">
    <thead><tr><th>{_label("Lane", "गली")}</th><th><div class="axis">00 <span>06</span> <span>12</span>
    <span>18</span> 24</div></th><th>{_label("Run / required", "चला / ज़रूरी")}</th>
    <th>{_label("Collections", "पानी की बारी")}</th><th>{_label("To refill", "भरना बाकी")}</th></tr></thead>
    <tbody>{"".join(lanes)}</tbody>
    <tfoot><tr><th scope="row">{_label("Total", "कुल")}</th><td></td><td>{total:g} / {required:g} h</td>
    <td>{_label(f"{unmet:g} h short", f"{unmet:g} h कमी")}</td><td>{debt:g} h</td></tr></tfoot></table>"""
    alerts = f"""<div class="facts">
    <div>{_label("Peak load", "अधिकतम भार")}<b>{peak:.2f} kVA</b></div>
    <div>{_label("Fixed load infeasible", "स्थिर भार सीमा पार")}<b>{len(fixed) * 15} min</b></div>
    <div>Runtime gap · शेष घंटे<b>{runtime_gap:g} h</b></div>
    <div>Operator vetoes · संचालक की रोक<b>{
        _label(f"{veto_count} {veto_unit}", f"{veto_count} पंप अंतराल")
    }</b></div></div>
    <p>{_label("Escalate fixed load above limit", "सीमा पार होने पर सूचना दें")} · <b>{_ranges(fixed)}</b></p>
    <p>{_label("Grid outage", "बिजली कटौती")} · <b>{_ranges(outage)}</b></p>
    <ul>{operator}</ul>"""
    return (
        table,
        alerts,
        dict(
            stock=[row["stock_start"] for row in rows] + [rows[-1]["stock_end"]],
            on=[row["on"] for row in rows],
            due=[row["due"] for row in rows],
            short=[sum(row["short_h"]) for row in rows],
            pumped=total,
            delivered=required - unmet,
            windows=windows,
            missed=missed,
        ),
    )


def _evidence(study, cases):
    """Show predeclared checks only for the matching evaluation and its verified score."""
    manifest = study / "manifest.json"
    if not manifest.exists():
        return None
    meta = json.loads(manifest.read_text())
    if meta.get("split") != "evaluation" or "scores.json" not in meta["outputs"]:
        return None
    report = json.loads((study / "scores.json").read_text())["actual"]
    if (report["rival"], report["candidate"]) != ("C", "D"):
        return None
    for index, arm in enumerate(("C", "D")):
        values = [c["policies"][arm] for c in cases]
        if (
            sum(v[0] for v in values) != report["misses"][index]
            or sum(v[1] for v in values) != report["windows"]
            or sum(v[2] > 1e-8 for v in values) != report["terminal_failures"][index]
        ):
            raise ValueError("scores.json differs from pairs.csv")
    return report


def render_study(study: Path) -> str:
    from dtg.dashboard.water_view import page

    groups, cfg, scores = _read(study)
    first = next(iter(groups.values()))
    key = first[0]
    cases = _comparison(scores)
    evidence = _evidence(study, cases)
    options = "".join(_option(arm, *[arm + " · " + s for s in ARMS[arm].split(" · ")]) for arm in groups)
    dates = []
    for t in range(0, len(first), 96):
        date = datetime.fromisoformat(first[t]["timestamp"])
        dates.append(_option(t // 96, date.date().isoformat(), date.date().isoformat()))
    trace = {}
    tables, alerts = [], []
    for arm, rows in groups.items():
        for t in range(0, len(rows), 96):
            name = f"{arm}-{t // 96}"
            table, events, trace[name] = _day(rows[t : t + 96], cfg)
            tables.append(f'<div data-case="{name}" hidden>{table}</div>')
            alerts.append(f'<div data-case="{name}" hidden>{events}</div>')
    payload = dict(
        trace=trace,
        cases=cases,
        evidence=evidence,
        names=ARMS,
        week=key["week"],
        cap=key["allowance"],
        profile=key["profile"],
        capacity=cfg["profiles"][key["profile"]],
        size=cfg["draw_size"],
    )
    total = sum(next(iter(c["policies"].values()))[1] for c in cases)
    return page(
        dates="".join(dates),
        options=options,
        tables="".join(tables),
        alerts="".join(alerts),
        digest=escape(key["inputs_sha256"][:12]),
        total=f"{total:,}",
        payload=json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace(
            "<", r"\u003c"
        ),
    )
