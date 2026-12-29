"""Replay only causal reserve charging on the 40 published synthetic outage worlds.

Run with python -m dtg.experiments.reserve_replay --out results/reserve --workers 3.
Historical scores retain their original controller information sets and software revision.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import platform
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from dtg.config import repo_root
from dtg.experiments import headline, reserve_study
from dtg.experiments._common import csv_text, package_version, text_sha256
from dtg.experiments.montecarlo import mc_grid, sample_seed
from dtg.simulator.run import git_metadata

SOURCE = repo_root() / "results" / "mc"
SCENARIO = "outage_6h_30kwh_busbar"
CONTROLLERS = ("no_control", "tariff_dr", "battery_only", "dt_guardian")
GRID = mc_grid(fast=False, samples=40, families=[SCENARIO], controllers=CONTROLLERS)


@dataclass(frozen=True)
class World:
    sample: int
    spec: dict
    guardian: float
    battery: float
    outage_min: float


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_worlds(source: Path = SOURCE) -> list[World]:
    """Check both CSVs, then reconstruct and validate every historical controller spec."""
    manifest = json.loads((source / "manifest.json").read_text())
    if (
        manifest["generator"] != "dtg.experiments.montecarlo"
        or manifest["git_dirty"]
        or manifest["grid"] != GRID
    ):
        raise ValueError("expected the published 40-world Monte Carlo grid")

    def read_table(name):
        data = (source / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != manifest["outputs"][name]:
            raise ValueError(f"historical checksum mismatch for {name}")
        return list(csv.DictReader(io.StringIO(data.decode("utf-8"))))

    draws, samples = read_table("draws.csv"), read_table("samples.csv")
    count = GRID["samples"]
    if (
        len(draws) != count
        or len(samples) != len(manifest["cells"])
        or len(samples) != count * len(CONTROLLERS)
    ):
        raise ValueError("incomplete historical grid")
    _, base = headline.scenario_spec(SCENARIO, fast=False)
    worlds = []
    for k, draw in enumerate(draws):
        seed = int(draw["seed"])
        if int(draw["sample"]) != k or seed != sample_seed(GRID["master_seed"], k):
            raise ValueError(f"wrong historical draw or seed for sample {k}")
        overrides = {name: float(draw[name]) for name in manifest["parameters"]}
        spec = {**base, "seed": seed, "overrides": {**base["overrides"], **overrides}}
        scores = {}
        outages = set()
        for j, policy in enumerate(CONTROLLERS):
            i = k * len(CONTROLLERS) + j
            cell, row = manifest["cells"][i], samples[i]
            digest = headline.spec_sha256(headline.cell_spec(spec, policy, "scenario"))
            expected = dict(sample=k, seed=seed, controller=policy, scenario=SCENARIO, spec_sha256=digest)
            if (
                cell["index"] != i
                or any(cell[key] != val or row[key] != str(val) for key, val in expected.items())
                or row["forecaster"] != spec["forecaster"]["name"]
            ):
                raise ValueError(f"unpaired historical cell {k} / {policy}")
            scores[policy] = float(row["essential_eens_kwh"])
            outages.add(float(row["outage_min"]))
        if len(outages) != 1:
            raise ValueError(f"inconsistent outage duration for sample {k}")
        worlds.append(
            World(
                k, {**spec, "family": SCENARIO}, scores["dt_guardian"], scores["battery_only"], outages.pop()
            )
        )
    return worlds


def compare(world: World, actual: dict) -> dict:
    """Positive gaps measure additional unserved critical energy above the physical minimum."""
    if (
        actual["policy"] != "reserve_only"
        or actual["world"] != world.spec["name"]
        or actual["seed"] != world.spec["seed"]
        or actual["outage_min"] != world.outage_min
    ):
        raise ValueError(f"unpaired reserve replay for sample {world.sample}")
    floor, reserve = actual["minimum_eens_kwh"], actual["essential_eens_kwh"]
    if not all(math.isfinite(v) and v >= 0 for v in (floor, reserve, world.guardian, world.battery)):
        raise ValueError("invalid essential EENS")
    row = {
        "sample": world.sample,
        "seed": world.spec["seed"],
        "historical_dt_guardian_eens_kwh": world.guardian,
        "historical_battery_only_eens_kwh": world.battery,
        "minimum_eens_kwh": floor,
        "reserve_only_eens_kwh": reserve,
    }
    scores = {"dt_guardian": world.guardian, "battery_only": world.battery, "reserve_only": reserve}
    for policy, score in scores.items():
        gap = score - floor
        if gap < -reserve_study.EPS or (policy == "reserve_only" and gap > reserve_study.EPS):
            raise ValueError(f"inconsistent physical bound for sample {world.sample} / {policy}")
        row[f"{policy}_gap_kwh"] = 0.0 if abs(gap) <= reserve_study.EPS else gap
    return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=repo_root() / "results" / "reserve")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args(argv)
    if args.workers < 1:
        parser.error("--workers must be positive")
    source = git_metadata()
    if source["git_dirty"]:
        parser.error("commit or stash pending changes before generating evidence")
    original = json.loads((SOURCE / "manifest.json").read_text())
    inputs = {name: _sha(SOURCE / name) for name in ("manifest.json", "draws.csv", "samples.csv")}
    worlds = load_worlds()
    cells = [(w.spec, "reserve_only") for w in worlds]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        runs = list(pool.map(reserve_study.evaluate, cells))
    rows = [compare(w, r) for w, r in zip(worlds, runs, strict=True)]
    if git_metadata() != source or any(_sha(SOURCE / name) != h for name, h in inputs.items()):
        raise RuntimeError("source changed during replay")
    table = csv_text(list(rows[0]), [list(row.values()) for row in rows])
    manifest = {
        **source,
        "generator": "dtg.experiments.reserve_replay",
        "historical_git_sha": original["git_sha"],
        "historical_files_sha256": inputs,
        "historical_policies": ["dt_guardian", "battery_only"],
        "replayed_policy": "reserve_only",
        "synthetic": True,
        "scenario": SCENARIO,
        "worlds": len(rows),
        "workers": args.workers,
        "python": platform.python_version(),
        "packages": {k: package_version(k) for k in ("numpy", "pandas", "pyyaml")},
        "replay_inputs_sha256_by_sample": {
            w.sample: r["inputs_sha256"] for w, r in zip(worlds, runs, strict=True)
        },
        "gap_tolerance_kwh": reserve_study.EPS,
        "at_minimum": {
            p: sum(row[f"{p}_gap_kwh"] == 0 for row in rows)
            for p in ("dt_guardian", "battery_only", "reserve_only")
        },
        "sha256": {"replay.csv": text_sha256(table)},
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "replay.csv").write_bytes(table.encode("utf-8"))
    (args.out / "replay_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Replayed {len(rows)} synthetic worlds in {args.out}. At minimum {manifest['at_minimum']}")


if __name__ == "__main__":
    main()
