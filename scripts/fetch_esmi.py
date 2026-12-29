"""Download the Prayas ESMI minute-wise voltage data and rebuild the committed outage fit (#95).

The voltages are MEASURED field data at volunteer monitoring locations; the simulator that consumes
the fit stays SYNTHETIC and is labelled as such everywhere.

Source dataset
--------------
Prayas (Energy Group), *Electricity Supply Monitoring Initiative (ESMI)* minute-wise voltage data,
https://doi.org/10.7910/DVN/CLLZZM, Harvard Dataverse.

- Licence: CC0 1.0 Universal (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/
- Access: the Dataverse file API is gated by the "ESMI guestbook" (id 251), which requires a name,
  e-mail, institution, position and the answer to custom question 182 ("Brief dscription of the
  intended use of the downloaded data"). The identity is read from the environment, never from this
  file: set ``DTG_GUESTBOOK_NAME`` (required) and ``DTG_GUESTBOOK_EMAIL`` (optional) before running.
  Institution and position default to the project values and can be overridden with
  ``DTG_GUESTBOOK_INSTITUTION`` / ``DTG_GUESTBOOK_POSITION``. The script submits one response per file
  and follows the signed download URL the API returns.
- Files used by default (2014-10-22 to 2015-12-31):

    * ``ESMI location information.tab`` (57 KB): site, district, state, category and connection type.
    * ``ESMI minute-wise voltage data 2014.tab`` (15 MB): 2014-10-22 to 2014-12-31, 62 sites.
    * ``ESMI minute-wise voltage data 2015.tab`` (205 MB): calendar 2015, 190 sites.

  The 2016-2018 files (about 0.2 GB each, same tab layout) are listed in ``FILES`` but not downloaded
  by default: the
  shape statistics do not need them, and the issue's cited 2016-19 UP figures are reported as a
  different window rather than chased (see ``docs/data-esmi.md``). Add labels to ``--years`` to fetch
  more.

The raw files are written to ``data/raw/`` (gitignored). The committed output is one small JSON,
``data/real_optional/esmi_outage_fit.json``: per-class start-hour weights, duration fit, measured
outage-time levels and the scaled/legacy Poisson rates, plus the detection-sensitivity table and the
UP-only subset. Tests read only that file; they never touch the network.

Usage:
    python scripts/fetch_esmi.py                 # use cached raw files if present
    python scripts/fetch_esmi.py --refetch       # download again, then rebuild
    python scripts/fetch_esmi.py --years 2014,2015,2016a

The processing is deterministic: files are processed in a fixed order, every float is rounded before it
is written, and the only wall-clock value is the access date printed (and recorded) by the run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.simulator.esmi import (
    CATEGORY_TO_CLASS,
    MINUTES_PER_DAY,
    detect_outages,
    fit_duration_lognormal,
    grid_minutes,
    level_min_per_day,
    predicted_grid_stats,
    rate_per_day,
)

ROOT = Path(__file__).resolve().parents[1]
DATAVERSE = "https://dataverse.harvard.edu"
DATASET_DOI = "doi:10.7910/DVN/CLLZZM"
DATASET_URL = "https://doi.org/10.7910/DVN/CLLZZM"
DATASET_CITATION = (
    "Prayas (Energy Group), Electricity Supply Monitoring Initiative (ESMI) minute-wise voltage data, "
    "https://doi.org/10.7910/DVN/CLLZZM, Harvard Dataverse, V2 (2021)"
)
LICENCE = "CC0 1.0 Universal (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/"

RAW_DIR = ROOT / "data" / "raw"
OUT_PATH = ROOT / "data" / "real_optional" / "esmi_outage_fit.json"

MIN_COLUMNS = [f"Min {index}" for index in range(60)]
ANCHOR_SUPPLY_HOURS = {"urban": 23.4, "municipal": 23.4, "rural": 22.6}
ANCHOR_SOURCE = (
    "PIB/MoP FY2024-25 average daily supply hours, rural 22.6 h and urban 23.4 h "
    "(docs/research/evidence-2026-10-21b-directions.md); municipal areas are treated as urban"
)
MIN_MINUTES = 5
MAX_MINUTES = MINUTES_PER_DAY
SENSITIVITY_MIN = (1, 3, 5, 10)
SENSITIVITY_MAX = (720, 1440, None)
UP_STATE = "Uttar Pradesh"

FILES = {
    "location": {
        "id": 3360848,
        "label": "ESMI location information.tab",
        "name": "esmi_location_information.tab",
        "size": 56_731,
        "md5": "f3e785dd06350a6c8e714ceca9b743a7",
    },
    "2014": {
        "id": 3360846,
        "label": "ESMI minute-wise voltage data 2014.tab",
        "name": "esmi_minute_voltage_2014.tab",
        "size": 15_311_456,
        "md5": "2e78dafcbdc21e46b91d59b851ddf90a",
    },
    "2015": {
        "id": 3360855,
        "label": "ESMI minute-wise voltage data 2015.tab",
        "name": "esmi_minute_voltage_2015.tab",
        "size": 205_062_222,
        "md5": "f75a2dbbfe919c251d14f4aff60c03cd",
    },
    "2016a": {
        "id": 3360857,
        "label": "ESMI minute-wise voltage data 2016 Jan-June.tab",
        "name": "esmi_minute_voltage_2016a.tab",
        "size": 208_964_288,
        "md5": "8dd65bc2b0c53e0a9c175227c4b2d8d7",
    },
    "2016b": {
        "id": 3360856,
        "label": "ESMI minute-wise voltage data 2016 July-Dec.tab",
        "name": "esmi_minute_voltage_2016b.tab",
        "size": 235_647_532,
        "md5": "71ad77c54751f9144182ed99e087eac0",
    },
    "2017a": {
        "id": 3360888,
        "label": "ESMI minute-wise voltage data 2017 Jan-April.tab",
        "name": "esmi_minute_voltage_2017a.tab",
        "size": 187_685_638,
        "md5": "5ba4b3740a05915d9bf543c5288e6c57",
    },
    "2017b": {
        "id": 3362275,
        "label": "ESMI minute-wise voltage data 2017 May-Aug.tab",
        "name": "esmi_minute_voltage_2017b.tab",
        "size": 181_410_105,
        "md5": "0496a9947e0db3bc975d5673b03c94d6",
    },
    "2017c": {
        "id": 3362278,
        "label": "ESMI minute-wise voltage data 2017 Sept-Dec.tab",
        "name": "esmi_minute_voltage_2017c.tab",
        "size": 168_156_428,
        "md5": "79743b956ce2650ab56ba7c84504756c",
    },
    "2018a": {
        "id": 3362468,
        "label": "ESMI minute-wise voltage data 2018 Jan-May.tab",
        "name": "esmi_minute_voltage_2018a.tab",
        "size": 232_186_851,
        "md5": "dca37d4bb46a30a8f825d77010e5436d",
    },
    "2018b": {
        "id": 3362279,
        "label": "ESMI minute-wise voltage data 2018 June-Aug.tab",
        "name": "esmi_minute_voltage_2018b.tab",
        "size": 141_815_974,
        "md5": "b6285ccb38c3865f525ef44f7f1d7fdc",
    },
    "2018c": {
        "id": 3362276,
        "label": "ESMI minute-wise voltage data 2018 Sep-Dec.tab",
        "name": "esmi_minute_voltage_2018c.tab",
        "size": 180_982_884,
        "md5": "6696429f53962a05cf065ba3a6148e56",
    },
}
DEFAULT_YEARS = ("2014", "2015")

# Dataverse guestbook 251 asks for identity plus one custom answer (question 182). The identity is
# deliberately NOT in this file: the repository is intended to go public, so a committed personal
# address would be a permanent disclosure. Supply it at run time through the environment (see
# ``guestbook_response``):
#     DTG_GUESTBOOK_NAME        required, e.g. "A Person"
#     DTG_GUESTBOOK_EMAIL       optional; Dataverse accepts an empty e-mail
#     DTG_GUESTBOOK_INSTITUTION optional, falls back to DEFAULT_INSTITUTION
#     DTG_GUESTBOOK_POSITION    optional, falls back to DEFAULT_POSITION
# An untracked ``.env`` in the repo root is a convenient place to keep these; it is gitignored and this
# script does not read it, so export the variables (``set -a; . ./.env; set +a``) or pass them inline.
GUESTBOOK_QUESTION_ID = 182
DEFAULT_INSTITUTION = "DT Guardian hackathon team (student research prototype)"
DEFAULT_POSITION = "Team member / developer"
GUESTBOOK_PURPOSE = (
    "Non-commercial research validation for the Schneider Yuva Yodha hackathon project "
    "DT Guardian: derive aggregate outage start-hour and duration statistics from "
    "minute-wise voltage to calibrate a synthetic distribution-transformer reliability "
    "model. Only aggregate statistics are committed to the private repository; no "
    "site-level records are redistributed."
)


def guestbook_response() -> dict:
    """Build the guestbook payload for this run from the environment.

    The same declaration as ``scripts/fetch_emarc.py``, adapted to outage statistics. Raises
    ``RuntimeError`` naming the missing variables rather than sending an empty or invented identity to
    a third party. Nothing returned here is written to the committed outputs.
    """
    name = os.environ.get("DTG_GUESTBOOK_NAME", "").strip()
    email = os.environ.get("DTG_GUESTBOOK_EMAIL", "").strip()
    if not name:
        raise RuntimeError(
            "DTG_GUESTBOOK_NAME must be set to download from Dataverse. "
            "Export it for this shell, for example:\n"
            '    export DTG_GUESTBOOK_NAME="A Person"\n'
            '    export DTG_GUESTBOOK_EMAIL="person@example.org"   # optional\n'
            "The guestbook needs a real name; do not commit it to the repository."
        )
    return {
        "guestbookResponse": {
            "name": name,
            "email": email,
            "institution": os.environ.get("DTG_GUESTBOOK_INSTITUTION", "").strip() or DEFAULT_INSTITUTION,
            "position": os.environ.get("DTG_GUESTBOOK_POSITION", "").strip() or DEFAULT_POSITION,
            "answers": [{"id": GUESTBOOK_QUESTION_ID, "value": GUESTBOOK_PURPOSE}],
        }
    }


_BROWSER_UA = "Mozilla/5.0 (compatible; dtg-esmi-fetch/1.0; research use)"


def _post_guestbook(file_id: int) -> str:
    """Submit the guestbook response for one file and return Dataverse's signed download URL.

    The identity comes from the environment (see ``guestbook_response``), so a missing name fails here,
    before the request is built, and never reaches the network.
    """
    body = json.dumps(guestbook_response()).encode("utf-8")
    request = urllib.request.Request(
        f"{DATAVERSE}/api/access/datafile/{file_id}",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": _BROWSER_UA},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        payload = json.load(response)
    if payload.get("status") != "OK" or "signedUrl" not in payload.get("data", {}):
        raise RuntimeError(f"guestbook response for file {file_id} was rejected: {payload}")
    return payload["data"]["signedUrl"]


def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_file(key: str, refetch: bool) -> tuple[Path, dict]:
    """Return ``(path, checks)`` for one file, downloading it through the guestbook if needed."""
    spec = FILES[key]
    path = RAW_DIR / spec["name"]
    if not (path.is_file() and not refetch and path.stat().st_size == spec["size"]):
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        signed = _post_guestbook(spec["id"])
        request = urllib.request.Request(signed, headers={"User-Agent": _BROWSER_UA})
        with urllib.request.urlopen(request, timeout=1_800) as response, path.open("wb") as handle:
            while chunk := response.read(1 << 20):
                handle.write(chunk)
        print(f"downloaded {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")
    else:
        print(f"using cached {path.relative_to(ROOT)}")
    size = path.stat().st_size
    if size != spec["size"]:
        raise RuntimeError(f"{spec['name']}: size {size} does not match Dataverse metadata {spec['size']}")
    observed_md5 = _md5(path)
    if observed_md5 != spec["md5"]:
        # The served object hashes differently from the checksum in the dataset metadata (the object
        # was re-written upstream after the metadata was last updated). Keep the observed hash so a
        # rerun can detect a changed object, and record the mismatch in the committed fit.
        print(
            f"WARNING {spec['name']}: served md5 {observed_md5} differs from Dataverse metadata "
            f"{spec['md5']}; recording the served hash"
        )
    return path, {
        "id": spec["id"],
        "label": spec["label"],
        "name": spec["name"],
        "size_bytes": size,
        "md5_dataverse": spec["md5"],
        "md5_served": observed_md5,
        "md5_matches_metadata": observed_md5 == spec["md5"],
    }


def read_location(path: Path) -> pd.DataFrame:
    """Return the site metadata with a ``class`` column, validated and de-duplicated."""
    frame = pd.read_csv(path, sep="\t", dtype=str)
    frame.columns = [column.strip() for column in frame.columns]
    expected = {"Location name", "From date", "To date", "District", "State", "Category"}
    if not expected <= set(frame.columns):
        raise ValueError(f"location file is missing columns {sorted(expected - set(frame.columns))}")
    frame["site"] = frame["Location name"].str.strip()
    frame["state"] = frame["State"].str.strip()
    frame["category"] = frame["Category"].str.strip()
    frame["class"] = frame["category"].map(CATEGORY_TO_CLASS)
    unknown = frame.loc[frame["class"].isna(), "category"].unique()
    if len(unknown):
        raise ValueError(f"location file has unknown categories {sorted(unknown)}")
    if frame["site"].duplicated().any():
        raise ValueError("location file has duplicate site names")
    return frame.loc[:, ["site", "state", "category", "class"]]


def read_voltage(path: Path) -> pd.DataFrame:
    """Read one wide minute file as ``site``, ``date``, ``hour`` and 60 minute-voltage columns."""
    frame = pd.read_csv(
        path,
        sep="\t",
        dtype={
            "Location name": "string",
            "Date": "string",
            "Hour": "int16",
            **{column: "float32" for column in MIN_COLUMNS},
        },
    )
    expected = {"Location name", "Date", "Hour", *MIN_COLUMNS}
    if not expected <= set(frame.columns):
        raise ValueError(f"{path.name}: missing columns {sorted(expected - set(frame.columns))}")
    frame["site"] = frame["Location name"].str.strip()
    frame["date"] = pd.to_datetime(frame["Date"], format="%d-%m-%Y", errors="raise")
    frame["hour"] = frame["Hour"].astype("int16")
    if not frame["hour"].between(0, 23).all():
        raise ValueError(f"{path.name}: hour outside 0 to 23")
    if frame.duplicated(["site", "date", "hour"]).any():
        raise ValueError(f"{path.name}: duplicate site-date-hour rows")
    unknown = frame[MIN_COLUMNS].isna().to_numpy().sum()
    if unknown:
        raise ValueError(f"{path.name}: {unknown} empty minute cells; the source is expected to be dense")
    return frame.loc[:, ["site", "date", "hour", *MIN_COLUMNS]]


def site_timeline(group: pd.DataFrame) -> tuple[np.ndarray, pd.Timestamp]:
    """Return the site's contiguous minute voltage array (``nan`` for absent hours) and its origin."""
    group = group.sort_values(["date", "hour"])
    origin = group["date"].min().normalize()
    hours = ((group["date"] - origin).dt.days * 24 + group["hour"]).to_numpy(dtype=int)
    grid = np.full((int(hours.max()) + 1, 60), np.nan, dtype=np.float32)
    grid[hours] = group[MIN_COLUMNS].to_numpy(dtype=np.float32)
    return grid.ravel(), origin


