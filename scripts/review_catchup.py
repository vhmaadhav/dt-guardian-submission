"""Test an outage-aware run-time counter against the two matched archive arms."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import fmean
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/catchup"
ARCHIVE = ROOT / "results/reserve"
ARMS = ("reserve_tariff", "reserve_flex", "counter")
TABLE = OUT / "results.csv"


def evaluate(spec, arm):
    from dtg.dispatch.baselines import TariffDR
    from dtg.experiments import reserve_study as study

    if arm != "counter":
        return study.evaluate((spec, arm))
    original = TariffDR.__init__
    calls = []

    def extend(self, *args, **kw):
        original(self, *args, **kw)
        if (self.pump_start, self.pump_end) != (300, 600):
            raise ValueError("Baseline window changed")
        self.pump_end = 22 * 60
        calls.append(True)

    with patch.object(TariffDR, "__init__", extend):
        row = study.evaluate((spec, "reserve_tariff"))
    if len(calls) != 1:
        raise ValueError("Expected one adjusted controller")
    return {**row, "policy": arm}


def read(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def validate(rows):
    reference = {
        (r["world"], r["policy"]): r for r in read(ARCHIVE / "samples.csv") if r["family"] == "clustered"
    }
    worlds = {k for k, _ in reference}
    cells = {(r["world"], r["policy"]): r for r in rows}
    if len(worlds) != 12 or len(rows) != 36 or set(cells) != {(w, a) for w in worlds for a in ARMS}:
        raise ValueError("Incomplete cells")
    metrics = [
        k
        for k in next(iter(reference.values()))
        if k not in {"family", "world", "seed", "inputs_sha256", "policy"}
    ]
    for world in sorted(worlds):
        if (
            len({cells[world, a]["inputs_sha256"] for a in ARMS}) != 1
            or len(cells[world, ARMS[0]]["inputs_sha256"]) != 64
        ):
            raise ValueError("Unmatched world")
        for a in ARMS:
            r = cells[world, a]
            ref = reference[world, ARMS[0] if a == "counter" else a]
            if r["family"] != "clustered" or r["seed"] != ref["seed"]:
                raise ValueError("World mismatch")
            for k in metrics:
                if not math.isfinite(float(r[k])):
                    raise ValueError(k)
                if a != "counter" or k in {
                    "steps",
                    "outage_min",
                    "ev_eligible_sessions_n",
                    "ev_truncated_sessions",
                    "ev_truncated_requested_kwh",
                    "minimum_eens_kwh",
                }:
                    if not math.isclose(float(r[k]), float(ref[k]), abs_tol=1e-7, rel_tol=0):
                        raise ValueError((world, a, k, r[k], ref[k]))
    return {a: {k: fmean(float(cells[w, a][k]) for w in sorted(worlds)) for k in metrics} for a in ARMS}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    if args.write:
        specs = [s for s in json.loads((ARCHIVE / "worlds.json").read_bytes()) if s["family"] == "clustered"]
        with TABLE.open("w", encoding="utf8", newline="") as f:
            for i, spec in enumerate(specs):
                for arm in ARMS:
                    row = evaluate(spec, arm)
                    if not i and arm == ARMS[0]:
                        writer = csv.DictWriter(f, fieldnames=list(row), lineterminator="\n")
                        writer.writeheader()
                    writer.writerow(row)
                    print(spec["name"], arm, flush=True)
    summary = validate(read(TABLE))
    files = [
        TABLE,
        OUT / "PROTOCOL.md",
        ARCHIVE / "worlds.json",
        ARCHIVE / "samples.csv",
        Path(__file__).resolve(),
        ROOT / "src/dtg/dispatch/baselines.py",
        ROOT / "src/dtg/experiments/reserve_study.py",
    ]
    hashes = {
        str(path.relative_to(ROOT).as_posix()): hashlib.sha256(
            path.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
        for path in files
    }
    for name, content in [("summary", summary), ("manifest", hashes)]:
        path = OUT / (name + ".json")
        if args.write:
            path.write_bytes((json.dumps(content, indent=2, sort_keys=True) + "\n").encode())
        if json.loads(path.read_bytes()) != content:
            raise ValueError("Mismatch " + name)
    print("36 matched runs verified")


if __name__ == "__main__":
    main()
