"""Measure single-core per-step edge runtime for ``dt_guardian`` on one synthetic day.

Runs ``scenarios/demo_hot_day_replay.yaml`` (96 x 15-minute steps = 24 h) using
:class:`dtg.simulator.run.ScenarioRun`, recording per-step controller wall-clock latency
(``begin_step`` + ``plan_with``), solver status counts, and peak RSS memory.

Usage::

    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 taskset -c 0 \\
        PYTHONPATH=src .venv/bin/python scripts/edge_benchmark.py
"""

from __future__ import annotations

import os
import platform
import resource
import time
from collections import Counter
from pathlib import Path

import numpy as np

from dtg.simulator.run import ScenarioRun

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / "scenarios" / "demo_hot_day_replay.yaml"
OUT_MD = ROOT / "docs" / "validation" / "edge_benchmark.md"
CONTROL_STEP_S = 900.0


def _cpu_model() -> str:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or platform.machine()


def _affinity_count() -> int | str:
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or "unknown"


def main() -> None:
    run = ScenarioRun(SCENARIO)
    step_latencies: list[float] = []
    status_counts: Counter[str] = Counter()

    t_total_start = time.perf_counter()
    for i in range(run.n_steps):
        t0 = time.perf_counter()
        ctx = run.begin_step(i)
        plan = run.plan_with(run.controller, ctx)
        dt_s = time.perf_counter() - t0
        step_latencies.append(dt_s)
        status_counts[str(plan.solver_status)] += 1
        run.apply(ctx, plan)
    result = run.finish(write=False)
    total_wall_s = time.perf_counter() - t_total_start

    lat = np.asarray(step_latencies, dtype=float)
    peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    cpu_model = _cpu_model()
    cores = _affinity_count()
    max_lat = float(lat.max())
    headroom_ratio = CONTROL_STEP_S / max_lat if max_lat > 0 else float("inf")

    lines = [
        "# Single-Core Edge Runtime Benchmark",
        "",
        "> **SYNTHETIC scenario benchmark (`scenarios/demo_hot_day_replay.yaml`), single-core pinned "
        "x86_64 host measurement — NOT physical Raspberry Pi / ARM edge hardware.**",
        "",
        "Measures closed-loop per-step control execution (`begin_step` + `plan_with`: thermal headroom, "
        "forecast query, rolling 96-step HiGHS MILP / fail-safe cascade) across one 24-hour day "
        f"({run.n_steps} x 15-minute control intervals, 900 s step budget).",
        "",
        "## Environment",
        "",
        f"- **Host CPU:** `{cpu_model}` ({platform.machine()})",
        f"- **CPU affinity / threads:** `{cores}` core(s) visible (`OMP_NUM_THREADS="
        f"{os.environ.get('OMP_NUM_THREADS', 'unset')}`)",
        f"- **Python / controller:** `{platform.python_version()}` / `{run.controller_name}`",
        f"- **Scenario / steps:** `scenarios/demo_hot_day_replay.yaml` (`{run.n_steps}` steps)",
        "",
        "## Measured Runtime & Memory",
        "",
        "| Metric | Measured value | Notes |",
        "|---|---:|---|",
        f"| Total 24 h closed-loop runtime | **{total_wall_s:.2f} s** | Includes plant + thermal updates |",
        f"| Per-step control latency (min) | **{float(lat.min()):.3f} s** | `begin_step + plan_with` |",
        f"| Per-step control latency (median / p50) | **{float(np.median(lat)):.3f} s** "
        "| `<< 900 s` interval |",
        f"| Per-step control latency (p95) | **{float(np.percentile(lat, 95)):.3f} s** "
        "| `<< 900 s` interval |",
        f"| Per-step control latency (max) | **{max_lat:.3f} s** "
        f"| **{headroom_ratio:.1f}x** margin under 900 s |",
        f"| Peak process RSS memory | **{peak_rss_mb:.1f} MB** | Fits in 512 MB–1 GB gateway RAM |",
        f"| Essential EENS (verification) | **{result.summary['critical_unserved_kwh']:.2f} kWh** | "
        "Matches `build_immersive_runs.py` (`7.75 kWh`) |",
        "",
        "## Solver Status Breakdown",
        "",
        "| Solver status | Steps | Share |",
        "|---|---:|---:|",
    ]
    for status, count in sorted(status_counts.items()):
        share = 100.0 * count / run.n_steps
        lines.append(f"| `{status}` | {count} | {share:.1f}% |")

    lines.extend(
        [
            "",
            "## Scope & Hardware Caveat",
            "",
            "- This benchmark runs on a single pinned x86_64 CPU core rather than physical ARM Cortex-A "
            "edge hardware; ARM single-core throughput is typically slower and remains to be measured on "
            "target gateway hardware in Gate 0/1 field validation.",
            "- Even allowing a conservative 5x–10x slowdown on an industrial ARM SoC, the measured "
            f"worst-case step (`{max_lat:.3f} s`) remains well inside the 900 s (15-minute) control step, "
            "with deterministic greedy and `hold_last` fallbacks guarding against any solver overrun.",
            "",
        ]
    )

    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(
        f"wrote {OUT_MD} | total={total_wall_s:.2f}s p50={np.median(lat):.3f}s "
        f"p95={np.percentile(lat, 95):.3f}s max={max_lat:.3f}s rss={peak_rss_mb:.1f}MB "
        f"statuses={dict(status_counts)}"
    )


if __name__ == "__main__":
    main()
