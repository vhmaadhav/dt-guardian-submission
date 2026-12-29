"""Benchmark DT Guardian's MILP dispatch on EV2Gym 2.0.0 against EV2Gym's shipped baselines (task #116).

For every scenario and seed it runs one full EV2Gym episode per policy, collects EV2Gym's own statistics
(``env.stats``), writes per-seed rows, and summarises mean, sd and 95 % t-interval per metric next to the
numbers published in arXiv:2404.01849 (Tables VI and VII).

Usage:
    .venv/bin/python scripts/bench_ev2gym.py                     # full run (default 100 seeds), Kaggle only
    .venv/bin/python scripts/bench_ev2gym.py --smoke             # local smoke: one 6 h episode per controller

Outputs: <out>/summary.csv, <out>/summary.md, <out>/runs.csv, <out>/configs/*.yaml, <out>/meta.json.
Heavy runs go to Kaggle; see docs/benchmarks/ev2gym.md for the exact command.
Gurobi baselines (EV2Gym's MPC, commercial solver) are not run; they are listed as "not run" in the output.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import platform
import subprocess
import sys
import time
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

import numpy as np
import yaml
from scipy import stats as sstats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dtg.bench.ev2gym_adapter import (  # noqa: E402
    EV2GymMilpPolicy,
    HighsOfflineOracle,
    MilpWeights,
    make_env,
    resolve_config,
)

# Scenario definitions. Paper rows use the paper's stated sizes (chargers, 15-min steps, 85 steps, 100 runs).
# Parameters the paper does not state (transformer limit, DR, exact seeds) keep the shipped EV2Gym values.
SCENARIOS = {
    "table7_workplace_loads": {
        "template": "V2GProfitPlusLoads.yaml",
        "overrides": {"number_of_charging_stations": 10, "simulation_length": 85},
        "paper_table": "Table VII",
        "note": "10 chargers, 85 steps (paper); 100 kW transformer, load, PV, DR from the shipped config.",
    },
    "table6_public_pst": {
        "template": "PublicPST.yaml",
        "overrides": {"number_of_charging_stations": 20, "simulation_length": 85},
        "paper_table": "Table VI",
        "note": "20 chargers, 85 steps, V2G off (paper). Our policy does not track setpoints.",
    },
    "sensitivity_table7_tr30": {
        "template": "V2GProfitPlusLoads.yaml",
        "overrides": {
            "number_of_charging_stations": 10,
            "simulation_length": 85,
            "transformer": {"max_power": 30},
        },
        "paper_table": None,
        "note": "Our sensitivity, not a paper scenario: table7 with a 30 kW transformer.",
    },
}
SMOKE_SCENARIO = "table7_workplace_loads"
SMOKE_STEPS = 24  # 6 h at 15 min

# Published values, arXiv:2404.01849 Tables VI and VII (mean, sd). Extracted from the arXiv HTML by a
# text summariser, NOT yet checked against the PDF (docs/research/benchmarks.md, section 2.1).
PUBLISHED = {
    "table7_workplace_loads": {
        "AFAP": {
            "profit_eur": (-23.4, 6.4),
            "user_sat_pct": (100, 0),
            "energy_ch_kwh": (109, 29),
            "energy_dis_kwh": (0, 0),
            "overload_paper": (138, 86),
            "qlost_e3": (0.40, 0.09),
            "dcal_e3": (0.15, 0.04),
            "dcyc_e3": (0.24, 0.07),
        },
        "ALAP": {
            "profit_eur": (-25.2, 7.1),
            "user_sat_pct": (100, 0),
            "energy_ch_kwh": (109, 29),
            "energy_dis_kwh": (0, 0),
            "overload_paper": (106, 78),
            "qlost_e3": (0.38, 0.09),
            "dcal_e3": (0.14, 0.04),
            "dcyc_e3": (0.24, 0.07),
        },
        "RR": {
            "profit_eur": (-22.6, 5.6),
            "user_sat_pct": (99, 1),
            "energy_ch_kwh": (107, 26),
            "energy_dis_kwh": (0, 0),
            "overload_paper": (11, 19),
            "qlost_e3": (0.45, 0.11),
            "dcal_e3": (0.17, 0.04),
            "dcyc_e3": (0.29, 0.08),
        },
        "MPC": {
            "profit_eur": (17.8, 9.3),
            "user_sat_pct": (76, 9),
            "energy_ch_kwh": (480, 107),
            "energy_dis_kwh": (462, 109),
            "overload_paper": (183, 167),
            "qlost_e3": (1.68, 0.42),
            "dcal_e3": (0.12, 0.03),
            "dcyc_e3": (1.55, 0.39),
        },
        "Optimal": {
            "profit_eur": (3.7, 6.1),
            "user_sat_pct": (100, 0),
            "energy_ch_kwh": (578, 135),
            "energy_dis_kwh": (469, 117),
            "overload_paper": (4, 12),
            "qlost_e3": (1.45, 0.35),
            "dcal_e3": (0.15, 0.04),
            "dcyc_e3": (1.31, 0.32),
        },
    },
    "table6_public_pst": {
        "AFAP": {"energy_ch_kwh": (288, 61), "user_sat_pct": (100, 0)},
        "RR": {"energy_ch_kwh": (276, 59), "user_sat_pct": (99, 1)},
        "Optimal": {"energy_ch_kwh": (287, 60), "user_sat_pct": (100, 0)},
    },
}
# Paper "Optimal" (Gurobi) and the HiGHS offline oracle are different implementations: compare with care.

# Our metric name -> key used in PUBLISHED, where they differ.
PAPER_KEY = {"overload_kwh": "overload_paper"}

METRICS = [
    "objective_eur",
    "unmet_kwh",
    "profit_eur",
    "user_sat_pct",
    "energy_ch_kwh",
    "energy_dis_kwh",
    "overload_kwh",
    "overload_raw",
    "qlost_e3",
    "dcal_e3",
    "dcyc_e3",
    "energy_user_sat_pct",
    "served",
    "runtime_s",
]


def policy_factories():
    """Name -> factory(env): our policies and EV2Gym's non-Gurobi heuristics, used through their own API."""
    from ev2gym.baselines.heuristics import (
        ChargeAsFastAsPossible,
        ChargeAsFastAsPossibleToDesiredCapacity,
        ChargeAsLateAsPossible,
        ChargeAsLateAsPossibleToDesiredCapacity,
        DoNothing,
    )

    return {
        "dt_guardian_milp": lambda env: EV2GymMilpPolicy(),
        "offline_optimal_highs": lambda env: HighsOfflineOracle(),
        "AFAP": lambda env: ChargeAsFastAsPossible(),
        "ALAP": lambda env: ChargeAsLateAsPossible(),
        "AFAP_to_desired": lambda env: ChargeAsFastAsPossibleToDesiredCapacity(),
        "ALAP_to_desired": lambda env: ChargeAsLateAsPossibleToDesiredCapacity(),
        "DoNothing": lambda env: DoNothing(),
    }


