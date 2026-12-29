"""Download the Prayas eMARC processed data and rebuild the committed household shape summary (#94).

The loads and shapes derived here are MEASURED household data, not model output. The simulator that
consumes them stays SYNTHETIC and is labelled as such everywhere.

Source dataset
--------------
Prayas, Energy Group, 2021, "Processed data", https://doi.org/10.7910/DVN/YJ5SP1, Harvard Dataverse, V1.

- Licence: CC0 1.0 Universal (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/
- Dataverse guestbook ("eMARC guestbook", id 420) requires a name, e-mail, institution, position and a
  short statement of intended use. This script submits ONE guestbook response per file and then follows
  the signed download URL that the API returns. The identity is read from the environment, never from
  this file: set ``DTG_GUESTBOOK_NAME`` (required) and ``DTG_GUESTBOOK_EMAIL`` (optional) before running.
  Institution and position default to the project values and can be overridden with
  ``DTG_GUESTBOOK_INSTITUTION`` / ``DTG_GUESTBOOK_POSITION``.
- Files used:
    * Household-Deployment basic info (14 KB): region and household type per deployment.
    * eMARC load blocks (368 MB): 15-minute average whole-house load per deployment and date.
    * eMARC daily consumption (8.6 MB): in the Dataverse record but not used here and not downloaded.

The 368 MB raw file is written to ``data/raw/`` (gitignored). The committed outputs are small:

- ``data/real_optional/emarc_household_shape.csv``: mean load per cohort x season x 15-minute block,
  with the number of households and household-days behind each mean. Cohorts are whole-house
  (mainline) deployments: Gonda, Kanpur rural, both pooled (``up``), Pune city all/non-AC/AC.
- ``data/real_optional/emarc_pune_ac_night.csv``: daily night-mean load of the Pune-city households
  with air conditioners against the ERA5 night-mean temperature at Pune, for the cooling-threshold
  check. The temperature is reanalysis (Open-Meteo archive, CC BY 4.0), not a household measurement.

Seasons are fixed: summer = March to June, winter = November to February; the remaining months are
excluded. Night = 21:00 to 05:00, evening = 19:00 to 23:00. Every statistic is a plain mean over the
available household-days; no imputation, no gap filling, no missing values.

Usage:
    python scripts/fetch_emarc.py             # use cached raw files if present
    python scripts/fetch_emarc.py --refetch   # download again, then rebuild

The script is deterministic: it sorts and rounds every output and writes nothing that depends on the
wall clock except the access date in the printed summary (not written to the committed files).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATAVERSE = "https://dataverse.harvard.edu"
DATASET_DOI = "doi:10.7910/DVN/YJ5SP1"
DATASET_URL = "https://doi.org/10.7910/DVN/YJ5SP1"
LICENCE = "CC0 1.0 Universal (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/"
CITATION = (
    'Prayas, Energy Group, 2021, "Processed data", https://doi.org/10.7910/DVN/YJ5SP1, Harvard Dataverse, V1'
)

FILES = {
    "households": {"id": 4877313, "name": "emarc_households.tsv", "md5": None},
    "blocks": {"id": 4877314, "name": "emarc_load_blocks.csv", "md5": "0594ae99cc80922b13b6a11c16578efe"},
}
RAW_DIR = ROOT / "data" / "raw"
OUT_DIR = ROOT / "data" / "real_optional"
SHAPE_OUT = OUT_DIR / "emarc_household_shape.csv"
AC_NIGHT_OUT = OUT_DIR / "emarc_pune_ac_night.csv"

# Dataverse guestbook 420 asks who is downloading and why. The identity is deliberately NOT in this
# file: the repository is intended to go public, so a committed personal address would be a permanent
# disclosure. Supply it at run time through the environment (see ``guestbook_response``):
#     DTG_GUESTBOOK_NAME        required, e.g. "A Person"
#     DTG_GUESTBOOK_EMAIL       optional; Dataverse accepts an empty e-mail
#     DTG_GUESTBOOK_INSTITUTION optional, falls back to DEFAULT_INSTITUTION
#     DTG_GUESTBOOK_POSITION    optional, falls back to DEFAULT_POSITION
# An untracked ``.env`` in the repo root is a convenient place to keep these; it is gitignored and this
# script does not read it, so export the variables (``set -a; . ./.env; set +a``) or pass them inline.
GUESTBOOK_QUESTION_ID = 371
DEFAULT_INSTITUTION = "DT Guardian hackathon team (student research prototype)"
DEFAULT_POSITION = "Team member / developer"
GUESTBOOK_PURPOSE = (
    "Non-commercial research validation for the Schneider Yuva Yodha hackathon project "
    "DT Guardian: fit aggregate 15-minute diurnal load shapes and summer/winter uplift "
    "to calibrate a synthetic distribution-transformer neighbourhood model. Only "
    "aggregate statistics are committed to the private repo; no household-level data "
    "is redistributed."
)


def guestbook_response() -> dict:
    """Build the guestbook payload for this run from the environment.

    Raises ``RuntimeError`` naming the missing variables rather than sending an empty or invented
    identity to a third party. Nothing returned here is written to the committed outputs.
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


