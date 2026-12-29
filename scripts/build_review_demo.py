"""Build the three standalone DT Guardian pages. Archives are read only, no network or git required."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "review/demo"
PRIVACY = (
    '<meta name="robots" content="noindex,nofollow,noarchive"><meta name="referrer" content="no-referrer">'
)
WATER_FOOTER = (
    '<footer style="padding:20px;text-align:center;font:15px system-ui">'
    '<a href="./index.html" style="color:#066352">DT Guardian · Main replay</a>'
    " &nbsp;·&nbsp; AI-assisted simulation</footer>"
)
FAMILIES = ("clustered", "sampled", "long", "legacy")
POLICIES = {
    "reserve_only": "Simple recharge",
    "reserve_tariff": "Recharge + tariff timing",
    "reserve_flex": "DT Guardian scheduling",
}
FIELDS = {
    "pump_shortfall_h": "Missed pump-hours",
    "peak_kva": "Peak (kVA)",
    "ev_unmet_kwh": "Unmet EV (kWh)",
    "essential_eens_kwh": "Unserved critical (kWh)",
}
QUESTION = (
    "When rooftop solar falls and the feeder is under stress, which pump can run now, "
    "how much battery should we keep for the clinic, and when must the local operator "
    "ask the utility for help?"
)


def rows(path):
    with (ROOT / "results" / path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def archived():
    """Recompute the four-family chart from matched worlds before rounding any values."""
    source = rows("reserve/samples.csv")
    result = {}
    for family in FAMILIES:
        grouped = {}
        for policy in POLICIES:
            subset = [r for r in source if r["family"] == family and r["policy"] == policy]
            grouped[policy] = {r["world"]: r for r in subset}
            if len(subset) != 12 or len(grouped[policy]) != 12:
                raise ValueError(f"Expected 12 worlds in {family}/{policy}")
        for world, row in grouped["reserve_flex"].items():
            for policy in POLICIES:
                other = grouped[policy][world]
                if other["inputs_sha256"] != row["inputs_sha256"] or int(other["steps"]) != 288:
                    raise ValueError(f"Unmatched 3-day input {world}/{policy}")
        result[family] = {
            policy: {
                f: mean(float(r[f]) for r in group.values()) for f in list(next(iter(group.values())))[6:]
            }
            for policy, group in grouped.items()
        }
    for row in rows("reserve/paired.csv"):
        fam, p, key = row["family"], row["comparator"], row["metric"]
        if fam in result and p in POLICIES:
            delta = result[fam]["reserve_flex"][key] - result[fam][p][key]
            if not math.isclose(delta, float(row["mean_delta"]), abs_tol=1e-8):
                raise ValueError(f"Paired difference mismatch {fam}/{p}/{key}")
    return result


def fallback(means):
    titles = "".join(f'<th scope="col">{v}</th>' for v in FIELDS.values())
    table = ""
    for key, name in POLICIES.items():
        cells = "".join(f"<td>{means[key][f]:.2f}</td>" for f in FIELDS)
        table += f'<tr><th scope="row">{name}</th>{cells}</tr>'
    guardian = means["reserve_flex"]
    cut = means["reserve_only"]["peak_kva"] - guardian["peak_kva"]
    rise = guardian["peak_kva"] - means["reserve_tariff"]["peak_kva"]
    more = means["reserve_tariff"]["ev_unmet_kwh"] - guardian["ev_unmet_kwh"]
    deficit = means["reserve_only"]["pump_shortfall_h"]
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>DT Guardian | Offline comparison</title>{PRIVACY}
<style>
body{{background:#f6f6ed;color:#113c33;max-width:900px;margin:auto;padding:5%;
font:17px/1.5 system-ui,sans-serif}}a{{color:#116a4d}}strong{{color:#007052}}
h1{{font-size:clamp(23px,4vw,36px);line-height:1.19;letter-spacing:-.03em}}
div{{overflow:auto}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
td,th{{padding:10px;text-align:right;border-bottom:1px solid #b4c9bc}}
th:first-child{{text-align:left}}tbody tr:last-child{{background:#15473a;color:white}}
small{{font-size:14px}} @media(max-width:650px){{body{{font-size:16px}}
table{{font-size:13px}} th,td{{padding:7px 3px}}}}
</style></head><body>
<header><strong>DT Guardian</strong> &nbsp; / &nbsp; Synthetic simulation · Offline table</header>
<h1>{QUESTION}</h1>
<p>All three policies reserve the same battery for a clinic and telecom. Local scheduling
eliminated the average {deficit:.2f} missed pump-hours and lowered the peak by {cut:.2f} kVA
versus simple recharge. Critical shortfall stayed the same.</p>
<div role="region" tabindex="0" aria-label="Policy outcomes">
<table><caption>12 paired cases with clustered outages · means per three days</caption>
<thead><tr><th scope="col">Policy</th>{titles}</tr></thead><tbody>{table}</tbody></table></div>
<p>Against tariff timing, scheduling recovered {more:.2f} kWh of vehicle charging at a
{rise:.2f} kVA higher peak. Differences use unrounded pairs. Pump runtime does not measure
water delivered. A lower peak cannot establish thermal safety.</p>
<p>These pump schedules stop at fixed times. In a separate exploratory replay, a four-hour
timer that could resume after a cut also met every pump target. With default chargers,
its mean peak was 232.16 kVA and it left 2.76 kWh of vehicle demand unmet.</p>
<h2>One decision</h2>
<p>At 15:30 on day three of clustered_06 the supply returned for one interval.
All three recharged at 15 kW with pumps off. None knew it would fail again at 15:45.
The old meter still read zero. Wait for a fresh reading before advising an operator.
The local rule checks remaining pump hours
and charger deadlines after reserving energy for critical loads. If the required work will not fit,
the proposed operator pauses scheduling and calls the utility. There is no live switching.</p>
<p><small>Source · results/reserve/samples.csv and paired.csv, matched by case and input hash.
Synthetic demand and imposed outages, 15-minute steps. Weather data by Open-Meteo.com (CC BY 4.0).
Lucknow reanalysis. Generated using Copernicus Climate Change Service information.</small></p>
<a href="index.html">Open the interactive replay</a></body></html>
"""


