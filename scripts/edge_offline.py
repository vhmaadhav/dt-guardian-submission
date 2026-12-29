"""One simulated day of control decisions, with the time, memory and network state of the process.

Run through scripts/edge_offline.sh, which sets the limits. Rules: docs/benchmarks/real-claims.md, part F.
"""

from __future__ import annotations

import json
import resource
import socket
import time
from collections import Counter
from pathlib import Path

import numpy as np

from dtg.simulator.run import ScenarioRun

SCENARIO = Path(__file__).resolve().parents[1] / "scenarios" / "demo_hot_day_replay.yaml"


def network_reachable() -> bool:
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=3).close()
        return True
    except OSError:
        return False


def main() -> None:
    before = network_reachable()
    run, seconds, status = ScenarioRun(SCENARIO), [], Counter()
    for i in range(run.n_steps):
        t0 = time.perf_counter()
        ctx = run.begin_step(i)
        plan = run.plan_with(run.controller, ctx)
        seconds.append(time.perf_counter() - t0)
        status[str(plan.solver_status)] += 1
        run.apply(ctx, plan)
    result = run.finish(write=False)
    out = {
        "network_reachable": [before, network_reachable()],
        "interfaces": sorted(name for _, name in socket.if_nameindex()),
        "decisions": len(seconds),
        "slowest_s": round(max(seconds), 3),
        "median_s": round(float(np.median(seconds)), 3),
        "peak_memory_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        "status": dict(status),
        "essential_unserved_kwh": round(float(result.summary["critical_unserved_kwh"]), 6),
    }
    print(json.dumps(out))


if __name__ == "__main__":
    main()