WEATHER_SITES = {"pune_city": {"latitude": 18.52, "longitude": 73.86}}
WEATHER_START = "2018-01-01"
WEATHER_END = "2019-12-31"
WEATHER_URL = "https://archive-api.open-meteo.com/v1/archive"
TZ = "Asia/Kolkata"

SEASON_MONTHS = {"summer": (3, 4, 5, 6), "winter": (11, 12, 1, 2)}
COHORT_REGIONS = {
    "gonda": ("Gonda",),
    "kanpur_rural": ("Kanpur rural",),
    "up": ("Gonda", "Kanpur rural"),
    "pune_city": ("Pune city",),
    "pune_city_ac": ("Pune city",),
    "pune_city_non_ac": ("Pune city",),
}
NIGHT = list(range(84, 96)) + list(range(0, 20))  # 21:00-05:00
_BROWSER_UA = "Mozilla/5.0 (compatible; dtg-emarc-fetch/1.0; research use)"


def _post_guestbook(file_id: int) -> str:
    """Submit the guestbook response and return Dataverse's signed download URL.

    The API accepts the answer array under ``answers``; a bare ``guestbookId`` is not enough because
    this guestbook has one custom question. urllib sends a browser-like User-Agent because the
    Dataverse front end rejects the default Python client.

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


def download_file(key: str, refetch: bool) -> Path:
    """Return the raw path for ``key``, downloading it through the guestbook if needed."""
    spec = FILES[key]
    path = RAW_DIR / spec["name"]
    if path.is_file() and not refetch and path.stat().st_size > 1024:
        print(f"using cached {path.relative_to(ROOT)}")
        return path
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    signed = _post_guestbook(spec["id"])
    request = urllib.request.Request(signed, headers={"User-Agent": _BROWSER_UA})
    with urllib.request.urlopen(request, timeout=1_800) as response:
        data = response.read()
    path.write_bytes(data)
    digest = hashlib.md5(data).hexdigest()
    expected = spec["md5"]
    if expected is not None and digest != expected:
        raise RuntimeError(f"{spec['name']}: md5 {digest} does not match Dataverse metadata {expected}")
    print(f"downloaded {path.relative_to(ROOT)} ({len(data)} bytes, md5 {digest})")
    return path


def read_households(path: Path) -> pd.DataFrame:
    """Return one row per mainline deployment: deployment, household, region and household type."""
    frame = pd.read_csv(path, sep="\t", dtype=str)
    frame.columns = [column.strip() for column in frame.columns]
    expected = {"deploymentid", "householdid", "Deploymenttype", "Region", "Householdtype"}
    if not expected <= set(frame.columns):
        raise ValueError(f"household file is missing columns {sorted(expected - set(frame.columns))}")
    mainline = frame[frame["Deploymenttype"].str.lower() == "mainline"].copy()
    if mainline.empty:
        raise ValueError("household file has no mainline deployments")
    mainline["householdid"] = mainline["householdid"].str.strip()
    mainline["Region"] = mainline["Region"].str.strip()
    mainline["Householdtype"] = mainline["Householdtype"].str.strip()
    return mainline.drop_duplicates("deploymentid")


def read_blocks(path: Path) -> pd.DataFrame:
    """Read the long block file and return a typed frame on the 15-minute grid.

    The ``date`` column is US-style month/day/year in the source file, so it must be parsed with an
    explicit format rather than inferred.
    """
    frame = pd.read_csv(
        path,
        dtype={"deployment_id": "category", "block": "int16", "date": "string", "Load (kW)": "float32"},
        encoding="utf-8-sig",
    )
    frame.columns = [column.strip() for column in frame.columns]
    frame["date"] = pd.to_datetime(frame["date"], format="%m/%d/%Y", errors="raise")
    if not frame["block"].between(0, 95).all():
        raise ValueError("load blocks outside the 0-95 grid")
    if (frame["Load (kW)"] < 0).any():
        raise ValueError("negative load in the eMARC block file")
    return frame


def _with_metadata(blocks: pd.DataFrame, households: pd.DataFrame) -> pd.DataFrame:
    joined = blocks.merge(
        households[["deploymentid", "householdid", "Region", "Householdtype"]],
        left_on="deployment_id",
        right_on="deploymentid",
        how="inner",
    )
    if joined.empty:
        raise ValueError("no load-block rows match a mainline deployment")
    joined["month"] = joined["date"].dt.month
    joined["season"] = np.select(
        [joined["month"].isin(SEASON_MONTHS["summer"]), joined["month"].isin(SEASON_MONTHS["winter"])],
        ["summer", "winter"],
        default="other",
    )
    return joined


def cohort_masks(frame: pd.DataFrame, cohort: str) -> pd.Series:
    """Return the row mask for a cohort, including the AC / non-AC split for Pune city."""
    regions = COHORT_REGIONS[cohort]
    mask = frame["Region"].isin(regions)
    if cohort == "pune_city_ac":
        mask &= frame["Householdtype"].eq("With Air Conditioners")
    elif cohort == "pune_city_non_ac":
        mask &= ~frame["Householdtype"].eq("With Air Conditioners")
    return mask


def build_shape(frame: pd.DataFrame) -> pd.DataFrame:
    """Return the committed cohort x season x block summary (mean kW per household)."""
    rows: list[pd.DataFrame] = []
    for cohort in COHORT_REGIONS:
        selected = frame[cohort_masks(frame, cohort) & frame["season"].isin(SEASON_MONTHS)]
        if selected.empty:
            raise ValueError(f"cohort {cohort} has no rows")
        counts = selected.groupby("season", observed=True).agg(
            n_households=("householdid", "nunique"),
        )
        day_counts = (
            selected.groupby(["season", "householdid", "date"], observed=True).size().groupby(level=0).size()
        )
        means = selected.groupby(["season", "block"], observed=True)["Load (kW)"].mean()
        for season in SEASON_MONTHS:
            if season not in counts.index:
                continue
            profile = means.loc[season].reindex(range(96))
            if profile.isna().any():
                raise ValueError(f"{cohort}/{season}: missing 15-minute blocks")
            rows.append(
                pd.DataFrame(
                    {
                        "cohort": cohort,
                        "season": season,
                        "block": np.arange(96),
                        "mean_kw": profile.to_numpy(dtype=float),
                        "n_households": int(counts.loc[season, "n_households"]),
                        "n_household_days": int(day_counts.loc[season]),
                    }
                )
            )
    out = pd.concat(rows, ignore_index=True)
    out["mean_kw"] = out["mean_kw"].round(4)
    return out.sort_values(["cohort", "season", "block"]).reset_index(drop=True)


def fetch_temperature(site: str, refetch: bool) -> pd.DataFrame:
    """Return hourly ERA5 temperature for one site over the eMARC load-block period."""
    raw = RAW_DIR / f"openmeteo_{site}_{WEATHER_START}_{WEATHER_END}.csv"
    if raw.is_file() and not refetch:
        text = raw.read_text(encoding="utf-8")
    else:
        params = {
            "latitude": WEATHER_SITES[site]["latitude"],
            "longitude": WEATHER_SITES[site]["longitude"],
            "start_date": WEATHER_START,
            "end_date": WEATHER_END,
            "hourly": "temperature_2m",
            "timezone": TZ,
            "format": "csv",
        }
        url = f"{WEATHER_URL}?{urllib.parse.urlencode(params)}"
        with urllib.request.urlopen(
            urllib.request.Request(url, headers={"User-Agent": _BROWSER_UA}), timeout=120
        ) as response:
            text = response.read().decode("utf-8")
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        raw.write_text(text, encoding="utf-8")
        print(f"downloaded {raw.relative_to(ROOT)}")
    lines = text.splitlines()
    header = next((index for index, line in enumerate(lines) if line.startswith("time,")), None)
    if header is None:
        raise ValueError(f"{site}: temperature response has no 'time,' header")
    frame = pd.read_csv(io.StringIO("\n".join(lines[header:])))
    frame.columns = ["time", "temperature_c"]
    frame["time"] = pd.to_datetime(frame["time"])
    return frame.set_index("time").sort_index()


def night_mean_temperature(temperature: pd.DataFrame) -> pd.Series:
    """Return the 21:00-05:00 mean temperature per local calendar date.

    A "night" belongs to the date on which it starts, so the window runs from 21:00 on day D to
    05:00 on day D+1; incomplete windows are dropped rather than filled.
    """
    nightly = {}
    for day in pd.DatetimeIndex(temperature.index.normalize().unique()):
        window = temperature.loc[
            (temperature.index >= day + pd.Timedelta(hours=21))
            & (temperature.index < day + pd.Timedelta(hours=29)),
            "temperature_c",
        ]
        if len(window) == 8:  # hourly data: 21:00, 22:00, ..., 04:00
            nightly[day] = float(window.mean())
    return pd.Series(nightly, name="night_mean_c").sort_index()


def build_pune_ac_night(frame: pd.DataFrame, temperature: pd.DataFrame) -> pd.DataFrame:
    """Return daily night-mean load of the Pune-city AC cohort with the ERA5 night temperature."""
    selected = frame[(frame["Region"] == "Pune city") & frame["Householdtype"].eq("With Air Conditioners")]
    selected = selected[selected["block"].isin(NIGHT)]
    if selected.empty:
        raise ValueError("no Pune-city AC household night rows")
    daily = (
        selected.groupby(["date", "householdid"], observed=True)["Load (kW)"]
        .mean()
        .groupby(level=0)
        .agg(["mean", "size"])
        .rename(columns={"mean": "night_kw", "size": "n_households"})
        .reset_index()
    )
    daily["date"] = pd.to_datetime(daily["date"])
    nightly = night_mean_temperature(temperature)
    out = daily.merge(nightly, left_on="date", right_index=True, how="inner").dropna()
    out = out.loc[out["n_households"] >= 5].copy()
    out["night_kw"] = out["night_kw"].round(4)
    out["night_mean_c"] = out["night_mean_c"].round(2)
    return out.sort_values("date").reset_index(drop=True)


def write_outputs(shape: pd.DataFrame, pune_ac: pd.DataFrame) -> None:
    """Write both committed summaries with stable formatting (no index, rounded floats)."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    shape.to_csv(SHAPE_OUT, index=False, float_format="%.4f")
    pune_ac.to_csv(AC_NIGHT_OUT, index=False, date_format="%Y-%m-%d", float_format="%.4f")
    for path in (SHAPE_OUT, AC_NIGHT_OUT):
        print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")


