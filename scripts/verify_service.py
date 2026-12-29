"""Verify the submission's recorded study on Python 3.12 without installing dependencies.

Run from any directory with python scripts/verify_service.py. This checks the archived
records and calculations. It does not train a model, simulate new cases, or require Git.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path

STUDY = Path(__file__).resolve().parents[1] / "results/service_v1"
POLICIES = ("A", "B", "C", "D", "E", "E_model")


def check(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def rows(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def report(study=STUDY):
    lock = study.parents[1] / "config/service_lock.json"
    for directory, count, revision in (
        (study / "development", 520, "a50b03d2e6684ccae232fef7ced9f08cc73f7866"),
        (study, 1040, "8e039afddd1207be838f54e646aea9d37c5d3dbd"),
    ):
        m = load(directory / "manifest.json")
        check(
            m["git_sha"] == revision and (m["rival"], m["candidate"]) == ("C", "D"),
            "Study revision or arms changed",
        )
        check(m["synthetic"] and not m["git_dirty"] and m["policy_weeks"] == count, "Study status changed")
        check(
            m["selection_sha256"] == digest(lock) == digest(study / "development/selection.json"),
            "Selection lock mismatch",
        )
        check(m["inputs"] == load(lock)["inputs"], "Archived input list differs from development lock")
        for file, sha in m["outputs"].items():
            check(digest(directory / file) == sha, f"Changed study output: {file}")
    data = rows(study / "pairs.csv")
    for field, expected_values in {
        "week": set(map(str, range(1, 14))),
        "profile": {"short", "buffered"},
        "allowance": {"0.8", "0.9", "1.0", "unlimited"},
        "solar": {"actual", "smooth", "zero"},
    }.items():
        check({r[field] for r in data} == expected_values, f"Settings changed for {field}")
    groups = defaultdict(dict)
    for r in data:
        key = (int(r["week"]), r["profile"], r["allowance"], r["solar"])
        check(
            r["status"] == "ok" and int(r["windows"]) == 56 and r["controller"] not in groups[key],
            f"Invalid pair {key}",
        )
        check(sum(int(r[f"lane_{i}_misses"]) for i in range(1, 5)) == int(r["misses"]), f"Lane counts {key}")
        groups[key][r["controller"]] = r
    check(len(groups) == 312 and len(data) == 1040, "Incomplete policy grid")
    for key, g in groups.items():
        check(set(g) == set(POLICIES if key[3] == "actual" else ("C", "D")), f"Policy mismatch {key}")
        check(len({r["inputs_sha256"] for r in g.values()}) == 1, f"Unpaired inputs {key}")
    actual = [g for k, g in groups.items() if k[3] == "actual"]
    outcome = {}
    for policy in POLICIES:
        group = [g[policy] for g in actual]
        outcome[policy] = {
            "collections": sum(int(r["windows"]) for r in group),
            "missed": sum(int(r["misses"]) for r in group),
            "below_reserve": sum(float(r["end_deficit_h"]) > 0 for r in group),
            "met_all_and_restored": sum(
                int(r["misses"]) == 0 and float(r["end_deficit_h"]) == 0 for r in group
            ),
        }
    for stat, expected in [
        ("collections", [5824] * 3),
        ("missed", [540, 69, 68]),
        ("below_reserve", [32, 44, 61]),
        ("met_all_and_restored", [57, 58, 43]),
    ]:
        check([outcome[p][stat] for p in "BCD"] == expected, f"Published {stat} disagrees with records")
    check([outcome[p]["missed"] for p in ("E", "E_model")] == [68, 68], "Forecast comparison changed")
    gain = {k: int(g["C"]["misses"]) - int(g["D"]["misses"]) for k, g in groups.items()}
    check(
        {k: v for k, v in gain.items() if v and k[3] == "actual"} == {(4, "short", "0.9", "actual"): 1},
        "Meter gain moved",
    )
    solar = {s: sum(v for k, v in gain.items() if k[3] == s) for s in ("actual", "smooth", "zero")}
    check(list(solar.values()) == [1, 1, 2], "Solar contrast changed")
    score = load(study / "scores.json")["actual"]
    check(not score["passed"] and score["ci_pp"][0] == 0, "Primary decision changed")
    check(score["misses"] == [69, 68] and score["terminal_failures"] == [44, 61], "Primary totals changed")
    failed = {name for name, ok in score["checks"].items() if not ok}
    check(failed == {"enough_events", "material", "paired_interval", "terminal"}, "Failed checks changed")
    payer = study / "payer"
    meta = load(payer / "manifest.json")
    check(meta["git_sha"] == m["git_sha"] and not meta["git_dirty"], "Payer revision changed")
    for file, sha in meta["inputs_sha256"].items():
        path = (study if file == "pairs.csv" else study.parents[1]) / file
        check(digest(path) == sha, f"Payer input changed: {file}")
    (cost,) = [
        r
        for r in rows(payer / "service.csv")
        if r["case"] == "central"
        and r["rival"] == "C"
        and r["candidate"] == "D"
        and float(r["share"]) == float(r["offseason"]) == 0
    ]
    premium = float(cost["candidate_cost_inr"]) - float(cost["rival_cost_inr"])
    gap = premium - float(cost["loss_credit_inr"])
    check(
        premium == 2788 and round(gap, 2) == 2781.55 and abs(gap - float(cost["funder_gap_inr"])) < 1e-7,
        "Payer gap changed",
    )
    samples = rows(payer / "storage_replay.csv")
    check(len({r["world_sha256"] for r in samples}) == 1 and len(samples) == 6, "Unpaired storage test")
    for r in samples:
        check(float(r["outage_min"]) == 1080, "Outage duration changed")
        if r["policy"] in {"reserve_only", "reserve_flex"}:
            check(
                float(r["nameplate_kwh"]) == 30 and float(r["initial_kwh"]) == float(r["final_kwh"]) == 28.5,
                "Reserve not restored",
            )
    storage = {r["policy"]: round(float(r["essential_eens_kwh"]), 2) for r in samples}
    check(
        [storage[p] for p in ("none", "reserve_only", "reserve_flex")] == [144.30, 71.62, 71.62],
        "Critical energy changed",
    )
    return {
        "study_commit": m["git_sha"],
        "policy_weeks": len(data),
        "weather_based_solar": outcome,
        "extra_fills_meter_vs_local": solar,
        "meter_test_passed": score["passed"],
        "annual_meter_premium_inr": premium,
        "utility_gap_inr": round(gap, 2),
        "separate_storage_shortfall_kwh": storage,
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
