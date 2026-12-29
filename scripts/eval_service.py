"""Run pump-only development or a clean, precommitted matched evaluation."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.config import repo_root
from dtg.experiments.service_study import (
    fit_ablation,
    issued_load,
    make_week,
    pick_arms,
    replay,
    score,
    solar_contrast,
    study_cells,
    summary_md,
)
from dtg.simulator.run import git_metadata
from dtg.simulator.water import service_config

LOCK = repo_root() / "config/service_lock.json"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False, sort_keys=True) + "\n")


def run(split: str, weeks: int, out: Path):
    start = time.monotonic()
    meta = git_metadata()
    evaluation = split == "evaluation"
    if not 1 <= weeks <= 13 or (evaluation and weeks != 13):
        raise ValueError("evaluation requires all 13 weeks")
    if evaluation and meta["git_dirty"]:
        raise ValueError("dirty checkout: freeze the protocol and commit before evaluation")
    if out.exists():
        raise FileExistsError(out)
    water = service_config()
    root = repo_root()
    paths = [
        "docs/benchmarks/water-service-v1.md",
        "config/assumptions.yaml",
        "config/water_service.yaml",
        "data/weather/lucknow_summer.csv",
        "src/dtg/dispatch/water_policy.py",
        "src/dtg/experiments/service_study.py",
        "src/dtg/simulator/import_limit.py",
        "src/dtg/simulator/water.py",
        "scripts/eval_service.py",
    ]
    paths.extend(
        str(path.relative_to(root))
        for path in (root / "src/dtg").rglob("*.py")
        if "dashboard" not in path.parts
    )
    hashes = {k: digest(root / k) for k in sorted(set(paths))}
    primary = None
    if evaluation:
        lock = json.loads(LOCK.read_text())
        if hashes != lock["inputs"] or lock["weeks"] != 13:
            raise ValueError("study inputs differ from development lock")
        primary = (lock["rival"], lock["candidate"])
        if primary[0] not in ("B", "C") or primary[1] not in ("D", "E"):
            raise ValueError("invalid frozen pair")
    out.mkdir(parents=True)
    try:
        worlds = [make_week(2025 if evaluation else 2024, n) for n in range(1, weeks + 1)]
        model = fit_ablation([make_week(2024, i) for i in range(1, 14)], worlds) if evaluation else None
        rows = []
        previous_day = None
        for i, w in enumerate(worlds, 1):
            fc = issued_load(w, model) if evaluation else None
            rows.extend(study_cells(w, i, water, primary, fc, previous_day))
            lag = issued_load(w, previous_day=previous_day)
            previous_day = np.where(w.grid[-96:], w.p[-96:], lag[-96:])
            print(
                f"{split} week {i}/{weeks}, {len(rows)} policy-weeks, {time.monotonic() - start:.1f}s",
                flush=True,
            )
        df = pd.DataFrame(rows)
        if len(df) != weeks * (80 if evaluation else 40):
            raise ValueError("incomplete study grid")
        r, c = primary or pick_arms(df)
        if not evaluation:
            write_json(out / "selection.json", dict(rival=r, candidate=c, weeks=weeks, inputs=hashes))
        reports = {key: score(frame, r, c) for key, frame in df.groupby("solar")}
        if evaluation:
            write_json(out / "solar_contrast.json", solar_contrast(df, r, c))
        actual = df[df.solar == "actual"]
        for rival, candidate in (("B", c), ("C", c), ("D", "E"), ("E", "E_model")):
            if candidate in actual.controller.values:
                reports[f"{candidate}_vs_{rival}"] = score(actual, rival, candidate)
        df.to_csv(out / "pairs.csv", index=False, float_format="%.10g")
        write_json(out / "scores.json", reports)
        (out / "scorecard.md").write_text(summary_md(df, reports, split, (r, c)))
        # Predeclared illustrative replay, separate from inferential statistics.
        w = worlds[0]
        with (out / "decision_log.jsonl").open("w") as f:
            for name in (r, c):
                trace = []
                replay(w, 1, "short", 0.8, "actual", name, water, issued_load(w), trace=trace)
                for row in trace:
                    f.write(json.dumps(row, allow_nan=False) + "\n")
        write_json(
            out / "manifest.json",
            {
                **meta,
                "split": split,
                "inputs": hashes,
                "selection_sha256": digest(LOCK if evaluation else out / "selection.json"),
                "python": sys.version,
                "lightgbm": version("lightgbm"),
                "numpy": np.__version__,
                "pandas": pd.__version__,
                "rival": r,
                "candidate": c,
                "weeks": weeks,
                "policy_weeks": len(rows),
                "seed": water["seed"],
                "synthetic": True,
                "runtime_s": round(time.monotonic() - start, 3),
                "trace_scope": "week 1, short, 0.8, actual solar, primary pair only",
                "outputs": {file.name: digest(file) for file in out.iterdir()},
            },
        )
    except Exception as exc:
        write_json(out / "failure.json", {**meta, "error": str(exc)})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["dev", "evaluation"], required=True)
    parser.add_argument("--weeks", type=int, default=13)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.split, args.weeks, args.out)
