"""Additional comparator with no charger commands. Run after review_catchup.py."""

import argparse
import csv
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import review_catchup as base

TABLE = base.OUT / "unmanaged.csv"


def run(spec):
    from dtg.dispatch.baselines import PUMP_LOAD_CLASS, TariffDR

    original = TariffDR.plan

    def pumps(self, *args, **kwargs):
        plan = original(self, *args, **kwargs)
        return replace(
            plan, actions=[a for a in plan.actions if self.all_flex[a.load_id].load_class == PUMP_LOAD_CLASS]
        )

    with patch.object(TariffDR, "plan", pumps):
        return {**base.evaluate(spec, "counter"), "policy": "counter_no_ev_control"}


def verify():
    batch = base.read(base.TABLE)
    base.validate(batch)
    rows = base.read(TABLE)
    if any(r["policy"] != "counter_no_ev_control" for r in rows):
        raise ValueError("Wrong policy")
    check = [r for r in batch if r["policy"] != "counter"] + [{**r, "policy": "counter"} for r in rows]
    result = base.validate(check)["counter"]
    result["over_nameplate_cases"] = sum(float(r["peak_kva"]) > 200 for r in rows)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    if args.write:
        specs = [
            s for s in json.loads((base.ARCHIVE / "worlds.json").read_bytes()) if s["family"] == "clustered"
        ]
        with TABLE.open("w", encoding="utf8", newline="") as f:
            for i, spec in enumerate(specs):
                row = run(spec)
                if not i:
                    writer = csv.DictWriter(f, fieldnames=list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                print(spec["name"], flush=True)
    result = verify()
    files = [TABLE, base.OUT / "EXTENSION.md", base.OUT / "manifest.json", Path(__file__).resolve()]
    data = {
        "means_and_count": result,
        "sha256": {f.name: hashlib.sha256(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest() for f in files},
    }
    path = base.OUT / "unmanaged.json"
    if args.write:
        path.write_bytes((json.dumps(data, indent=2, sort_keys=True) + "\n").encode())
    if json.loads(path.read_bytes()) != data:
        raise ValueError("Unmanaged evidence changed")
    print("12 matched runs without EV control verified")


if __name__ == "__main__":
    main()