def setpoint_factories() -> dict:
    """EV2Gym's round-robin heuristics track power setpoints; they only apply when setpoints are enabled."""
    from ev2gym.baselines.heuristics import RoundRobin, RoundRobin_GF

    return {"RR": lambda env: RoundRobin(env), "RR_GF": lambda env: RoundRobin_GF(env)}


# Gurobi-based EV2Gym baselines (MPC oracle, eMPC). Not run: commercial solver, restricted pip licence.
NOT_RUN_GUROBI = ["gurobi_V2GProfitMaxLoadsOracle", "gurobi_eMPC_V2G_h25"]


def run_episode(config_path: Path, seed: int, factory) -> dict:
    env = make_env(config_path, seed)
    policy = factory(env)
    started = time.perf_counter()
    while True:
        _obs, _reward, done, _truncated, _info = env.step(policy.get_action(env))
        if done:
            break
    runtime = time.perf_counter() - started
    st = env.stats
    dt_min = float(env.timescale)
    diag = getattr(policy, "diagnostics", {}) or {}
    solves = getattr(policy, "solves", diag.get("solves", 0))
    fallbacks = getattr(policy, "fallbacks", diag.get("fallbacks", 0))
    solver_s = getattr(policy, "solve_s", diag.get("solve_s_total", 0.0))
    raw_overload = float(st["total_transformer_overload"])
    overload_kwh = raw_overload * dt_min / 60.0
    # Unmet energy over every EV spawned in the episode (desired minus energy at departure or episode end).
    unmet_kwh = float(
        sum(max(0.0, float(ev.desired_capacity) - float(ev.current_capacity)) for ev in env.EVs)
    )
    w = MilpWeights()
    profit = float(st["total_profits"])
    return {
        # Realised objective: EV2Gym's profit minus the same penalties our policies optimise.
        "objective_eur": profit - w.unmet_eur_per_kwh * unmet_kwh - w.overload_eur_per_kwh * overload_kwh,
        "unmet_kwh": unmet_kwh,
        "profit_eur": float(st["total_profits"]),
        "user_sat_pct": 100.0 * float(st["average_user_satisfaction"]),
        "energy_ch_kwh": float(st["total_energy_charged"]),
        "energy_dis_kwh": float(st["total_energy_discharged"]),
        "overload_raw": raw_overload,  # EV2Gym sums kW per step (no step-hour factor)
        "overload_kwh": raw_overload * dt_min / 60.0,
        "qlost_e3": 1e3 * float(st["battery_degradation"]),
        "dcal_e3": 1e3 * float(st["battery_degradation_calendar"]),
        "dcyc_e3": 1e3 * float(st["battery_degradation_cycling"]),
        "energy_user_sat_pct": float(st["energy_user_satisfaction"]),
        "served": float(st["total_ev_served"]),
        "runtime_s": runtime,
        "solves": float(solves or 0),
        "fallbacks": float(fallbacks or 0),
        "solver_s": float(solver_s or 0.0),
    }


