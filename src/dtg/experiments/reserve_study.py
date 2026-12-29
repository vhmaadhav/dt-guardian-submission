"""Paired, unannounced-outage experiments. All loads and interruptions are synthetic.

Run from a clean checkout with python -m dtg.experiments.reserve_study --workers 3.
Use --verify to recheck a bundle and --out to replay into another directory.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import platform
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from dtg.config import load_assumptions, repo_root, value
from dtg.dispatch.reserve import ReserveOnly
from dtg.experiments._common import csv_text, package_version, text_sha256
from dtg.experiments.metrics import compute
from dtg.experiments.montecarlo import bootstrap_ci
from dtg.experiments.reserve_bound import minimum_eens_kwh
from dtg.experiments.trace_audit import audit_trace
from dtg.forecasting.base import QuantileForecast
from dtg.rng import rng
from dtg.simulator.run import ScenarioRun, StepContext, git_metadata

SEED = 20261219
POLICIES = ("battery_only", "reserve_only", "reserve_tariff", "reserve_flex")
ANCHORS = (
    "legacy_dt",
    "hot_evening",
    "overloaded_1p5",
    "outage_6h_30kwh_busbar",
    "heatwave_alert_2024",
    "high_pv_100pct_bess_busbar",
    "noisy_meter",
    "comms_failure",
)
FAMILIES = ("legacy", "sampled", "long", "clustered")
METRICS = (
    "essential_eens_kwh",
    "outage_min",
    "peak_kva",
    "max_hot_spot_c",
    "max_top_oil_c",
    "minutes_over_normal_criterion_min",
    "loss_of_life_h",
    "voltage_violation_minutes",
    "max_reverse_flow_kw",
    "curtailed_kwh",
    "ev_completion_pct",
    "ev_eligible_sessions_n",
    "ev_unmet_kwh",
    "pump_shortfall_h",
    "flex_kwh_solar_window_kwh",
    "pv_self_consumption_kwh",
    "tod_energy_cost_inr",
    "insufficient_flex_events_n",
)
BOUNDARY = ("ev_truncated_sessions", "ev_truncated_requested_kwh", "ev_truncated_delivered_kwh")
EPS = 1e-7


def _scenario(name):
    return yaml.safe_load((repo_root() / "scenarios" / f"{name}.yaml").read_text())


def _uniform(g, low, high):
    # Match the archived Linux draws. Some NumPy builds fuse the multiply-add in
    # Generator.uniform, moving a JSON float by one ULP on Apple Silicon.
    return float(low) + (float(high) - float(low)) * float(g.random())


def worlds():
    """Eight named checks and twelve independent seeds in each of four stress families."""
    specs = []
    for name in ANCHORS:
        spec = _scenario(name)
        if name in {"noisy_meter", "comms_failure"}:
            # Disjoint hot days have no fully observed overnight EV sessions.
            spec["days"] = {"pick": "hottest_contiguous", "n": 3}
            spec["name"] += "_contiguous"
        specs.append({**spec, "family": "anchor"})

    cfg = load_assumptions()
    low, high = cfg["loads"]["mc_load_multiplier"]["range"]
    soc_low = cfg["bess"]["soc_init"]["range"][0]
    soc_high = value(cfg, "bess.soc_max")
    for family in FAMILIES:
        for k in range(12):
            g = rng(SEED, "reserve", family, str(k))
            spec = _scenario("legacy_dt" if family == "legacy" else "outage_6h_30kwh_busbar")
            spec.pop("description", None)
            spec.update(name=f"{family}_{k:02}", family=family, seed=int(g.integers(1, 2**31)))
            overrides = spec.setdefault("overrides", {})
            overrides["loads.mc_load_multiplier"] = _uniform(g, low, high)
            if family != "legacy":
                start = date(int(g.choice([2024, 2025])), 4, 1) + timedelta(days=int(g.integers(0, 89)))
                spec["days"] = {"start": str(start), "end": str(start + timedelta(days=3))}
                overrides["bess.soc_init"] = _uniform(g, soc_low, soc_high)
                events = spec["events"]["overrides"]
                del events["outages_local"]
                if family == "sampled":
                    events["outage_profile"] = str(g.choice(["scaled_urban", "scaled_rural"]))
                else:
                    windows = []
                    for day in range(3):
                        midnight = pd.Timestamp(start) + pd.Timedelta(days=day)
                        # A single 4–8 h interruption, or two 2–4 h interruptions
                        # separated by only 15–60 minutes of recharge opportunity.
                        cursor = midnight + int(g.integers(0, 61)) * pd.Timedelta(minutes=15)
                        for _ in range(1 if family == "long" else 2):
                            length = int(g.integers(16, 33) if family == "long" else g.integers(8, 17))
                            end = cursor + pd.Timedelta(minutes=15 * length)
                            windows.append([str(cursor), str(end)])
                            cursor = end + pd.Timedelta(minutes=15 * int(g.integers(1, 5)))
                    events["outages"] = windows
            specs.append(spec)
    return specs


def hide_future(ctx: StepContext) -> StepContext:
    """Expose current observations, connected devices, clock and published tariffs.

    On first connection a driver declares their energy need and parking windows,
    including the evening return time for those with an additional midday stay.
    """
    n = len(ctx.forecast.index)
    grid = np.ones(n, dtype=bool)
    grid[0] = ctx.supply
    signals = replace(
        ctx.signals,
        supply_available=grid,
        pv_fc_kw=np.full(n, ctx.pv_kw),
        heat_alert=None if ctx.signals.heat_alert is None else np.full(n, ctx.signals.heat_alert[0]),
    )
    present = {
        key: f
        for key, f in ctx.present.items()
        if f.load_class != "ev_charger"
        or f.earliest <= ctx.t < f.deadline
        or any(a <= ctx.t < b for a, b in f.presence_windows)
    }
    obs = replace(ctx.obs, endpoint_online={k: ctx.obs.endpoint_online[k] for k in present})
    forecast = QuantileForecast(ctx.forecast.index, {q: np.full(n, obs.dt_kva) for q in (0.1, 0.5, 0.9)})
    return replace(
        ctx,
        obs=obs,
        forecast=forecast,
        signals=signals,
        present=present,
        headroom_kva=np.full(n, np.nan),
        ambient_fc_c=np.full(n, obs.ambient_c),
    )


def _inputs(run):
    """Fingerprint actual traces and device declarations, including endpoint and meter faults."""
    h = hashlib.sha256()
    h.update(json.dumps(run.cfg, sort_keys=True, default=str).encode())
    h.update(repr((list(run.index), run.loads.flex_loads, run.schedule.comms_loss)).encode())
    for data in (run.loads.p_kw, run.loads.q_kvar, run.pv, run.ambient, run.supply, run.meter_factor):
        h.update(np.ascontiguousarray(data, dtype="<f8").tobytes())
    return h.hexdigest()


def evaluate(cell):
    spec, policy = cell
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy}")
    # The tariff comparator combines two existing, non-overlapping sets of commands.
    name = "tariff_dr" if policy == "reserve_tariff" else policy
    run = ScenarioRun({**spec, "controller": {"name": name}})
    reserve = ReserveOnly(run.cfg, run.plant, run.loads, run.params, run.criterion, None)
    critical_ids = run.loads.meta.loc[run.loads.meta.critical_bus, "id"]
    critical_kw = run.loads.p_kw[critical_ids].sum(axis=1)
    floor = minimum_eens_kwh(critical_kw, run.supply, run.plant.bess)
    fingerprint = _inputs(run)
    for i in range(run.n_steps):
        ctx = run.begin_step(i)
        visible = hide_future(ctx)
        plan = run.plan_with(run.controller, visible)
        if policy == "reserve_tariff":
            charge = run.plan_with(reserve, visible)
            plan = replace(plan, actions=plan.actions + charge.actions)
        run.apply(ctx, plan)
    result = run.finish(write=False)
    audit_trace(run)
    values = compute(result)
    pumps = result.load_tables["pump_run_by_day"]
    extra = (pumps.run_h - pumps.target_run_h).clip(lower=0).sum()
    return {
        "world": spec["name"],
        "family": spec["family"],
        "seed": run.seed,
        "policy": policy,
        "inputs_sha256": fingerprint,
        "steps": run.n_steps,
        "minimum_eens_kwh": floor,
        "final_battery_kwh": run.plant.bess.soc * run.plant.bess.energy_kwh if run.plant.bess else 0.0,
        "pump_excess_h": float(extra),
        **{key: result.summary[key] for key in BOUNDARY},
        **{key: float(values[key]) for key in METRICS},
    }


def check_pairs(rows, expected):
    """Refuse incomplete grids, mismatched worlds, impossible scores or an unattained reference bound."""
    pairs = {(r["world"], r["policy"]) for r in rows}
    if len(pairs) != len(rows) or pairs != {(w, p) for w in expected for p in POLICIES}:
        raise ValueError("missing, extra or duplicate world/policy")
    fingerprints = {}
    for r in rows:
        for key in (*METRICS, *BOUNDARY, "minimum_eens_kwh", "pump_excess_h", "final_battery_kwh"):
            if not math.isfinite(float(r[key])):
                raise ValueError(f"nonfinite {key}")
        shared = tuple(
            r[k]
            for k in (
                "inputs_sha256",
                "family",
                "seed",
                "steps",
                "minimum_eens_kwh",
                "outage_min",
                "ev_eligible_sessions_n",
                "ev_truncated_sessions",
                "ev_truncated_requested_kwh",
            )
        )
        if fingerprints.setdefault(r["world"], shared) != shared:
            raise ValueError(f"unpaired inputs in {r['world']}")
        gap = float(r["essential_eens_kwh"]) - float(r["minimum_eens_kwh"])
        if gap < -EPS or (r["policy"] in {"reserve_only", "reserve_tariff"} and gap > EPS):
            raise ValueError(f"invalid reliability bound in {r['world']} / {r['policy']}")


def _design():
    return json.dumps(worlds(), sort_keys=True, default=str, indent=2) + "\n"


def _table(rows):
    header = list(rows[0])
    return csv_text(header, [[row[k] for k in header] for row in rows])


def summarize(rows):
    """One observation per paired world. Intervals do not pool the different stress designs."""
    stats = []
    keys = (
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
    for family in FAMILIES:
        paired = {(r["world"], r["policy"]): r for r in rows if r["family"] == family}
        worlds_here = sorted({w for w, _ in paired})
        for base in POLICIES[:-1]:
            for key in keys:
                diffs = np.array(
                    [float(paired[w, "reserve_flex"][key]) - float(paired[w, base][key]) for w in worlds_here]
                )
                diffs[np.abs(diffs) < EPS] = 0
                lo, hi = bootstrap_ci(diffs, seed=SEED, resamples=10000)
                stats.append(
                    dict(
                        family=family,
                        comparator=base,
                        metric=key,
                        n=len(diffs),
                        mean_delta=float(diffs.mean()),
                        ci_low=lo,
                        ci_high=hi,
                        min_delta=float(diffs.min()),
                        max_delta=float(diffs.max()),
                        lower=int((diffs < 0).sum()),
                        equal=int((diffs == 0).sum()),
                        higher=int((diffs > 0).sum()),
                    )
                )
    return stats


def verify(out: Path):
    manifest = json.loads((out / "manifest.json").read_text())
    for name in ("worlds.json", "samples.csv", "paired.csv"):
        if hashlib.sha256((out / name).read_bytes()).hexdigest() != manifest["sha256"][name]:
            raise ValueError(f"checksum mismatch for {name}")
    with (out / "samples.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    if (out / "worlds.json").read_text() != _design():
        raise ValueError("experiment design has changed")
    design = {s["name"]: s for s in worlds()}
    check_pairs(rows, design)
    if (
        manifest["runs"] != len(rows)
        or manifest["steps"] != sum(int(row["steps"]) for row in rows)
        or manifest["git_dirty"] is not False
        or manifest["synthetic"] is not True
        or manifest["seed"] != SEED
        or tuple(manifest["policies"]) != POLICIES
    ):
        raise ValueError("manifest does not match the study")
    for row in rows:
        spec = design[row["world"]]
        if int(row["seed"]) != spec["seed"] or row["family"] != spec["family"]:
            raise ValueError("sample metadata does not match the design")
    if _table(summarize(rows)) != (out / "paired.csv").read_text():
        raise ValueError("paired estimates do not match the samples")
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=repo_root() / "results" / "reserve")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not args.verify:
        source = git_metadata()
        if source["git_dirty"]:
            parser.error("commit or stash pending changes before generating evidence")
        specs = worlds()
        cells = [(s, p) for s in specs for p in POLICIES]
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            rows = list(pool.map(evaluate, cells))
        check_pairs(rows, [s["name"] for s in specs])
        if git_metadata() != source:
            raise RuntimeError("source changed during the study")
        files = {"samples.csv": _table(rows), "paired.csv": _table(summarize(rows)), "worlds.json": _design()}
        manifest = {
            **source,
            "seed": SEED,
            "policies": POLICIES,
            "workers": args.workers,
            "runs": len(rows),
            "steps": sum(r["steps"] for r in rows),
            "synthetic": True,
            "python": platform.python_version(),
            "platform": platform.system(),
            "packages": {k: package_version(k) for k in ("numpy", "pandas", "pyyaml", "scipy")},
            "sha256": {name: text_sha256(content) for name, content in files.items()},
        }
        args.out.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            (args.out / name).write_text(content)
        (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Verified {verify(args.out)} runs in {args.out}")


if __name__ == "__main__":
    main()
