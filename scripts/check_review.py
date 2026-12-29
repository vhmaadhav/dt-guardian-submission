"""One-command audit of the stored evidence. Needs only Python 3.12, no installed packages.

If a SHA256SUMS.txt sits beside the README (as in an exported archive), its file inventory is checked too.
"""

import csv
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import fmean

ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / "review"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def verify_files(root):
    recorded = set()
    for line in (root / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        expected, rel = line.split("  ", 1)
        path = (root / rel).resolve()
        check(path.is_relative_to(root) and path not in recorded, f"Invalid path {rel}")
        recorded.add(path)
        check(sha(path) == expected, f"Changed file {rel}")
    check(len(recorded) > 0, "Empty inventory")
    print(f"Verified {len(recorded)} file checksums. Integrity check only, no signature.")


def invoke(name, *args, sibling_import=False):
    flags = ["-S", "-B"] if sibling_import else ["-I", "-S", "-B"]
    subprocess.run([sys.executable, *flags, str(ROOT / "scripts" / name), *args], cwd=ROOT, check=True)


def counter_rows(file, arm):
    with (REVIEW / "catchup" / file).open(encoding="utf-8", newline="") as stream:
        rows = [row for row in csv.DictReader(stream) if row["policy"] == arm]
    check(len(rows) == 12, "Incomplete timer comparison")
    return {r["world"]: r for r in rows}


def compare_timer():
    local = counter_rows("results.csv", "reserve_flex")
    timer = counter_rows("unmanaged.csv", "counter_no_ev_control")
    check(len(local) == 12 and set(local) == set(timer), "Incomplete timer pairs")
    for key in local:
        left, right = local[key], timer[key]
        check(left["inputs_sha256"] == right["inputs_sha256"], "Different simulation inputs")
        check(float(left["pump_shortfall_h"]) == float(right["pump_shortfall_h"]) == 0, "Pump tie changed")
        for metric in ["essential_eens_kwh", "final_battery_kwh"]:
            check(math.isclose(float(left[metric]), float(right[metric]), abs_tol=1e-7, rel_tol=0), metric)
    for metric, expected, wins in [
        ("peak_kva", -2.32, 8),
        ("ev_unmet_kwh", -1.16, 4),
        ("tod_energy_cost_inr", 48.05, 1),
    ]:
        diff = [float(local[w][metric]) - float(timer[w][metric]) for w in sorted(local)]
        check(round(fmean(diff), 2) == expected and sum(d < -1e-7 for d in diff) == wins, metric)
        print(f"Local minus counter with default chargers, {metric} = {fmean(diff):+.2f} per three days")


def main():
    if (ROOT / "SHA256SUMS.txt").is_file():
        verify_files(ROOT)
    for rel, expected in json.loads((REVIEW / "solar/manifest.json").read_bytes())["sha256"].items():
        check(sha(ROOT / rel) == expected, rel)
    invoke("review_reserve.py")
    invoke("review_catchup.py")
    invoke("review_unmanaged.py", sibling_import=True)
    compare_timer()
    invoke("verify_service.py")
    with tempfile.TemporaryDirectory() as tmp:
        invoke("build_review_demo.py", "--out", tmp)
        for name in ("index.html", "water-replay.html", "fallback.html"):
            check(sha(Path(tmp) / name) == sha(REVIEW / "demo" / name), name)
    print("Three offline pages reproduced. All checks passed for stored synthetic evidence.")


if __name__ == "__main__":
    main()
