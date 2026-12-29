"""Prepare disjoint N=340 London fleet profiles and an external EV shape check on Kaggle."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
from pathlib import Path

import pandas as pd

from dtg.config import load_assumptions, value
from dtg.schema import TZ
from dtg.simulator.loads import _ev_block
from dtg.simulator.real_fleet import (
    build_profiles,
    read_arrow_households,
    session_summary,
    sha256,
    write_profiles,
)


def prepare(sources: dict, out: Path, *, start="2013-05-29", end="2013-06-01", dts=3, seed=20261207):
    if not 3 <= dts <= 5:
        raise ValueError("the production fleet requires 3–5 disjoint DT cohorts")
    for asset in sources["assets"]:
        if sha256(asset["local_path"]) != asset["sha256"]:
            raise ValueError(f"source changed after fetch: {asset['path']}")
    paths = [a["local_path"] for a in sources["assets"] if a["role"] == "households"]
    households = read_arrow_households(paths, start, end)
    profiles, manifest = build_profiles(households, households_per_dt=340, dts=dts, seed=seed)
    manifest["sources"] = [
        {k: a[k] for k in ("repo", "revision", "path", "sha256", "bytes")} for a in sources["assets"]
    ]
    manifest["lcl_original_licence"] = sources["lcl_original_licence"]
    manifest["lcl_primary_source"] = sources["lcl_primary_source"]
    manifest["overlays"] = (
        "synthetic EVs, pumps, cooling, clinic/telecom, lighting; "
        "PV and Lucknow ambient remain scenario inputs"
    )
    manifest["removed_synthetic_base"] = (
        "household base and all shop fixed demand; cooling retained, including non-opt-in cooling"
    )
    manifest["reactive_power"] = (
        "not measured; existing neighbourhood.low_income_pf applied to each aggregate feeder base"
    )
    manifest["forecaster_protocol"] = (
        "scenario forecasters, no GBM fit on duplicated cross-year household shapes; "
        "use --forecaster scenario"
    )
    manifest["packages"] = {p: importlib.metadata.version(p) for p in ("numpy", "pandas", "pyarrow")}
    out.mkdir(parents=True, exist_ok=True)
    write_profiles(profiles, manifest, out / "profiles.csv.gz")
    columns = {
        "session_id",
        "provider_id",
        "session_start",
        "session_end",
        "energy_kwh",
        "peak_power_kw",
        "session_error",
    }
    frames = [
        pd.read_csv(a["local_path"], usecols=lambda c: c in columns)
        for a in sources["assets"]
        if a["role"] == "ev_sessions"
    ]
    if not frames:
        raise ValueError("no pinned EV session files")
    sessions = pd.concat(frames, ignore_index=True)
    observed = session_summary(sessions)
    ids = [name for name in ("provider_id", "session_id") if name in sessions]
    observed["duplicate_identifier_rows"] = int(sessions.duplicated(ids).sum()) if ids else None
    observed["duplicate_policy"] = (
        "retain all source rows; duplicate identifiers disclosed, not treated as independent evidence"
    )
    cfg = load_assumptions()
    # This is the existing generator's request shape, not a controller/simulator run or a fit.
    index = pd.date_range("2025-05-01", "2025-07-01", freq="15min", inclusive="left", tz=TZ)
    _, requests, _ = _ev_block(
        cfg, index, index.normalize().unique(), int(value(cfg, "ev_yard.vehicles")), seed
    )
    synthetic = session_summary(
        pd.DataFrame(
            {
                "session_start": requests.arrival,
                "session_end": requests.departure,
                "energy_kwh": requests.energy_kwh,
                "peak_power_kw": requests.charger_kw,
            }
        )
    )
    comparison = {
        "observed_tennessee_delivered": observed,
        "synthetic_indian_erickshaw_requested": synthetic,
        "synthetic_seed": seed,
        "synthetic_window": "2025-05-01 to 2025-07-01 exclusive",
        "limits": (
            "Different regions/vehicles and delivered-versus-requested energy. "
            "UTC arrival clocks differ by region. Nominal dwell omits extra midday connection windows. "
            "Shape description only; no Indian external-validation or calibration claim."
        ),
    }
    (out / "ev_shape.json").write_text(json.dumps(comparison, indent=2, sort_keys=True) + "\n")
    lines = [
        "# EV session shape check",
        "",
        comparison["limits"],
        "",
        "| Quantity | Quantile | Tennessee observed/delivered | Synthetic e-rickshaw/requested |",
        "|---|---|---|---|",
    ]
    for key in ("energy_kwh", "dwell_h", "peak_power_kw", "arrival_hour_utc"):
        for q in ("0.1", "0.5", "0.9"):
            lines.append(f"| {key} | {q} | {observed[key][q]} | {synthetic[key][q]} |")
    for key in ("rows", "valid_sessions", "rejected_sessions", "energy_above_peak_times_dwell_count"):
        lines.append(f"| {key} | count | {observed[key]} | {synthetic[key]} |")
    lines += [
        "",
        f"Observed duplicate identifier rows (retained): {observed['duplicate_identifier_rows']}.",
        "",
    ]
    (out / "ev_shape.md").write_text("\n".join(lines))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--start", default="2013-05-29")
    parser.add_argument("--end", default="2013-06-01")
    parser.add_argument("--dts", type=int, default=3)
    args = parser.parse_args()
    prepare(json.loads(args.sources.read_text()), args.out, start=args.start, end=args.end, dts=args.dts)


if __name__ == "__main__":
    main()