def summarise(shape: pd.DataFrame, pune_ac: pd.DataFrame) -> None:
    """Print the headline measured numbers so the run is self-documenting."""
    print(f"\nsource: {CITATION}")
    print(f"licence: {LICENCE}")
    print("households per cohort-season (measured, mainline deployments):")
    for (cohort, season), rows in shape.groupby(["cohort", "season"], sort=True):
        row = rows.iloc[0]
        values = rows["mean_kw"].to_numpy()
        print(
            f"  {cohort:16s} {season:7s} n={row['n_households']:3d} "
            f"hh-days={row['n_household_days']:5d} mean={values.mean():.3f} kW peak={values.max():.3f} kW"
        )
    if not pune_ac.empty:
        print(
            f"Pune-city AC night series: {len(pune_ac)} days, "
            f"{pune_ac['night_mean_c'].min():.1f}-{pune_ac['night_mean_c'].max():.1f} C"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--refetch", action="store_true", help="download even if a cached raw file exists")
    args = parser.parse_args(argv)
    try:
        households = read_households(download_file("households", args.refetch))
        blocks = read_blocks(download_file("blocks", args.refetch))
        frame = _with_metadata(blocks, households)
        shape = build_shape(frame)
        temperature = fetch_temperature("pune_city", args.refetch)
        pune_ac = build_pune_ac_night(frame, temperature)
        write_outputs(shape, pune_ac)
        summarise(shape, pune_ac)
    except (urllib.error.URLError, RuntimeError, OSError, ValueError) as exc:
        print(f"DATA OR NETWORK FAILURE: {exc}", file=sys.stderr)
        print(
            "No synthetic fallback and no partial output is written. Re-run when Dataverse is reachable.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
