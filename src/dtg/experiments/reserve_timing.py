"""Measure CPU and elapsed decision time for native controllers on the same 96-step demo day."""

import argparse
import json
import os
import platform
import time
from collections import Counter
from pathlib import Path

import numpy as np
import yaml

from dtg.config import repo_root
from dtg.experiments._common import package_version
from dtg.experiments.reserve_study import _inputs
from dtg.experiments.trace_audit import audit_trace
from dtg.simulator.run import ScenarioRun, git_metadata

SCENARIO = "demo_hot_day_replay"


def _stats(milliseconds):
    return dict(
        zip(("median", "p95", "max"), np.percentile(milliseconds, [50, 95, 100]).tolist(), strict=True)
    )


def measure(policy):
    """Include the runner forecast and headroom. Exclude simulator setup, actuation and scoring."""
    spec = yaml.safe_load((repo_root() / "scenarios" / f"{SCENARIO}.yaml").read_text())
    run = ScenarioRun({**spec, "controller": {"name": policy}})
    digest = _inputs(run)
    elapsed, cpu = [], []
    statuses = Counter()
    for i in range(run.n_steps):
        start_wall = time.perf_counter_ns()
        start_cpu = time.process_time_ns()
        ctx = run.begin_step(i)
        plan = run.plan_with(run.controller, ctx)
        cpu.append((time.process_time_ns() - start_cpu) / 1e6)
        elapsed.append((time.perf_counter_ns() - start_wall) / 1e6)
        statuses[plan.solver_status] += 1
        run.apply(ctx, plan)
    scores = run.finish(write=False).summary
    audit_trace(run)
    return {
        "policy": policy,
        "inputs_sha256": digest,
        "steps": run.n_steps,
        "status": dict(statuses),
        "wall_ms": _stats(elapsed),
        "cpu_ms": _stats(cpu),
        **{
            k: scores[k]
            for k in (
                "peak_kva",
                "max_hot_spot_c",
                "critical_unserved_kwh",
                "ev_eligible_sessions",
                "ev_truncated_delivered_kwh",
                "curtailed_kwh",
            )
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=repo_root() / "results" / "reserve" / "timing.json")
    args = parser.parse_args()
    source = git_metadata()
    if source["git_dirty"]:
        parser.error("a clean checkout is required")
    if not hasattr(os, "sched_getaffinity") or len(os.sched_getaffinity(0)) != 1:
        parser.error("run with taskset on one Linux CPU")
    rows = [measure(name) for name in ("dt_guardian", "reserve_flex", "reserve_only")]
    if len({r["inputs_sha256"] for r in rows}) != 1 or git_metadata() != source:
        raise RuntimeError("benchmark inputs or source changed")
    report = {
        **source,
        "synthetic": True,
        "scenario": SCENARIO,
        "affinity_cpus": 1,
        "machine": platform.machine(),
        "python": platform.python_version(),
        "packages": {k: package_version(k) for k in ("numpy", "pandas", "highspy", "pulp")},
        "scope": "one run per native policy, begin_step and plan_with, including outages",
        "runs": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