def render(means):
    """Embed one immutable snapshot, with no runtime dependency on fetch(), files or a server."""

    def read(path):
        return json.loads((ROOT / "review" / path).read_text(encoding="utf-8"))

    reserve = read("reserve/summary.json")
    trace = read("reserve/trace.json")
    solar = read("solar/summary.json")
    scenarios = read("solar/traces.json")["scenarios"]
    for family in FAMILIES:
        for policy in POLICIES:
            stats = reserve["families"][family]["means"][policy]
            for metric, value in means[family][policy].items():
                if not math.isclose(value, stats[metric], abs_tol=1e-8):
                    raise ValueError(f"Archive mismatch {family}/{policy}/{metric}")

    for policy in POLICIES:
        steps = trace["policies"][policy]
        if len(steps) != 288 or trace["step_min"] != 15:
            raise ValueError("Incomplete replay")
        metrics = {
            "peak_kva": max(s["actual_kva"] for s in steps),
            "essential_eens_kwh": sum(s["shortfall_kwh"] for s in steps),
            "final_battery_kwh": steps[-1]["battery_after_kwh"],
            "pump_shortfall_h": sum(
                max(0, trace["daily_target_h"] - hours) for s in steps[95::96] for hours in s["pump_today_h"]
            ),
        }
        for metric, value in metrics.items():
            if not math.isclose(value, reserve["example"][policy][metric], abs_tol=1e-6):
                raise ValueError(f"Reconstructed case mismatch {policy}/{metric}")

    costs = {
        row["tier"]: {
            k: float(v)
            for k, v in row.items()
            if k.startswith(("core_capex", "core_annual", "core_inr", "core_net", "operator"))
        }
        for row in rows("lean_core.csv")
    }
    storage = {r["case"]: r for r in rows("service_v1/payer/storage_costs.csv")}
    data = {
        "reserve": reserve,
        "catchup": read("catchup/summary.json")["counter"],
        "unmanaged": read("catchup/unmanaged.json")["means_and_count"],
        "trace": trace,
        "solar": solar,
        "scenarios": scenarios,
        "costs": costs,
        "storage": storage,
    }
    substitutions = {
        "STYLE": (DEMO / "app.css").read_text(encoding="utf-8"),
        "SCENE": (DEMO / "neighbourhood.svg").read_text(encoding="utf-8"),
        "APP": (DEMO / "app.js").read_text(encoding="utf-8"),
        "QUESTION": QUESTION,
        "PRIVACY": PRIVACY,
        "DATA": json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c"),
    }
    page = (DEMO / "page.html.in").read_text(encoding="utf-8")
    for key, value in substitutions.items():
        page = page.replace(f"@@{key}@@", value)
    return page


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fallback-only", action="store_true")
    parser.add_argument("--out", default=DEMO, type=Path)
    args = parser.parse_args()
    means = archived()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "fallback.html").write_text(fallback(means["clustered"]), encoding="utf-8", newline="\n")
    if not args.fallback_only:
        (args.out / "index.html").write_text(render(means), encoding="utf-8", newline="\n")
        # Wrap the archived study without altering its controller, evidence or original file.
        water = (ROOT / "results/service_v1/water-replay.html").read_text(encoding="utf-8")
        if water.count("</title>") != 1 or water.count("</body>") != 1:
            raise ValueError("Review the water replay layout before packaging")
        water = water.replace("</title>", "</title>" + PRIVACY).replace("</body>", WATER_FOOTER + "</body>")
        (args.out / "water-replay.html").write_text(water, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