def ci95(values: np.ndarray) -> tuple[float, float, float]:
    n = len(values)
    mean = float(np.mean(values))
    if n < 2:
        return mean, float("nan"), float("nan")
    sd = float(np.std(values, ddof=1))
    half = float(sstats.t.ppf(0.975, n - 1)) * sd / math.sqrt(n)
    return mean, sd, half


def git_head() -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (subprocess.CalledProcessError, OSError):
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--seeds", type=int, default=100)
    parser.add_argument("--seed0", type=int, default=0)
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "bench" / "ev2gym")
    parser.add_argument("--scenarios", default=",".join(SCENARIOS))
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="one 24-step (6 h) episode per controller on one scenario and one seed (local smoke only)",
    )
    args = parser.parse_args(argv)

    import ev2gym

    fast = args.smoke
    seeds = [args.seed0] if fast else list(range(args.seed0, args.seed0 + args.seeds))
    scenario_names = [SMOKE_SCENARIO] if fast else args.scenarios.split(",")
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    cfg_dir = out / "configs"
    template_dir = Path(ev2gym.__file__).resolve().parent / "example_config_files"

    runs: list[dict] = []
    failures: list[dict] = []
    skipped: list[dict] = []
    started = time.perf_counter()
    for scen in scenario_names:
        spec = SCENARIOS[scen]
        overrides = dict(spec["overrides"])
        if fast:
            overrides["simulation_length"] = SMOKE_STEPS
        cfg_path = resolve_config(template_dir / spec["template"], cfg_dir / f"{scen}.yaml", overrides)
        factories = policy_factories()
        setpoints_on = bool(yaml.safe_load(cfg_path.read_text()).get("power_setpoint_enabled"))
        if setpoints_on:
            factories.update(setpoint_factories())
        else:
            # Round-robin dispatches against power setpoints; with setpoints off it has no target to track.
            for name in ("RR", "RR_GF"):
                skipped.append(
                    {"scenario": scen, "policy": name, "reason": "power_setpoint_enabled is False"}
                )
        for name in NOT_RUN_GUROBI:
            skipped.append({"scenario": scen, "policy": name, "reason": "not run (commercial solver)"})
        for seed in seeds:
            for name, factory in factories.items():
                try:
                    row = run_episode(cfg_path, seed, factory)
                except Exception as exc:  # recorded, never silently dropped
                    failures.append(
                        {
                            "scenario": scen,
                            "policy": name,
                            "seed": seed,
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    )
                    print(f"FAILED {scen} seed={seed} {name}: {exc}", flush=True)
                    continue
                row.update({"scenario": scen, "policy": name, "seed": seed})
                runs.append(row)
                print(
                    f"{scen} seed={seed} {name}: profit={row['profit_eur']:.2f} "
                    f"sat={row['user_sat_pct']:.1f}",
                    flush=True,
                )

    write_runs(out / "runs.csv", runs)
    # FAST episodes are 24 steps, not the paper's 85: never print paper numbers next to them.
    rows = summarise(runs, compare_published=not fast)
    write_summary_csv(out / "summary.csv", rows)
    meta = {
        "generated_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "smoke": fast,
        "seeds": len(seeds),
        "seed0": args.seed0,
        "scenarios": scenario_names,
        "ev2gym_version": version("ev2gym"),
        "dtg_commit": git_head(),
        "python": platform.python_version(),
        "machine": platform.machine(),
        "wall_s": round(time.perf_counter() - started, 1),
        "skipped": skipped,
        "failures": failures,
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    write_summary_md(out / "summary.md", rows, meta)
    print(f"wrote {out / 'summary.md'} ({len(runs)} episodes, {meta['wall_s']} s)")
    return 0


def write_runs(path: Path, runs: list[dict]) -> None:
    if not runs:
        return
    keys = [
        "scenario",
        "policy",
        "seed",
        *sorted({k for r in runs for k in r} - {"scenario", "policy", "seed"}),
    ]
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=keys)
        writer.writeheader()
        writer.writerows(runs)


# Our policy name -> the paper's row it stands in for (the paper's Optimal is Gurobi, ours is HiGHS).
PAPER_ROW = {"offline_optimal_highs": "Optimal", "gurobi_V2GProfitMaxLoadsOracle": "Optimal"}


def summarise(runs: list[dict], compare_published: bool = True) -> list[dict]:
    rows = []
    groups: dict[tuple[str, str], list[dict]] = {}
    for r in runs:
        groups.setdefault((r["scenario"], r["policy"]), []).append(r)
    for (scen, policy), group in groups.items():
        published = (
            PUBLISHED.get(scen, {}).get(PAPER_ROW.get(policy, policy), {}) if compare_published else {}
        )
        for metric in METRICS + ["solves", "fallbacks", "solver_s"]:
            values = np.array([g[metric] for g in group], dtype=float)
            mean, sd, half = ci95(values)
            pub = published.get(PAPER_KEY.get(metric, metric))
            paper_mean, paper_sd = pub if pub else (None, None)
            within = None
            if paper_mean is not None and not math.isnan(half):
                within = bool(mean - half <= paper_mean <= mean + half)
            rows.append(
                {
                    "scenario": scen,
                    "policy": policy,
                    "metric": metric,
                    "n": len(values),
                    "mean": mean,
                    "sd": sd,
                    "ci95_low": mean - half,
                    "ci95_high": mean + half,
                    "paper_mean": paper_mean,
                    "paper_sd": paper_sd,
                    "paper_within_our_ci": within,
                }
            )
    return rows


def write_summary_csv(path: Path, rows: list[dict]) -> None:
    keys = list(rows[0].keys()) if rows else ["scenario"]
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)