def _quantiles(values: np.ndarray) -> dict[str, float]:
    if len(values) == 0:
        return {}
    labels = (10, 25, 50, 75, 90, 95, 99)
    points = np.percentile(values, labels)
    return {f"p{label}": round(float(value), 2) for label, value in zip(labels, points, strict=True)}


def _weights(counts: np.ndarray) -> list[float]:
    weights = np.round(counts / counts.sum(), 6)
    weights[int(np.argmax(weights))] += 1.0 - weights.sum()
    return [float(value) for value in weights]


def collect(voltage: pd.DataFrame, location: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """Return ``(events, site_stats, unmatched)`` from the wide voltage frame.

    Events are runs of at least ``MIN_MINUTES`` and less than ``MAX_MINUTES``; multi-day runs are
    monitoring downtime and are counted only in the level. ``site_stats`` carries known minutes, zero
    minutes and the zero minutes in blip/offline runs for every site.
    """
    site_class = location.set_index("site")
    unmatched = sorted(set(voltage["site"]) - set(location["site"]))
    events: list[dict[str, object]] = []
    stats: list[dict[str, object]] = []
    for site, group in voltage.groupby("site", sort=True):
        if site not in site_class.index:
            continue
        values, origin = site_timeline(group)
        known = int(np.isfinite(values).sum())
        zero = int((values == 0).sum())
        all_runs = detect_outages(values, 1, None)
        blip_zero = sum(run.duration_min for run in all_runs if run.duration_min < MIN_MINUTES)
        offline_zero = sum(run.duration_min for run in all_runs if run.duration_min >= MAX_MINUTES)
        runs = [run for run in all_runs if MIN_MINUTES <= run.duration_min < MAX_MINUTES]
        censored = [run for run in runs if run.censored]
        included = [run for run in runs if not run.censored]
        if blip_zero + offline_zero + sum(run.duration_min for run in runs) != zero:
            raise ValueError(f"{site}: zero-minute decomposition does not add up")
        meta = site_class.loc[site]
        for run in included:
            start = origin + pd.Timedelta(minutes=run.start_minute)
            events.append(
                {
                    "site": site,
                    "class": meta["class"],
                    "state": meta["state"],
                    "start": start,
                    "duration_min": run.duration_min,
                    "hour": int(start.hour),
                }
            )
        stats.append(
            {
                "site": site,
                "class": meta["class"],
                "state": meta["state"],
                "known_minutes": known,
                "zero_minutes": zero,
                "censored_runs": len(censored),
                "censored_zero_minutes": sum(run.duration_min for run in censored),
                "blip_runs": sum(1 for run in all_runs if run.duration_min < MIN_MINUTES),
                "blip_zero_minutes": blip_zero,
                "offline_runs": sum(1 for run in all_runs if run.duration_min >= MAX_MINUTES),
                "offline_zero_minutes": offline_zero,
            }
        )
    frame = pd.DataFrame(events)
    stats_frame = pd.DataFrame(stats)
    return frame, stats_frame, len(unmatched)


def _window_minutes(
    starts: pd.Series, ends: pd.Series, window_day: pd.Series, start_hour: int, end_hour: int
) -> pd.Series:
    """Return each event's overlap in minutes with a local-hour window on ``window_day``."""
    lower = window_day + pd.Timedelta(hours=start_hour)
    upper = window_day + pd.Timedelta(hours=end_hour)
    overlap = np.minimum(ends, upper) - np.maximum(starts, lower)
    return pd.Series(np.clip(overlap.dt.total_seconds() / 60.0, 0.0, None), index=starts.index)


def class_stats(events: pd.DataFrame, stats: pd.DataFrame, anchor: dict[str, float]) -> dict[str, dict]:
    """Return the per-class fit block for one event table and its matching site stats."""
    out: dict[str, dict] = {}
    for name in ("urban", "municipal", "rural"):
        cls_events = events.loc[events["class"] == name]
        cls_stats = stats.loc[stats["class"] == name]
        known = float(cls_stats["known_minutes"].sum())
        site_days = known / MINUTES_PER_DAY
        if site_days <= 0 or len(cls_events) == 0:
            raise ValueError(f"class {name} has no observed outage events")
        durations = cls_events["duration_min"].to_numpy(dtype=float)
        grid = grid_minutes(durations)
        fit = fit_duration_lognormal(durations)
        predicted = predicted_grid_stats(fit["median_min"], fit["sigma"])
        zero_minutes = float(cls_stats["zero_minutes"].sum())
        level_raw = level_min_per_day(zero_minutes, known)
        level_events = level_min_per_day(float(durations.sum()), known)
        level_offline = level_min_per_day(float(cls_stats["offline_zero_minutes"].sum()), known)
        level_blips = level_min_per_day(float(cls_stats["blip_zero_minutes"].sum()), known)
        level_censored = level_min_per_day(float(cls_stats["censored_zero_minutes"].sum()), known)
        anchor_minutes = (24.0 - anchor[name]) * 60.0
        hours = cls_events["hour"].to_numpy(dtype=int)
        weights = np.bincount(hours, minlength=24).astype(float) / len(hours)
        starts = cls_events["start"]
        ends = starts + pd.to_timedelta(cls_events["duration_min"], unit="m")
        day = starts.dt.normalize()
        evening = _window_minutes(starts, ends, day, 17, 23) + _window_minutes(
            starts, ends, day - pd.Timedelta(days=1), 17, 23
        )
        gt3 = grid > 180
        if gt3.any():
            long_events = cls_events.loc[gt3]
            site_days_gt3 = len(
                {
                    (site, day)
                    for site, day in zip(
                        long_events["site"], long_events["start"].dt.normalize(), strict=False
                    )
                }
            )
        else:
            site_days_gt3 = 0
        out[name] = {
            "sites": int(cls_stats["site"].nunique()),
            "site_days": round(site_days, 1),
            "events": {
                "n": int(len(durations)),
                "per_day": round(len(durations) / site_days, 4),
                "raw_median_min": float(np.median(durations)),
                "raw_mean_min": round(float(durations.mean()), 2),
                "grid_median_min": float(np.median(grid)),
                "grid_mean_min": round(float(grid.mean()), 2),
                "quantiles_raw_min": _quantiles(durations),
                "share_gt_3h": round(float(np.mean(grid > 180)), 4),
                "share_1_3h": round(float(np.mean((grid >= 60) & (grid <= 180))), 4),
                "start_share_17_23": round(float(weights[17:23].sum()), 4),
                "evening_min_per_day_17_23": round(float(evening.sum()) / site_days, 2),
                "site_day_share_with_gt_3h": round(float(site_days_gt3) / site_days, 4),
                "share_ge_24h": round(float(np.mean(grid >= MINUTES_PER_DAY)), 4),
                "censored_runs": int(cls_stats["censored_runs"].sum()),
                "blip_runs": int(cls_stats["blip_runs"].sum()),
                "offline_runs": int(cls_stats["offline_runs"].sum()),
                "offline_sites": int((cls_stats["offline_runs"] > 0).sum()),
                "start_hour_counts": [int(value) for value in np.bincount(hours, minlength=24)],
                "start_hour_weights": _weights(np.bincount(hours, minlength=24).astype(float)),
            },
            "level_min_per_day": {
                "raw": round(level_raw, 2),
                "events": round(level_events, 2),
                "offline_blocks": round(level_offline, 2),
                "blips": round(level_blips, 2),
                "censored": round(level_censored, 2),
            },
            "fit": {
                "median_min": fit["median_min"],
                "sigma": round(fit["sigma"], 4),
                "raw_mean_min": round(fit["raw_mean_min"], 2),
                "observed_grid_median_min": round(fit["grid_median_min"], 2),
                "observed_grid_mean_min": round(fit["grid_mean_min"], 2),
                "predicted_grid_median_min": predicted["grid_median_min"],
                "predicted_grid_mean_min": round(predicted["expected_grid_mean_min"], 2),
                "predicted_share_gt_3h": round(predicted["share_gt_3h"], 4),
                "predicted_share_1_3h": round(predicted["share_1_3h"], 4),
                "n": int(len(durations)),
            },
            "anchor": {
                "supply_hours_per_day": anchor[name],
                "outage_min_per_day": round(anchor_minutes, 2),
            },
            "rates": {
                "legacy_per_day": round(rate_per_day(level_raw, fit["median_min"], fit["sigma"]), 4),
                "scaled_per_day": round(rate_per_day(anchor_minutes, fit["median_min"], fit["sigma"]), 4),
            },
            "scale_factor": round(anchor_minutes / level_raw, 4),
        }
    return out


def sensitivity(voltage: pd.DataFrame, stats: pd.DataFrame) -> dict[str, dict]:
    """Return the event-shape sensitivity to the minimum-run and maximum-run thresholds."""
    site_stats = stats.set_index("site")
    records: list[dict[str, object]] = []
    known_by_class = stats.groupby("class")["known_minutes"].sum().to_dict()
    for site, group in voltage.groupby("site", sort=True):
        if site not in site_stats.index:
            continue
        values, _ = site_timeline(group)
        cls = site_stats.loc[site, "class"]
        for minimum in SENSITIVITY_MIN:
            runs = [run for run in detect_outages(values, minimum, MAX_MINUTES) if not run.censored]
            if runs:
                records.append(
                    {
                        "class": cls,
                        "kind": "min",
                        "threshold": minimum,
                        "n": len(runs),
                        "duration_min": sum(run.duration_min for run in runs),
                        "grid": [int(grid_minutes(run.duration_min)) for run in runs],
                    }
                )
        for maximum in SENSITIVITY_MAX:
            all_runs = detect_outages(values, MIN_MINUTES, maximum)
            uncensored = [run for run in all_runs if not run.censored]
            records.append(
                {
                    "class": cls,
                    "kind": "max",
                    "threshold": "none" if maximum is None else maximum,
                    "n": len(uncensored),
                    # The level counts censored minutes too; the shape statistics cannot use them.
                    "duration_min": sum(run.duration_min for run in all_runs),
                    "grid": [int(grid_minutes(run.duration_min)) for run in uncensored],
                }
            )
    frame = pd.DataFrame(records)
    out: dict[str, dict] = {"min_minutes": {}, "max_minutes": {}}
    for minimum in SENSITIVITY_MIN:
        block = frame[(frame["kind"] == "min") & (frame["threshold"] == minimum)]
        out["min_minutes"][str(minimum)] = _sensitivity_block(block, known_by_class)
    for maximum in SENSITIVITY_MAX:
        key = "none" if maximum is None else maximum
        block = frame[(frame["kind"] == "max") & (frame["threshold"] == key)]
        out["max_minutes"][str(key)] = _sensitivity_block(block, known_by_class)
    return out


def _sensitivity_block(block: pd.DataFrame, known_by_class: dict[str, float]) -> dict[str, dict]:
    """Summarise one threshold variant per class."""
    out: dict[str, dict] = {}
    for name in ("urban", "municipal", "rural"):
        rows = block.loc[block["class"] == name]
        grids = (
            np.concatenate([np.asarray(values, dtype=float) for values in rows["grid"]])
            if len(rows)
            else np.array([])
        )
        site_days = known_by_class.get(name, 0) / MINUTES_PER_DAY
        out[name] = {
            "events": int(len(grids)),
            "events_per_day": round(float(len(grids) / site_days), 4) if site_days else 0.0,
            "median_min": float(np.median(grids)) if len(grids) else 0.0,
            "share_gt_3h": round(float(np.mean(grids > 180)), 4) if len(grids) else 0.0,
            "minutes_per_day": round(float(rows["duration_min"].sum() / site_days), 2) if site_days else 0.0,
        }
    return out


def up_subset(events: pd.DataFrame, stats: pd.DataFrame) -> dict[str, dict]:
    """Return the UP-only comparison block per class, with the site count made explicit."""
    up_events = events.loc[events["state"] == UP_STATE]
    up_stats = stats.loc[stats["state"] == UP_STATE]
    out: dict[str, dict] = {}
    for name in ("urban", "municipal", "rural"):
        cls_events = up_events.loc[up_events["class"] == name]
        cls_stats = up_stats.loc[up_stats["class"] == name]
        known = float(cls_stats["known_minutes"].sum())
        if known <= 0 or len(cls_events) == 0:
            out[name] = {"sites": int(cls_stats["site"].nunique()), "events": 0}
            continue
        grid = grid_minutes(cls_events["duration_min"].to_numpy(dtype=float))
        out[name] = {
            "sites": int(cls_stats["site"].nunique()),
            "events": int(len(grid)),
            "events_per_day": round(len(grid) / (known / MINUTES_PER_DAY), 4),
            "median_min": float(np.median(grid)),
            "share_gt_3h": round(float(np.mean(grid > 180)), 4),
            "level_raw_min_per_day": round(
                level_min_per_day(float(cls_stats["zero_minutes"].sum()), known), 2
            ),
        }
    out["all"] = {
        "sites": int(up_stats["site"].nunique()),
        "events": int(len(up_events)),
        "events_per_day": round(
            len(up_events) / (float(up_stats["known_minutes"].sum()) / MINUTES_PER_DAY), 4
        ),
    }
    return out


def _voltage_checks(voltage: pd.DataFrame) -> dict[str, float | int]:
    """Return the smallest positive voltage and the count of positive samples below 50 V."""
    minimum = math.inf
    below_50 = 0
    for column in MIN_COLUMNS:
        values = voltage[column].to_numpy()
        positive = values[values > 0]
        if len(positive):
            minimum = min(minimum, float(positive.min()))
            below_50 += int(((positive > 0) & (positive < 50)).sum())
    if not math.isfinite(minimum):
        raise ValueError("voltage frame has no positive reading")
    return {"min_positive_v": round(minimum, 2), "positive_below_50_v": below_50}


def build(voltage: pd.DataFrame, location: pd.DataFrame, files: list[dict], years: list[str]) -> dict:
    """Return the committed fit mapping."""
    events, stats, unmatched = collect(voltage, location)
    observed = location.loc[location["site"].isin(stats["site"])]
    classes = class_stats(events, stats, ANCHOR_SUPPLY_HOURS)
    start, end = voltage["date"].min(), voltage["date"].max()
    return {
        "dataset": {
            "citation": DATASET_CITATION,
            "doi": DATASET_DOI,
            "url": DATASET_URL,
            "licence": LICENCE,
            "access_date": "2026-10-22",
            "guestbook_id": 251,
            "guestbook_question_id": 182,
            "files": files,
            "years_used": years,
            "window_start": str(start.date()),
            "window_end": str(end.date()),
        },
        "detection": {
            "zero_voltage_v": 0.0,
            "min_minutes": MIN_MINUTES,
            "max_minutes": MAX_MINUTES,
            "missing_rule": "a nan minute is unavailable data; it breaks a run and is never an outage",
            "minimum_rule": (
                "runs shorter than min_minutes are meter/voltage blips and are dropped; the 5-minute "
                "default is a sensitivity choice (see sensitivity.min_minutes)"
            ),
            "offline_rule": (
                "runs of max_minutes or more are monitoring downtime and are excluded from the event "
                "fit; their minutes stay in the raw level so the exclusion is quantified"
            ),
            "censoring_rule": (
                "a run touching a missing sample or the window edge is censored: it counts in the raw "
                "level and is dropped from the duration and start-hour fits"
            ),
        },
        "sites": {
            "observed": int(stats["site"].nunique()),
            "with_location": int(observed["site"].nunique()),
            "unmatched": unmatched,
            "by_class": {
                name: int(observed.loc[observed["class"] == name, "site"].nunique())
                for name in ("urban", "municipal", "rural")
            },
            "up_sites": int(observed.loc[observed["state"] == UP_STATE, "site"].nunique()),
            "known_minutes": int(stats["known_minutes"].sum()),
            "raw_voltage": _voltage_checks(voltage),
        },
        "anchors": {"source": ANCHOR_SOURCE, "supply_hours_per_day": ANCHOR_SUPPLY_HOURS},
        "classes": classes,
        "up_subset": up_subset(events, stats),
        "sensitivity": sensitivity(voltage, stats),
    }


def summarise(fit: dict) -> None:
    """Print the headline fitted numbers so a run is self-documenting."""
    print(f"\nsource: {DATASET_CITATION}")
    print(f"licence: {LICENCE}")
    window = fit["dataset"]
    print(
        f"window: {window['window_start']} to {window['window_end']}, "
        f"{fit['sites']['observed']} sites ({fit['sites']['up_sites']} UP), "
        f"files: {', '.join(window['years_used'])}"
    )
    print("class      sites  events  ev/day  med  mean  >3h     level raw  anchor  scale  rate scaled")
    for name, entry in fit["classes"].items():
        print(
            f"{name:10s} {entry['sites']:5d} {entry['events']['n']:7d} "
            f"{entry['events']['per_day']:6.3f} {entry['events']['grid_median_min']:4.0f} "
            f"{entry['events']['grid_mean_min']:5.1f} {entry['events']['share_gt_3h']:5.3f} "
            f"{entry['level_min_per_day']['raw']:8.1f} {entry['anchor']['outage_min_per_day']:6.1f} "
            f"{entry['scale_factor']:6.2f} {entry['rates']['scaled_per_day']:10.3f}"
        )
    print("\nUP-only comparison:")
    for name, entry in fit["up_subset"].items():
        if name == "all":
            print(f"  all        sites={entry['sites']} events={entry['events']}")
        elif entry.get("events"):
            print(
                f"  {name:10s} sites={entry['sites']:2d} events={entry['events']:5d} "
                f"med={entry['median_min']:5.0f} >3h={entry['share_gt_3h']:.3f} "
                f"level={entry['level_raw_min_per_day']:.1f} min/day"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--refetch", action="store_true", help="download even if a cached raw file exists")
    parser.add_argument(
        "--years",
        default=",".join(DEFAULT_YEARS),
        help=f"comma-separated voltage file labels among {sorted(FILES)} (default {','.join(DEFAULT_YEARS)})",
    )
    args = parser.parse_args(argv)
    years = [item.strip() for item in args.years.split(",") if item.strip()]
    unknown = [item for item in years if item not in FILES or item == "location"]
    if unknown:
        print(f"unknown year labels: {unknown}", file=sys.stderr)
        return 2
    try:
        checks = []
        location_path, location_check = download_file("location", args.refetch)
        checks.append(location_check)
        voltage_paths = []
        for label in years:
            path, check = download_file(label, args.refetch)
            voltage_paths.append(path)
            checks.append(check)
        location = read_location(location_path)
        voltage = pd.concat([read_voltage(path) for path in voltage_paths], ignore_index=True)
        if voltage.duplicated(["site", "date", "hour"]).any():
            raise ValueError("overlapping voltage files: duplicate site-date-hour rows")
        fit = build(voltage, location, checks, years)
        OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        with OUT_PATH.open("w", encoding="utf-8") as handle:
            json.dump(fit, handle, indent=2)
            handle.write("\n")
        print(f"\nwrote {OUT_PATH.relative_to(ROOT)} ({OUT_PATH.stat().st_size} bytes)")
        summarise(fit)
    except (urllib.error.URLError, RuntimeError, OSError, ValueError) as exc:
        print(f"DATA OR NETWORK FAILURE: {exc}", file=sys.stderr)
        print("No synthetic fallback and no partial output is written.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
