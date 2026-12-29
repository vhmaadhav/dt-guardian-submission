"""Audit the reserve archive and the recorded simulation for a history-free review.

Default checks use only Python's standard library. The optional rebuild imports
the project simulator and writes derived review files only, never the archive.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from dataclasses import replace
from pathlib import Path
from statistics import fmean

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results/reserve"
OUT = ROOT / "review/reserve"
FOCUS = "clustered_06"
FAILURE = "clustered_04"
FLEX = "reserve_flex"
POLICIES = ("battery_only", "reserve_only", "reserve_tariff", FLEX)
FAMILIES = ("clustered", "long", "sampled", "legacy")
EPS = 1e-7
FIXED = "outage_6h_30kwh_busbar"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def close(x, y, label, tolerance=EPS):
    if not math.isclose(float(x), float(y), rel_tol=0, abs_tol=tolerance):
        raise ValueError(f"{label} mismatch: {x} vs {y}")


def records(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    text = json.dumps(data, separators=(",", ":"), allow_nan=False)
    path.write_bytes((text + "\n").encode())


def scores(row):
    return {
        k: float(v) for k, v in row.items() if k not in {"world", "family", "seed", "policy", "inputs_sha256"}
    }


def aggregate(rows, pairs):
    cells = {(r["world"], r["policy"]): scores(r) for r in rows}
    families = {}
    for family in FAMILIES:
        worlds = sorted({r["world"] for r in rows if r["family"] == family})
        family_data = {"n": len(worlds), "means": {}, "counts": {}, "paired": {}}
        for policy in POLICIES:
            arm = [cells[w, policy] for w in worlds]
            family_data["means"][policy] = {k: fmean(r[k] for r in arm) for k in arm[0]}
            family_data["counts"][policy] = {
                "over_120c": sum(r["max_hot_spot_c"] > 120 for r in arm),
                "over_criterion": sum(r["minutes_over_normal_criterion_min"] > 0 for r in arm),
                "over_rating": sum(r["peak_kva"] > 200 for r in arm),
                "interruptions": sum(r["outage_min"] > 0 for r in arm),
                "alerts": sum(r["insufficient_flex_events_n"] for r in arm),
            }
            if policy != FLEX:
                family_data["paired"][policy] = {
                    r["metric"]: {
                        k: float(v) for k, v in r.items() if k not in {"family", "comparator", "metric"}
                    }
                    for r in pairs
                    if r["family"] == family and r["comparator"] == policy
                }
        families[family] = family_data
    interrupted = {r["world"] for r in rows if float(r["outage_min"]) > 0}
    bound = {
        p: sum(
            abs(cells[w, p]["essential_eens_kwh"] - cells[w, p]["minimum_eens_kwh"]) <= EPS
            for w in interrupted
        )
        for p in POLICIES
    }
    return {
        "families": families,
        "example": {p: cells[FOCUS, p] for p in POLICIES},
        "runs": len(rows),
        "interrupted_worlds": len(interrupted),
        "at_minimum": bound,
        "comms_excess_h": cells["comms_failure_contiguous", FLEX]["pump_excess_h"],
    }


def rounded(x):
    return round(float(x), 8)


def replay(spec, policy, archived):
    """Apply the same mask, plans, plant and independent audit as reserve_study.evaluate."""
    from dtg.experiments import reserve_study as study

    name = "tariff_dr" if policy == "reserve_tariff" else policy
    run = study.ScenarioRun({**spec, "controller": {"name": name}})
    reserve = study.ReserveOnly(run.cfg, run.plant, run.loads, run.params, run.criterion, None)
    battery = run.plant.bess
    critical_ids = run.loads.meta.loc[run.loads.meta.critical_bus, "id"]
    critical_kw = run.loads.p_kw[critical_ids].sum(axis=1)
    floor = study.minimum_eens_kwh(critical_kw, run.supply, battery)
    fingerprint = study._inputs(run)
    steps = []
    prior_kva = 0.0
    for i in range(run.n_steps):
        ctx = run.begin_step(i)
        visible = study.hide_future(ctx)
        supply = visible.signals.supply_available
        require(supply[0] == ctx.supply and supply[1:].all(), "unmasked supply")
        plan = run.plan_with(run.controller, visible)
        if policy == "reserve_tariff":
            charge = run.plan_with(reserve, visible)
            plan = replace(plan, actions=plan.actions + charge.actions)
        mark = len(run.events)
        record = run.apply(ctx, plan)
        row = record.row
        cap = base = available = None
        if policy == FLEX and ctx.supply:
            cap = rounded(row["headroom_kva_applied"])
            base = rounded(max(0, ctx.obs.dt_kva - prior_kva))
            available = rounded(max(0, cap - base))
            prior_kva = run.controller.last_dispatch_kva
        else:
            prior_kva = 0.0
        alerts = [
            f"{e.payload['code']}: {e.payload['message']}"
            for e in run.events[mark:]
            if e.type == "ESCALATION"
        ]
        reasons = [
            {"id": a.load_id, "kw": rounded(a.kw), "reason": a.why.reason, "requirement": a.why.requirement}
            for a in plan.actions
            if a.t == ctx.t and (a.load_id in run.pump_ids or a.load_id == "BESS")
        ]
        steps.append(
            dict(
                t=ctx.t.isoformat(),
                supply=ctx.supply,
                pv_kw=rounded(row["pv_kw"]),
                pv_potential_kw=rounded(ctx.pv_kw),
                ambient_c=rounded(ctx.obs.ambient_c),
                meter_kva=rounded(ctx.obs.dt_kva),
                cap_kva=cap,
                base_kva=base,
                available_kva=available,
                actual_kva=rounded(record.kva),
                net_kw=rounded(row["dt_p_kw"]),
                battery_before_kwh=rounded(ctx.obs.bess_soc * battery.energy_kwh),
                battery_after_kwh=rounded(battery.soc * battery.energy_kwh),
                charge_kw=rounded(max(0, -row["bess_p_kw"])),
                discharge_kw=rounded(max(0, row["bess_p_kw"])),
                pump_kw=[rounded(record.result.p_kw[k]) for k in run.pump_ids],
                pump_today_h=[rounded(run.pump_day_h[k, ctx.t.date()]) for k in run.pump_ids],
                ev_kw=rounded(row["ev_kw"]),
                critical_kw=rounded(critical_kw.iloc[i]),
                shortfall_kwh=rounded(row["critical_unserved_kw"] * run.step_h),
                reasons=reasons,
                alerts=alerts,
                hot_spot_c=rounded(row["hot_spot_c"]),
            )
        )
    result = run.finish(write=False)
    study.audit_trace(run)
    metrics = study.compute(result)
    pumps = result.load_tables["pump_run_by_day"]
    values = {
        "steps": run.n_steps,
        "minimum_eens_kwh": floor,
        "final_battery_kwh": battery.soc * battery.energy_kwh,
        "pump_excess_h": (pumps.run_h - pumps.target_run_h).clip(lower=0).sum(),
        **{k: result.summary[k] for k in study.BOUNDARY},
        **{k: metrics[k] for k in study.METRICS},
    }
    require(values.keys() == scores(archived).keys(), "archive columns changed")
    for key, val in values.items():
        close(val, archived[key], f"{spec['name']} {policy} {key}")
    pump = run.flex[run.pump_ids[0]]
    meta = dict(
        rated_kva=run.params.rated_kva,
        step_min=int(run.step_min),
        battery_kwh=battery.energy_kwh,
        pump_ids=run.pump_ids,
        daily_target_h=pump.daily_run_h,
        pump_rating_kw=pump.p_max_kw,
        inputs_sha256=fingerprint,
        archive_inputs_sha256=archived["inputs_sha256"],
    )
    print(
        f"{spec['name']} {policy}: {len(values)} metrics matched. Input SHA-256 {fingerprint}. "
        f"Archive byte match: {fingerprint == archived['inputs_sha256']}"
    )
    return meta, steps


def make_trace(rows):
    from dtg.experiments import reserve_report, reserve_study

    reserve_study.verify(SOURCE)
    reserve_report.verify_replay(SOURCE)
    specs = {w["name"]: w for w in load(SOURCE / "worlds.json")}
    cells = {(r["world"], r["policy"]): r for r in rows}
    policies = {}
    meta = None
    for p in POLICIES[1:]:
        new, policies[p] = replay(specs[FOCUS], p, cells[FOCUS, p])
        require(meta is None or meta == new, "replays have unequal inputs")
        meta = new
    failure_meta, steps = replay(specs[FAILURE], FLEX, cells[FAILURE, FLEX])
    errors = [(i, s) for i, s in enumerate(steps) if s["alerts"]]
    count = sum(len(s["alerts"]) for _, s in errors)
    close(count, cells[FAILURE, FLEX]["insufficient_flex_events_n"], "failure alerts")
    i, s = errors[0]
    return dict(
        world=FOCUS,
        focus=254,
        **meta,
        policies=policies,
        failure=dict(world=FAILURE, policy=FLEX, step=s, index=i, count=count, **failure_meta),
    )


# Anchor verification to the archive under review, including the two manifests
# which themselves bind all tables and the historical Monte Carlo input files.
PINS = {
    SOURCE / "manifest.json": "c4cf8bbd03895f237506516ac1a9650ddeb32cb59dab26136f511a1701e3e8a1",
    SOURCE / "replay_manifest.json": "ad5891f0fba7f0a40276574e92888242dc316d5d78142b9e43716ac557efdd3f",
    ROOT / "results/headline.csv": "bd22566fccc33ae76cdfed552e05a0668576ab9751a28af46e7adb42ca704395",
    ROOT / "scenarios" / f"{FIXED}.yaml": "d67e3f9e80360483bbdeaefd8b560fed2c020589e9096823d10f3da14cb2c020",
}
RESAMPLES_SHA256 = "5717ee484bbba242e791d079a3d487aa2ccc425a0c1205e6a3955ccc4e75c470"
METRICS = (
    "essential_eens_kwh",
    "peak_kva",
    "max_hot_spot_c",
    "minutes_over_normal_criterion_min",
    "ev_unmet_kwh",
    "pump_shortfall_h",
    "flex_kwh_solar_window_kwh",
    "pv_self_consumption_kwh",
    "tod_energy_cost_inr",
)


def check_archive():
    for path, expected in PINS.items():
        require(digest(path) == expected, f"archive checksum mismatch for {path.name}")
    manifest = load(SOURCE / "manifest.json")
    replay_meta = load(SOURCE / "replay_manifest.json")
    for meta in manifest, replay_meta:
        require(meta["git_dirty"] is False and meta["synthetic"] is True, "wrong study provenance")
        for file, expected in meta["sha256"].items():
            require(digest(SOURCE / file) == expected, f"archive checksum mismatch for {file}")
    require(manifest["seed"] == 20261219 and tuple(manifest["policies"]) == POLICIES, "wrong study")
    rows = records(SOURCE / "samples.csv")
    specs = {w["name"]: w for w in load(SOURCE / "worlds.json")}
    require(len(rows) == manifest["runs"] == 224 and len(specs) == 56, "incomplete reserve study")
    require(sum(int(r["steps"]) for r in rows) == manifest["steps"], "study duration changed")
    check_worlds(rows, specs)
    return rows, specs


def check_worlds(rows, specs):
    shared = {}
    seen = set()
    for r in rows:
        w, p = r["world"], r["policy"]
        require((w, p) not in seen and w in specs and p in POLICIES, f"duplicate or extra {w} {p}")
        seen.add((w, p))
        spec = specs[w]
        require(int(r["seed"]) == spec["seed"] and r["family"] == spec["family"], f"incorrect case {w}")
        key = tuple(
            r[k]
            for k in (
                "inputs_sha256",
                "steps",
                "minimum_eens_kwh",
                "outage_min",
                "ev_eligible_sessions_n",
                "ev_truncated_sessions",
                "ev_truncated_requested_kwh",
            )
        )
        require(shared.setdefault(w, key) == key, f"unmatched inputs in {w}")
        values = scores(r)
        require(all(math.isfinite(v) for v in values.values()), f"non-finite measurement in {w}")
        gap = values["essential_eens_kwh"] - values["minimum_eens_kwh"]
        require(gap >= -EPS and (p == "battery_only" or gap <= EPS), f"invalid battery bound in {w} {p}")
        if spec["family"] in FAMILIES:
            require(values["steps"] == 288, "unexpected duration")
    require(len(seen) == len(specs) * len(POLICIES), "missing policy")


def bootstrap_weights(raw):
    """Each ASCII hex digit addresses one of 12 sorted paired worlds."""
    require(hashlib.sha256(raw).hexdigest() == RESAMPLES_SHA256, "unexpected bootstrap indices")
    return [tuple(int(c, 16) for c in line) for line in raw.decode("ascii").splitlines()]


def interval(values, draws):
    if min(values) == max(values):
        return values[0], values[0]
    means = sorted(sum(values[j] for j in draw) / len(draw) for draw in draws)

    def quantile(q):
        index = q * (len(means) - 1)
        lower = int(index)
        return means[lower] + (index - lower) * (means[lower + 1] - means[lower])

    return quantile(0.025), quantile(0.975)


def check_pairs(rows, pairs, draws):
    expected = {(family, base, key) for family in FAMILIES for base in POLICIES[:-1] for key in METRICS}
    require(len(pairs) == len(expected), "incomplete paired table")
    cells = {(r["world"], r["policy"]): scores(r) for r in rows}
    for row in pairs:
        family, base, key = row["family"], row["comparator"], row["metric"]
        label = family, base, key
        require(label in expected, f"duplicate or unexpected pair {label}")
        expected.remove(label)
        worlds = sorted({r["world"] for r in rows if r["family"] == family})
        require(len(worlds) == 12, "unequal family size")
        diffs = [cells[w, FLEX][key] - cells[w, base][key] for w in worlds]
        diffs = [0.0 if abs(d) < EPS else d for d in diffs]
        lo, hi = interval(diffs, draws)
        calculated = dict(
            n=len(diffs),
            mean_delta=fmean(diffs),
            ci_low=lo,
            ci_high=hi,
            min_delta=min(diffs),
            max_delta=max(diffs),
            lower=sum(d < 0 for d in diffs),
            equal=diffs.count(0),
            higher=sum(d > 0 for d in diffs),
        )
        for k, v in calculated.items():
            close(row[k], v, f"{label} {k}", 1e-9)


def check_history():
    history = ROOT / "results/mc"
    meta = load(SOURCE / "replay_manifest.json")
    for name, expected in meta["historical_files_sha256"].items():
        require(digest(history / name) == expected, f"historical checksum mismatch for {name}")
    archive = load(history / "manifest.json")
    require(
        archive["git_sha"] == meta["historical_git_sha"] and not archive["git_dirty"], "historical revision"
    )
    draws = records(history / "draws.csv")
    rows = records(history / "samples.csv")
    replay_rows = records(SOURCE / "replay.csv")
    require(len(draws) == len(replay_rows) == meta["worlds"] == 40 and len(rows) == 160, "historical count")
    cells = {}
    for row, cell in zip(rows, archive["cells"], strict=True):
        require(
            all(str(cell[k]) == row[k] for k in ("sample", "seed", "controller", "scenario", "spec_sha256")),
            "inconsistent historical row",
        )
        require(row["scenario"] == FIXED and float(row["outage_min"]) == 1080, "wrong historical outage")
        cells[row["sample"], row["controller"]] = row
    counts = dict.fromkeys(("dt_guardian", "battery_only", "reserve_only"), 0)
    for i, (draw, r) in enumerate(zip(draws, replay_rows, strict=True)):
        require(
            draw["sample"] == r["sample"] == str(i) and draw["seed"] == r["seed"], "historical replay key"
        )
        for policy in counts:
            value = float(r["reserve_only_eens_kwh"])
            if policy != "reserve_only":
                original = cells[str(i), policy]
                require(original["seed"] == draw["seed"], "unpaired draw")
                value = float(original["essential_eens_kwh"])
                close(r[f"historical_{policy}_eens_kwh"], value, "historical score")
            gap = value - float(r["minimum_eens_kwh"])
            require(gap >= -EPS, "negative battery gap")
            close(gap, r[f"{policy}_gap_kwh"], "historical gap")
            counts[policy] += abs(gap) <= EPS
        close(r["historical_dt_guardian_eens_kwh"], r["reserve_only_eens_kwh"], "draw tie")
    require(counts == meta["at_minimum"], "historical bound counts")
    headline = [r for r in records(ROOT / "results/headline.csv") if r["scenario"] == FIXED]
    require(len(headline) == 9, "missing headline arms")
    for row in headline:
        require(
            float(row["bess_kwh"]) == 30
            and row["bess_topology"] == "lv_busbar"
            and float(row["outage_min"]) == 1080,
            "headline storage or duration mismatch",
        )
    return {
        "draws": len(draws),
        "at_minimum": counts,
        "headline_shortfall_kwh": {r["controller"]: float(r["essential_eens_kwh"]) for r in headline},
    }


def check_steps(steps, world, policy, expected):
    from datetime import datetime, timedelta

    require(len(steps) == 288, "incomplete trace")
    start = datetime.fromisoformat(world["days"]["start"] + "T00:00:00+05:30")
    windows = world["events"]["overrides"]["outages"]
    dt = 0.25
    energy = world["overrides"]["bess.soc_init"] * world["bess_kwh"]
    daily = []
    cost = 0
    for i, s in enumerate(steps):
        t = start + timedelta(minutes=i * 15)
        require(s["t"] == t.isoformat(), "incorrect replay timestamp")
        outage = any(a <= t.strftime("%Y-%m-%d %H:%M:%S") < b for a, b in windows)
        require(s["supply"] is not outage, "incorrect replay outage")
        close(s["pv_kw"], 0 if outage else s["pv_potential_kw"], "realised solar")
        if i:
            close(s["meter_kva"], steps[i - 1]["actual_kva"], "lagged meter")
        close(s["battery_before_kwh"], energy, "initial charge")
        charge = 0 if outage else min(15, (28.5 - energy) / (0.95 * dt))
        discharge = min(s["critical_kw"], 15, (energy - 3) * 0.95 / dt) if outage else 0
        close(s["charge_kw"], charge, "recharge")
        close(s["discharge_kw"], discharge, "delivery")
        shortfall = (s["critical_kw"] - discharge) * dt if outage else 0
        close(s["shortfall_kwh"], shortfall, "critical deficit")
        energy = s["battery_before_kwh"] + dt * (0.95 * charge - discharge / 0.95)
        close(s["battery_after_kwh"], energy, "charge balance")
        if i % 96 == 0:
            daily.append([0.0] * 4)
        for j, kw in enumerate(s["pump_kw"]):
            require(0 <= kw <= 3.7 and (kw == 0 or not outage), "pump limit")
            daily[-1][j] += kw * dt / 3.7
            close(daily[-1][j], s["pump_today_h"][j], "pump runtime")
        if policy == FLEX and not outage:
            close(s["available_kva"], max(0, s["cap_kva"] - s["base_kva"]), "available kVA")
        prices = 6.50 * (0.85 if 5 <= t.hour < 10 else 1.15 if t.hour >= 19 or t.hour < 3 else 1)
        ev_price = 7.70 * (0.8 if 9 <= t.hour < 16 else 1)
        cost += dt * (max(s["net_kw"] - s["ev_kw"], 0) * prices + s["ev_kw"] * ev_price)
    totals = dict(
        peak_kva=max(s["actual_kva"] for s in steps),
        max_hot_spot_c=max(s["hot_spot_c"] for s in steps),
        outage_min=sum(not s["supply"] for s in steps) * 15,
        pump_shortfall_h=sum(max(4 - h, 0) for day in daily for h in day),
        pump_excess_h=sum(max(h - 4, 0) for day in daily for h in day),
        essential_eens_kwh=sum(s["shortfall_kwh"] for s in steps),
        pv_self_consumption_kwh=sum(max(s["pv_kw"] + min(0, s["net_kw"]), 0) for s in steps) * dt,
        insufficient_flex_events_n=sum(len(s["alerts"]) for s in steps),
        final_battery_kwh=energy,
        tod_energy_cost_inr=cost,
    )
    for k, v in totals.items():
        close(v, expected[k], f"{policy} {k}", 1e-5)


def check_trace(trace, rows, specs):
    require(trace["world"] == FOCUS and trace["focus"] == 254, "wrong case")
    require(tuple(trace["policies"]) == POLICIES[1:], "missing policy trace")
    cells = {(r["world"], r["policy"]): r for r in rows}
    for p, steps in trace["policies"].items():
        archived = cells[FOCUS, p]
        require(trace["archive_inputs_sha256"] == archived["inputs_sha256"], "incorrect reference inputs")
        check_steps(steps, specs[FOCUS], p, scores(archived))
        require(
            steps[254]["supply"] and not steps[253]["supply"] and not steps[255]["supply"],
            "restoration is not a single step",
        )
    f = trace["failure"]
    require(f["world"] == FAILURE and f["step"]["alerts"] and f["policy"] == FLEX, "failure missing")
    close(f["count"], cells[FAILURE, FLEX]["insufficient_flex_events_n"], "failure count")
    require(f["archive_inputs_sha256"] == cells[FAILURE, FLEX]["inputs_sha256"], "wrong failure reference")


def build_resamples():
    import numpy as np

    draws = np.random.default_rng(20261219).integers(0, 12, size=(10000, 12))
    return "".join("".join(format(j, "x") for j in draw) + "\n" for draw in draws).encode("ascii")


def review(write=False):
    rows, specs = check_archive()
    pairs = records(SOURCE / "paired.csv")
    path = OUT / "resamples.txt"
    raw = build_resamples() if write else path.read_bytes()
    check_pairs(rows, pairs, bootstrap_weights(raw))
    summary = aggregate(rows, pairs)
    summary["history"] = check_history()
    trace = make_trace(rows) if write else load(OUT / "trace.json")
    check_trace(trace, rows, specs)
    if write:
        OUT.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        save(OUT / "summary.json", summary)
        save(OUT / "trace.json", trace)
        save(
            OUT / "manifest.json",
            {
                "purpose": "Internal review only. Synthetic simulation with Lucknow weather reanalysis.",
                "archive_revision": load(SOURCE / "manifest.json")["git_sha"],
                "simulator_revision": "1a3e314318314340ccc0f1ada46f28f367654251",
                "sha256": {p.name: digest(p) for p in (path, OUT / "trace.json", OUT / "summary.json")},
            },
        )
    require(summary == load(OUT / "summary.json"), "summary differs from recalculated archive")
    manifest = load(OUT / "manifest.json")
    for name in ("trace.json", "summary.json", "resamples.txt"):
        require(digest(OUT / name) == manifest["sha256"][name], f"review checksum mismatch for {name}")
    return summary, trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="rerun selected traces with simulator dependencies"
    )
    args = parser.parse_args()
    s, t = review(args.write)
    print("Verified 224 archived runs, 108 paired estimates and intervals, 40 matched historical draws.")
    print(f"Battery bound in {s['interrupted_worlds']} interrupted cases: {s['at_minimum']}")
    print("Clustered means: critical kWh, missed pump-hours, unmet EV kWh, peak kVA, energy proxy INR.")
    for p, row in s["families"]["clustered"]["means"].items():
        print(
            p,
            *(
                f"{row[k]:.2f}"
                for k in (
                    "essential_eens_kwh",
                    "pump_shortfall_h",
                    "ev_unmet_kwh",
                    "peak_kva",
                    "tod_energy_cost_inr",
                )
            ),
        )
    print("Verified three 288-step recorded traces. Within-archive policy input hashes match.")
    print(f"Reconstruction input bytes match archive: {t['inputs_sha256'] == t['archive_inputs_sha256']}")


if __name__ == "__main__":
    main()
