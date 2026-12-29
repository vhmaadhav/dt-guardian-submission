"""Verify both reserve studies, derive the direct-load thermal bound and render the evidence note."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from dtg.config import repo_root
from dtg.experiments import reserve_replay as replay
from dtg.experiments.reserve_study import EPS, FAMILIES, verify, worlds
from dtg.schema import STEP
from dtg.simulator.run import ScenarioRun
from dtg.thermal.model import simulate, steady_state


def _rows(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def verify_replay(folder: Path):
    """Reconcile stored gaps and historical columns with the original archived records."""
    meta = json.loads((folder / "replay_manifest.json").read_text())
    path = folder / "replay.csv"
    if hashlib.sha256(path.read_bytes()).hexdigest() != meta["sha256"][path.name]:
        raise ValueError("replay checksum mismatch")
    for name in ("draws.csv", "samples.csv", "manifest.json"):
        if (
            hashlib.sha256((replay.SOURCE / name).read_bytes()).hexdigest()
            != meta["historical_files_sha256"][name]
        ):
            raise ValueError(f"historical checksum mismatch for {name}")
    original = json.loads((replay.SOURCE / "manifest.json").read_text())
    rows = _rows(path)
    history = replay.load_worlds()
    if (
        len(rows) != len(history)
        or len(rows) != meta["worlds"]
        or meta["git_dirty"] is not False
        or meta["synthetic"] is not True
        or meta["historical_git_sha"] != original["git_sha"]
        or meta["replayed_policy"] != "reserve_only"
    ):
        raise ValueError("replay source or count mismatch")
    for row, w in zip(rows, history, strict=True):
        expected = replay.compare(
            w,
            {
                "policy": "reserve_only",
                "world": w.spec["name"],
                "seed": int(row["seed"]),
                "outage_min": w.outage_min,
                "minimum_eens_kwh": float(row["minimum_eens_kwh"]),
                "essential_eens_kwh": float(row["reserve_only_eens_kwh"]),
            },
        )
        if any(float(row[key]) != val for key, val in expected.items()):
            raise ValueError(f"incorrect replay arithmetic for draw {w.sample}")
    for policy in ("dt_guardian", "battery_only", "reserve_only"):
        if meta["at_minimum"][policy] != sum(float(r[f"{policy}_gap_kwh"]) == 0 for r in rows):
            raise ValueError(f"incorrect replay total for {policy}")
    return rows


def direct_load_floor(run: ScenarioRun) -> float:
    """Lower bound for the hottest step end with unchanged non-EV, non-pump loads.

    Relax ALL charger and pump requirements to zero. Added consumption can only
    increase the nonnegative fixed P and Q. With k21=1 the negative gradient
    term vanishes, so both positive Euler responses preserve the order at every
    substep. The initial state is identical to that in the actual run.
    """
    p = run.params
    fixed = run.loads.meta.loc[~run.loads.meta.load_class.isin(["ev_charger", "pump"]), "id"]
    real = run.loads.p_kw[fixed].sum(axis=1) - run.pv
    reactive = run.loads.q_kvar[fixed].sum(axis=1)
    if (
        run.plant.bess is not None
        or not run.supply.all()
        or p.k21 != 1
        or (run.index.to_series().diff().iloc[1:] != STEP).any()
        or (real < 0).any()
        or (reactive < 0).any()
        or min(p.r_loss_ratio, p.x_oil_exp, p.y_winding_exp, p.delta_theta_or_k, p.delta_theta_hr_k) <= 0
    ):
        raise ValueError("thermal bound requires a monotone, contiguous import-only run without storage")
    initial = steady_state(run.bau.iloc[0], run.ambient.iloc[0], p)
    relaxed = simulate(np.hypot(real, reactive), run.ambient, p, init=initial)
    return float(relaxed.hot_spot_c.max())


def render(folder: Path) -> str:
    n = verify(folder)
    history = verify_replay(folder)
    rows = _rows(folder / "samples.csv")
    pairs = _rows(folder / "paired.csv")
    flex = {r["world"]: r for r in rows if r["policy"] == "reserve_flex"}
    at_floor = sum(
        abs(float(r["essential_eens_kwh"]) - float(r["minimum_eens_kwh"])) <= EPS
        for r in flex.values()
        if float(r["outage_min"]) > 0
    )
    interrupted = sum(float(r["outage_min"]) > 0 for r in flex.values())
    history_ties = sum(
        float(r["dt_guardian_gap_kwh"]) == float(r["reserve_only_gap_kwh"]) == 0 for r in history
    )
    lines = [
        "# Reserve dispatch under unannounced outages",
        "",
        "Synthetic loads and interruptions on Lucknow reanalysis weather. All results are simulations.",
        "",
        f"**{n} runs across {len(flex)} matched worlds.** In {at_floor} of the {interrupted} worlds with "
        "interruptions, reserve_flex achieved the minimum possible critical energy shortfall under "
        "the battery model. The bound ignores network constraints.",
        "",
        f"In a separate [replay of the archived draws](replay.csv), simple maximum recharge and archived "
        f"DT Guardian both attained that bound in **{history_ties}/{len(history)}** cases. The fixed outage "
        "schedule establishes the value of reserve management. It cannot isolate the value of optimization.",
        "",
        "## Named scenarios",
        "",
        "The tariff comparator combines the existing tariff rules with the same maximum recharge policy. "
        "Future supply is hidden from all four policies. The original optimizer is outside this grid.",
        "",
        "| World | Policy | Critical shortfall (kWh) | Peak (kVA) | Hot spot (°C) | Over limit (min) | "
        "EVs served (%) | Pump shortfall (h) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        if r["family"] == "anchor":
            lines.append(
                f"| {r['world']} | {r['policy']} | {float(r['essential_eens_kwh']):.2f} | "
                f"{float(r['peak_kva']):.2f} | {float(r['max_hot_spot_c']):.2f} | "
                f"{float(r['minutes_over_normal_criterion_min']):.0f} | "
                f"{float(r['ev_completion_pct']):.1f} | "
                f"{float(r['pump_shortfall_h']):.2f} |"
            )
    lines.extend(
        [
            "",
            "Over-limit minutes count any hot-spot, oil or current threshold exceedance at step ends. "
            "EV completion includes fully observed sessions only. The [per-run data](samples.csv) also give "
            "truncated EV delivery, final battery energy, tariffs, PV use, voltage proxy and pump excess.",
            "",
            f"Across all worlds, reserve_flex missed pump service in "
            f"{sum(float(r['pump_shortfall_h']) > EPS for r in flex.values())} cases. "
            "Offline pumps can resume their original schedule. Extra pumping in the communications "
            f"failure case was {float(flex['comms_failure_contiguous']['pump_excess_h']):.2f} pump-hours.",
            "",
            "## Paired differences across new seeds",
            "",
            "Each row compares the same twelve worlds within one family. Values are reserve_flex minus the "
            "comparator. Negative values mean less shortfall or lower peak. Intervals are descriptive 95% "
            "percentile bootstrap intervals for the paired mean using 10,000 resamples. They do not estimate "
            "field risk. The [complete table](paired.csv) includes extrema and ties.",
            "",
            "| Family | Comparator | Measure | Mean [95% interval] | Lower / equal / higher |",
            "|---|---|---|---:|---:|",
        ]
    )
    titles = {
        "essential_eens_kwh": "Critical shortfall (kWh)",
        "ev_unmet_kwh": "EV shortfall (kWh)",
        "pump_shortfall_h": "Pump shortfall (h)",
        "peak_kva": "Peak (kVA)",
    }
    for group in FAMILIES:
        for r in pairs:
            if r["family"] != group or r["metric"] not in titles:
                continue
            reference = "battery_only" if r["metric"] == "essential_eens_kwh" else "reserve_tariff"
            if r["comparator"] != reference:
                continue
            lines.append(
                f"| {group} | {reference} | {titles[r['metric']]} | {float(r['mean_delta']):+.2f} "
                f"[{float(r['ci_low']):+.2f}, {float(r['ci_high']):+.2f}] | "
                f"{r['lower']} / {r['equal']} / {r['higher']} |"
            )
    lines.extend(
        [
            "",
            "## Which legacy overloads can shifting alone prevent?",
            "",
            "The bound removes all EV and pump demand for three days, dropping their service requirements. "
            "The other loads, PV, starting temperature, weather and asset stay fixed. A bound above 120 °C "
            "rules out compliance using only those two load classes. A lower bound below 120 °C does not "
            "prove a feasible schedule exists.",
            "",
            "| Legacy world | Relaxed peak (°C) | Local controller (°C) | EV shortfall (kWh) |",
            "|---|---:|---:|---:|",
        ]
    )
    failed = unavoidable = 0
    for spec in worlds():
        if spec["family"] != "legacy" and spec["name"] != "legacy_dt":
            continue
        r = flex[spec["name"]]
        run = ScenarioRun(spec)
        floor = direct_load_floor(run)
        peak = float(r["max_hot_spot_c"])
        if peak < floor - EPS or float(r["curtailed_kwh"]) > EPS:
            raise ValueError("thermal bound or no-curtailment assumption violated")
        if spec["family"] == "legacy":
            failed += int(peak > run.criterion.hot_spot_max_c)
            unavoidable += int(floor > run.criterion.hot_spot_max_c)
        lines.append(f"| {spec['name']} | {floor:.2f} | {peak:.2f} | {float(r['ev_unmet_kwh']):.2f} |")
    lines.extend(
        [
            "",
            f"Among the twelve new legacy cases, {failed} exceeded the hot-spot limit. "
            f"In {unavoidable} cases even zero EV and pump consumption exceeded it. Other interventions, "
            "including opt-in cooling control, are outside this bound.",
            "",
            "See the [method and reproduction commands](../../docs/reserve-dispatch.md) and "
            "[explicit scenarios](worlds.json). Regenerate this page with "
            "`python -m dtg.experiments.reserve_report`.",
            "",
        ]
    )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=repo_root() / "results" / "reserve")
    args = parser.parse_args()
    (args.out / "summary.md").write_text(render(args.out))


if __name__ == "__main__":
    main()
