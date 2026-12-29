"""Measure the 30 kWh / 15 kW LV-busbar BESS daily discharge from two one-day simulations (#181).

Writes results/secondlife_throughput.csv, read by scripts/secondlife_report.py. The two runs are local,
single-threaded, one synthetic 44 C day under DT Guardian with the battery and no outage (normal peak
shaving) and with the committed 6-hour daily outage window (outage day). Both use the register
(config/assumptions.yaml); the scenario specs are written from the template below, never hand-edited.

Usage (from the repository root, about two minutes serial):

    PYTHONPATH=src .venv/bin/python scripts/secondlife_throughput.py

SYNTHETIC: the weather day is a synthetic 44 C profile and the loads are the repository's synthetic
DT-REF loads. This measures the simulator's dispatch on synthetic inputs, not field throughput.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import yaml

from dtg.config import repo_root

STEP_H = 0.25
BESS_KWH = 30.0
SCRATCH_DIR = "outputs/secondlife_throughput"
CSV_NAME = "secondlife_throughput.csv"
MANIFEST_NAME = "secondlife_throughput_manifest.json"
OUTAGE_WINDOWS = [["22:00", "24:00"], ["00:00", "04:00"]]
CASES = {
    "normal_no_outage": {"outages": False},
    "outage_6h_daily": {"outages": True},
}
TEMPLATE = {
    "variant": "DT-REF",
    "seed": 20261207,
    "days": {"synthetic": {"tmax": 44, "tmin": 30, "n": 1}},
    "controller": {"name": "dt_guardian", "params": {}},
    "forecaster": {"name": "quantile_gbm", "params": {}},
    "bess_kwh": BESS_KWH,
    "bess_topology": "lv_busbar",
    "overrides": {"bess.p_max_kw": 15},
    "headroom_every_steps": 4,
}


def scenario_spec(label: str, outages: bool) -> dict:
    spec = json.loads(json.dumps(TEMPLATE))
    spec["name"] = f"secondlife_throughput_{label}"
    if outages:
        spec["events"] = {
            "overrides": {"outages_local": OUTAGE_WINDOWS, "disable": ["comms", "meter", "timeouts"]}
        }
    else:
        spec["events"] = {"overrides": {"disable": ["outages", "comms", "meter", "timeouts"]}}
    spec["description"] = (
        f"One synthetic 44 C day, {BESS_KWH:g} kWh / 15 kW LV-busbar BESS, DT Guardian, "
        f"{'with the 6-hour daily outage window' if outages else 'no outages'} (#181 throughput)."
    )
    return spec


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _guard_temperature() -> str:
    try:
        text = subprocess.check_output(["sensors"], text=True, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        return "unavailable"
    match = re.search(r"Tctl:\s+\+?(-?[0-9.]+)", text)
    if not match:
        return "unavailable"
    temp = float(match.group(1))
    if temp >= 85.0:
        raise SystemExit(f"Tctl {temp} C is at or above 85 C; not starting simulations")
    return f"{temp:.1f}"


def _run(spec_path: Path) -> tuple[Path, float]:
    env = dict(
        os.environ, PYTHONPATH="src", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1"
    )
    started = time.perf_counter()
    completed = subprocess.run(
        ["nice", "-n", "19", sys.executable, "-m", "dtg.simulator.run", str(spec_path)],
        cwd=repo_root(),
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    elapsed = time.perf_counter() - started
    match = re.search(r"output=(\S+)", completed.stdout + completed.stderr)
    if not match:
        raise SystemExit(f"could not find the output directory for {spec_path.name}")
    return Path(match.group(1)), elapsed


def integrate(run_dir: Path) -> dict:
    frame = pd.read_csv(run_dir / "timeseries.csv")
    power = frame["bess_p_kw"].astype(float)
    discharge = float((power.clip(lower=0.0) * STEP_H).sum())
    charge = float(((-power).clip(lower=0.0) * STEP_H).sum())
    return {
        "steps": int(len(frame)),
        "discharge_kwh_per_day": discharge,
        "charge_kwh_per_day": charge,
        "equivalent_cycles_per_day": discharge / BESS_KWH,
        "soc_min": float(frame["bess_soc"].min()),
        "soc_max": float(frame["bess_soc"].max()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--results-dir", default=str(repo_root() / "results"))
    args = parser.parse_args(argv)
    temp = _guard_temperature()
    scratch = repo_root() / SCRATCH_DIR
    scratch.mkdir(parents=True, exist_ok=True)
    rows = []
    for label, opts in CASES.items():
        spec_path = scratch / f"{label}.yaml"
        spec_path.write_text(
            yaml.safe_dump(scenario_spec(label, opts["outages"]), sort_keys=False), encoding="utf-8"
        )
        run_dir, elapsed = _run(spec_path)
        measured = integrate(run_dir)
        rows.append(
            {
                "case": label,
                "outages": opts["outages"],
                "runtime_s": round(elapsed, 1),
                "run_dir": str(run_dir.relative_to(repo_root())),
                **measured,
                "spec_sha256": _sha256(spec_path),
            }
        )
        print(
            f"{label}: discharge {measured['discharge_kwh_per_day']:.2f} kWh/day, "
            f"{measured['equivalent_cycles_per_day']:.3f} cycles/day ({elapsed:.1f} s)"
        )
    frame = pd.DataFrame(rows)
    out = Path(args.results_dir)
    out.mkdir(parents=True, exist_ok=True)
    frame.to_csv(out / CSV_NAME, index=False, float_format="%.6f")
    manifest = {
        "banner": "SYNTHETIC: one synthetic 44 C day per case; measures dispatch on synthetic inputs, not "
        "field throughput.",
        "bess_kwh": BESS_KWH,
        "p_max_kw": 15,
        "topology": "lv_busbar",
        "controller": "dt_guardian",
        "tctl_c_before_runs": temp,
        "outputs": {CSV_NAME: hashlib.sha256((out / CSV_NAME).read_bytes()).hexdigest()},
    }
    (out / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out / CSV_NAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
