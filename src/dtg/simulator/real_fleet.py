"""Pinned London household load shapes, separate from the synthetic overlays.

Raw Arrow/CSV are read only as data. Preparation belongs on Kaggle; tests use tiny frames.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.config import repo_root, value
from dtg.schema import TZ

LABEL = "London load shape × Lucknow climate"
FEEDERS = ("F1", "F2", "F3")


def sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_arrow_households(paths, start, end) -> pd.DataFrame:
    """Read only the declared half-hour window from Arrow IPC household series.

    No remote dataset loader, scripts or pickle. Missing/out-of-window rows remain NaN;
    selection below rejects them rather than inventing consumption.
    """
    try:
        import pyarrow as pa
        import pyarrow.ipc as ipc
    except ImportError as exc:
        raise RuntimeError("fleet preparation requires the pinned pyarrow extra on Kaggle") from exc

    index = pd.date_range(start, end, freq="30min", inclusive="left")
    if index.tz is not None or len(index) == 0:
        raise ValueError("source window must be a nonempty naive source-clock interval")
    households = {}
    for path in paths:
        with pa.memory_map(str(path), "r") as stream:
            for batch in ipc.open_stream(stream):
                for row in range(batch.num_rows):
                    item = str(batch.column("item_id")[row].as_py())
                    if item in households:
                        raise ValueError(f"duplicate household series {item}")
                    freq = str(batch.column("freq")[row].as_py())
                    if freq.endswith("T") and freq[:-1].isdigit():
                        freq = freq[:-1] + "min"  # legacy pandas half-hour alias, same duration
                    if pd.tseries.frequencies.to_offset(freq) != pd.tseries.frequencies.to_offset("30min"):
                        raise ValueError(f"{item}: expected half-hour energy, got frequency {freq!r}")
                    first = pd.Timestamp(batch.column("start")[row].as_py())
                    if first.tzinfo is not None:
                        first = first.tz_convert("UTC").tz_localize(None)
                    target = batch.column("target")[row].values.to_numpy(zero_copy_only=False)
                    positions = (index - first) / pd.Timedelta(minutes=30)
                    if not np.equal(positions, np.floor(positions)).all():
                        raise ValueError(f"{item}: start does not align to the half-hour grid")
                    pos = np.asarray(positions, dtype=np.int64)
                    valid = (pos >= 0) & (pos < len(target))
                    window = np.full(len(index), np.nan)
                    window[valid] = target[pos[valid]]
                    households[item] = window
    if not households:
        raise ValueError("no household series in the declared Arrow shards")
    return pd.DataFrame(households, index=index)


def build_profiles(half_hour_kwh: pd.DataFrame, *, households_per_dt=340, dts=3, seed=20261207):
    """Disjoint seeded complete-case cohorts; kWh/half-hour ×2, held for two quarters.

    The small-cohort argument supports tiny regression fixtures. Production CLI fixes N=340.
    No peak matching, interpolation or rescaling is performed.
    """
    index = half_hour_kwh.index
    if len(index) < 1 or index.tz is not None or index.has_duplicates or not index.is_monotonic_increasing:
        raise ValueError("source index must be nonempty, naive, sorted and unique")
    if len(index) > 1 and not ((index[1:] - index[:-1]) == pd.Timedelta(minutes=30)).all():
        raise ValueError("source index must be a complete half-hour grid")
    if half_hour_kwh.columns.has_duplicates:
        raise ValueError("household identifiers must be unique")
    if households_per_dt < 1 or dts < 1:
        raise ValueError("positive cohort sizes required")
    values = half_hour_kwh.to_numpy(dtype=float)
    complete = np.isfinite(values).all(axis=0) & (values >= 0).all(axis=0)
    eligible = sorted(str(x) for x in half_hour_kwh.columns[complete])
    needed = households_per_dt * dts
    if len(eligible) < needed:
        raise ValueError(f"only {len(eligible)} complete households; need {needed} disjoint households")
    chosen = np.random.default_rng(seed).permutation(eligible)[:needed]
    quarter_index = pd.date_range(index[0], periods=len(index) * 2, freq="15min")
    columns, cohorts = {}, {}
    for dt in range(dts):
        member = f"dt{dt}"
        ids = [str(x) for x in chosen[dt * households_per_dt : (dt + 1) * households_per_dt]]
        cohorts[member] = ids
        for feeder, ids_ in zip(FEEDERS, (ids[i::3] for i in range(3)), strict=True):
            power = half_hour_kwh[ids_].sum(axis=1).to_numpy(dtype=float) * 2
            columns[f"{member}_{feeder}"] = np.repeat(power, 2)
    manifest = {
        "label": LABEL,
        "synthetic_base": False,
        "source_region": "London, UK",
        "households_per_dt": households_per_dt,
        "dts": dts,
        "seed": seed,
        "eligible_households": len(eligible),
        "rejected_households": len(complete) - len(eligible),
        "missing_data_rule": (
            "reject a household if any declared-window value is missing, nonfinite or negative"
        ),
        "rescaling": False,
        "input_unit": "kWh per half-hour",
        "output_unit": "kW",
        "conversion": "multiply by 2; hold each value for two 15-minute steps",
        "source_start": str(index[0]),
        "source_end_exclusive": str(index[-1] + pd.Timedelta(minutes=30)),
        "source_year": int(index[0].year),
        "source_clock": "as-labelled London/GMT clock; no DST shift inferred",
        "timestamp_convention": "as-labelled slot start; original interval-boundary convention UNVERIFIED",
        "calendar_mapping": (
            "same month/day/clock reinterpreted in Asia/Kolkata; "
            "source weekday-pattern retained, no timezone shift"
        ),
        "cohorts": cohorts,
    }
    return pd.DataFrame(columns, index=quarter_index), manifest


def write_profiles(profiles: pd.DataFrame, manifest: dict, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = profiles.to_csv(index_label="source_time", float_format="%.10g").encode()
    path.write_bytes(gzip.compress(data, mtime=0))
    manifest = {**manifest, "profile_sha256": sha256(path)}
    Path(str(path) + ".manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def load_profile(index: pd.DatetimeIndex, cfg):
    """Read an audited aggregate and map its source clock onto Lucknow scenario dates."""
    raw_path = os.environ.get("DTG_FLEET_PROFILES") or str(value(cfg, "loads.real_fleet_profiles"))
    path = Path(raw_path)
    path = path if path.is_absolute() else repo_root() / path
    manifest_path = Path(str(path) + ".manifest.json")
    if not path.exists() or not manifest_path.exists():
        raise ValueError("real_fleet needs prepared profiles and their SHA-256 manifest; prepare on Kaggle")
    manifest = json.loads(manifest_path.read_text())
    if sha256(path) != manifest["profile_sha256"] or manifest.get("rescaling") is not False:
        raise ValueError("fleet profile hash mismatch or rescaled profile")
    cohorts = manifest["cohorts"]
    all_ids = [item for ids in cohorts.values() for item in ids]
    if len(all_ids) != len(set(all_ids)) or any(
        len(ids) != manifest["households_per_dt"] for ids in cohorts.values()
    ):
        raise ValueError("fleet cohorts must be disjoint with the declared household count")
    frame = pd.read_csv(path, index_col=0, parse_dates=True)
    if frame.index.has_duplicates:
        raise ValueError("duplicate source profile timestamps")
    member = str(value(cfg, "loads.real_fleet_member"))
    if member not in cohorts:
        raise ValueError(f"unknown fleet member {member!r}")
    source_year = int(manifest["source_year"])
    local = index.tz_convert(TZ)
    try:
        source = pd.DatetimeIndex([pd.Timestamp(f"{source_year}-{t:%m-%d %H:%M}") for t in local])
    except ValueError as exc:
        raise ValueError("scenario date cannot be mapped to the declared source year") from exc
    names = [f"{member}_{feeder}" for feeder in FEEDERS]
    selected = frame.reindex(source)[names]
    if not np.isfinite(selected.to_numpy()).all() or (selected.to_numpy() < 0).any():
        raise ValueError(
            "fleet profiles do not completely cover the scenario; no filling or rescaling allowed"
        )
    selected.index = index
    selected.columns = list(FEEDERS)
    return selected, {**manifest, "member": member, "profile_path": str(path)}


def session_summary(frame: pd.DataFrame) -> dict:
    """Descriptive delivered-energy/dwell/UTC-arrival summaries; no calibration or selection on outcomes."""
    required = {"session_start", "session_end", "energy_kwh", "peak_power_kw"}
    if not required <= set(frame):
        raise ValueError(f"session data missing columns: {sorted(required - set(frame))}")
    start = pd.to_datetime(frame.session_start, utc=True, errors="coerce")
    end = pd.to_datetime(frame.session_end, utc=True, errors="coerce")
    energy = pd.to_numeric(frame.energy_kwh, errors="coerce")
    peak = pd.to_numeric(frame.peak_power_kw, errors="coerce")
    dwell = (end - start).dt.total_seconds() / 3600
    valid = (
        start.notna()
        & end.notna()
        & np.isfinite(energy)
        & np.isfinite(peak)
        & (dwell > 0)
        & (energy >= 0)
        & (peak >= 0)
    )
    if "session_error" in frame:
        good = frame.session_error.fillna("").astype(str).str.lower().isin(["", "0", "0.0", "false", "none"])
        valid &= good

    def quantiles(series):
        return {str(q): (None if series.empty else float(series.quantile(q))) for q in (0.1, 0.5, 0.9)}

    return {
        "rows": len(frame),
        "valid_sessions": int(valid.sum()),
        "rejected_sessions": int((~valid).sum()),
        "energy_kwh": quantiles(energy[valid]),
        "dwell_h": quantiles(dwell[valid]),
        "peak_power_kw": quantiles(peak[valid]),
        "arrival_hour_utc": quantiles(start[valid].dt.hour + start[valid].dt.minute / 60),
        "energy_above_peak_times_dwell_count": int((energy[valid] > peak[valid] * dwell[valid] + 1e-6).sum()),
    }
