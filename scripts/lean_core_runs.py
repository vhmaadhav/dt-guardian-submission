"""Benefit runner for the Lean Peri-Urban Core tiers (#181): paired simulator runs.

Runs 3 Core tiers x 2 controllers (``no_control`` and ``dt_guardian``) = 6 paired cells on the base
scenario (default ``hot_evening``), each on its hottest contiguous ``--days`` (default 1). The runner is
serial and single-threaded. Heavy runs belong on Kaggle: this script is written to be
run there, and it is not run on the laptop except with ``--dry-run``, which prints the cell list and writes
nothing.

    PYTHONPATH=src .venv/bin/python scripts/lean_core_runs.py [--days 1]
    PYTHONPATH=src .venv/bin/python scripts/lean_core_runs.py --dry-run

Outputs: results/lean_core_runs.csv and results/lean_core_runs_manifest.json. Commit them only after a
real run; until they are committed, scripts/lean_core_report.py reports every benefit as n/a.

SYNTHETIC: the runs are simulated, not field data.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import time
from pathlib import Path
from typing import Any

import pandas as pd

from dtg.config import repo_root
from dtg.experiments import headline as H
from dtg.experiments import lean_core as L
from dtg.experiments import metrics as M
from dtg.experiments import sweep
from dtg.experiments._common import THREAD_ENV

CSV_NAME = "lean_core_runs.csv"
MANIFEST_NAME = "lean_core_runs_manifest.json"
GROUP = "lean_core"


def build_cells(days: int, base: str) -> list[sweep.Cell]:
    """Six cells, tier-major: each tier's no_control then dt_guardian. Each tier's cell spec is the base
    scenario with its hottest-contiguous day pick, its overrides merged in and its own name."""
    _, scenario = H.scenario_spec(base, fast=False)
    cells: list[sweep.Cell] = []
    for tier in L.TIERS:
        spec = copy.deepcopy(scenario)
        spec["days"] = {"pick": "hottest_contiguous", "n": days}
        spec["overrides"] = {**spec.get("overrides", {}), **tier.overrides}
        spec["name"] = tier.key
        spec["description"] = tier.description
        for controller in L.CONTROLLERS:
            cells.append(
                sweep.Cell(
                    group=GROUP,
                    scenario=spec["name"],
                    label=spec["name"],
                    participation_pct=None,
                    controller=controller,
                    spec=H.cell_spec(spec, controller, "scenario"),
                )
            )
    return cells


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo_root(), text=True).strip()


def _version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


def _positive_int(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("--days must be an integer >= 1")
    return number


def _flat_row(cell: sweep.Cell, result: dict[str, Any], days: int, base: str) -> dict[str, Any]:
    row: dict[str, Any] = {
        "tier": cell.spec["name"],
        "controller": cell.controller,
        "days": days,
        "base_scenario": base,
        "opt_in_circuits_n": result["opt_in_circuits_n"],
        "solver_fallback_greedy_steps": result["solver_fallback_greedy_steps"],
        "runtime_s": result["runtime_s"],
    }
    row.update({key: result["metrics"][key] for key in M.METRICS})
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--days", type=_positive_int, default=L.DEFAULT_DAYS)
    parser.add_argument("--base", default=L.BASE_SCENARIO)
    parser.add_argument("--out", help="output directory (default: the results directory)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print each cell's name, controller, days, overrides and spec hash; run nothing, write nothing",
    )
    args = parser.parse_args(argv)
    cells = build_cells(args.days, args.base)

    if args.dry_run:
        for cell in cells:
            overrides = cell.spec.get("overrides", {})
            print(
                f"{cell.spec['name']}  controller={cell.controller}  days={cell.spec['days']}  "
                f"overrides={json.dumps(overrides, sort_keys=True)}  "
                f"spec_sha256={H.spec_sha256(cell.spec)}"
            )
        print(f"{len(cells)} cells; nothing run and nothing written (--dry-run)")
        return 0

    for name in THREAD_ENV:
        os.environ.setdefault(name, "1")
    try:
        os.nice(19)
    except OSError:
        pass
    started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    cell_meta: list[dict[str, Any]] = []
    for cell in cells:
        result = sweep.run_cell(cell)
        rows.append(_flat_row(cell, result, args.days, args.base))
        cell_meta.append(
            {
                "name": cell.spec["name"],
                "controller": cell.controller,
                "spec_sha256": result["spec_sha256"],
                "config_sha256": result["config_sha256"],
                "n_steps": result["n_steps"],
                "runtime_s": round(result["runtime_s"], 3),
            }
        )

    out_dir = Path(args.out) if args.out else repo_root() / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(rows)
    csv_text = frame.to_csv(index=False, float_format="%.6f")
    (out_dir / CSV_NAME).write_text(csv_text, encoding="utf-8")
    manifest = {
        "banner": L.SYNTHETIC,
        "base": args.base,
        "cells": cell_meta,
        "command": f"PYTHONPATH=src .venv/bin/python scripts/lean_core_runs.py --days {args.days}",
        "days": args.days,
        "generator": "scripts/lean_core_runs.py",
        "git_dirty": bool(_git("status", "--porcelain", "--", ".", ":!results").strip()),
        "git_sha": _git("rev-parse", "HEAD"),
        "issue": "#181",
        "outputs": {CSV_NAME: hashlib.sha256(csv_text.encode("utf-8")).hexdigest()},
        "packages": {"numpy": _version("numpy"), "pandas": _version("pandas")},
        "platform": platform.platform(),
        "python": platform.python_version(),
        "runtime_s": round(time.perf_counter() - started, 3),
        "synthetic": L.SYNTHETIC,
    }
    (out_dir / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {out_dir / CSV_NAME} and {out_dir / MANIFEST_NAME} ({manifest['runtime_s']} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
