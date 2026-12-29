"""Generate Phase 3 timing/fallback/escalation evidence; all loads are synthetic.

Run from the repository root. Timings include plan construction and verification,
exclude outage/no-solve steps, and depend on hardware and concurrent workloads.
Use a separate output directory for each revision; cached records are not reused.
"""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from dtg.dispatch.optimizer import DTGuardian
from dtg.simulator.run import resolve, run_scenario


def audit(job):
    name, output = job
    timings = []
    completed = 0
    original = DTGuardian.plan

    def timed(self, *args, **kwargs):
        nonlocal completed
        plan = original(self, *args, **kwargs)
        completed += 1
        if completed % 96 == 0:
            print(f"{name}: {completed} plans completed", flush=True)
        if plan.solve_time_s > 0:
            timings.append(plan.solve_time_s)
        return plan

    DTGuardian.plan = timed
    try:
        spec = resolve(f"scenarios/{name}.yaml")[0]
        spec["controller"] = {"name": "dt_guardian"}
        result = run_scenario(spec, out_dir=Path(output) / name)
    finally:
        DTGuardian.plan = original
    record = {
        "scenario": name,
        "git_sha": result.manifest["git_sha"],
        "git_dirty": result.manifest["git_dirty"],
        "config_sha256": result.manifest["config_sha256"],
        "n_steps": len(result.timeseries),
        "runtime_s": result.manifest["runtime_s"],
        "median_plan_s": float(np.median(timings)) if timings else None,
        "p95_plan_s": float(np.quantile(timings, 0.95)) if timings else None,
        "fallback_steps": int(result.timeseries.solver_status.isin(["fallback_greedy", "hold_last"]).sum()),
        "insufficient_flex": sum(
            e.type == "ESCALATION" and e.payload["code"] == "INSUFFICIENT_FLEX" for e in result.events
        ),
    }
    (Path(output) / name / "audit.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenarios", nargs="*")
    parser.add_argument("--out", default="outputs/dispatcher-audit")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    names = args.scenarios or [
        p.stem for p in sorted(Path("scenarios").glob("*.yaml")) if p.stem != "hot_evening_gbm"
    ]
    records = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = {pool.submit(audit, (name, args.out)): name for name in names}
        for job in as_completed(jobs):
            try:
                record = job.result()
            except Exception as exc:
                record = {"scenario": jobs[job], "error": f"{type(exc).__name__}: {exc}"}
            records.append(record)
            print(json.dumps(record), flush=True)
    Path(args.out).mkdir(parents=True, exist_ok=True)
    (Path(args.out) / "audit.json").write_text(
        json.dumps(sorted(records, key=lambda r: r["scenario"]), indent=2) + "\n"
    )

    if any("error" in record for record in records):
        raise SystemExit("dispatcher audit failed; see audit.json")


if __name__ == "__main__":
    main()