def _fmt(row: dict | None) -> str:
    """'mean ± half-width' for one summary row, or n/a."""
    if not row or row["mean"] is None or math.isnan(row["mean"]):
        return "n/a"
    if math.isnan(row["ci95_high"]):
        return f"{row['mean']:.2f}"
    half = (row["ci95_high"] - row["ci95_low"]) / 2
    return f"{row['mean']:.2f} ± {half:.2f}"


def _paper_cell(policy_rows: dict[str, dict]) -> str:
    """Published values for the same policy, with a marker when our CI excludes them."""
    bits = []
    for metric in ("profit_eur", "user_sat_pct", "energy_ch_kwh", "overload_kwh", "qlost_e3"):
        row = policy_rows.get(metric)
        if row and row["paper_mean"] is not None:
            label = PAPER_KEY.get(metric, metric)
            marker = "" if row["paper_within_our_ci"] else " (differs)"
            bits.append(f"{label}={row['paper_mean']:g}{marker}")
    return "; ".join(bits) or "-"


def write_summary_md(path: Path, rows: list[dict], meta: dict) -> None:
    lines = [
        "# EV2Gym benchmark: DT Guardian MILP vs EV2Gym baselines",
        "",
        f"Generated {meta['generated_utc']} from DT Guardian commit `{meta['dtg_commit']}`, "
        f"EV2Gym {meta['ev2gym_version']}.",
        f"Seeds: {meta['seeds']} (from {meta['seed0']}). Smoke (one 24-step episode per controller): "
        f"{meta['smoke']}. Gurobi baselines not run (commercial solver).",
        "Mean ± 95 % t-interval half-width.",
        "Paper values are EV2Gym's Tables VI/VII, extracted from arXiv HTML, not yet checked in the PDF.",
        "",
        "Metric definitions and unit caveats: docs/benchmarks/ev2gym.md. Overload is shown in kWh (kW summed",
        "per step times the step length) with EV2Gym's raw kW-step sum alongside; the paper calls it kWh.",
        "",
    ]
    by_scen: dict[str, dict[str, dict[str, dict]]] = {}
    for r in rows:
        by_scen.setdefault(r["scenario"], {}).setdefault(r["policy"], {})[r["metric"]] = r
    header = (
        "| policy | objective € | profit € | unmet kWh | ε_usr % | E_ch kWh | E_dis kWh | overload kWh "
        "| overload kW-steps | Q_lost ×1e-3 | runtime s | paper (Table VII/VI) |"
    )
    for scen, policies in by_scen.items():
        lines += [f"## {scen}", "", header, "|" + "---|" * 12]
        for policy, m in policies.items():
            cells = [
                _fmt(m.get(k))
                for k in (
                    "objective_eur",
                    "profit_eur",
                    "unmet_kwh",
                    "user_sat_pct",
                    "energy_ch_kwh",
                    "energy_dis_kwh",
                    "overload_kwh",
                    "overload_raw",
                    "qlost_e3",
                    "runtime_s",
                )
            ]
            label = policy if policy not in PAPER_ROW else f"{policy} (paper row: {PAPER_ROW[policy]})"
            lines.append(f"| {label} | " + " | ".join(cells) + f" | {_paper_cell(m)} |")
        lines.append("")
    lines += ["## Not run / failed", ""]
    for item in meta["skipped"]:
        lines.append(f"- `{item['scenario']}` / `{item['policy']}`: skipped, {item['reason']}.")
    failed: dict[tuple[str, str], list[str]] = {}
    for item in meta["failures"]:
        failed.setdefault((item["scenario"], item["policy"]), []).append(item["error"])
    for (scen, policy), errors in failed.items():
        lines.append(f"- `{scen}` / `{policy}`: {len(errors)} episode(s) failed, e.g. {errors[0][:160]}.")
    lines.append("")
    path.write_text("\n".join(lines))


if __name__ == "__main__":
    raise SystemExit(main())
