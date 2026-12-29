"""Download hourly historical weather for Lucknow from the Open-Meteo archive API.

Usage:
    python scripts/fetch_weather.py             # use cached raw files, rebuild the processed file
    python scripts/fetch_weather.py --refetch   # download again, then rebuild

Writes:
    data/raw/openmeteo_lucknow_<year>.csv   verbatim API response, 1 Apr to 30 Jun (gitignored)
    data/weather/lucknow_summer.csv         both years, hourly, Asia/Kolkata (committed, about 160 KB)

Source: Open-Meteo historical weather API (ERA5 reanalysis, grid cell about 26.82 N, 80.93 E).
Open-Meteo data is CC BY 4.0; the free API is for non-commercial use. See docs/PROVENANCE.md.
Standard library and pandas only.
"""

import argparse
import io
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
API_URL = "https://archive-api.open-meteo.com/v1/archive"
LAT, LON = 26.85, 80.95
TZ = "Asia/Kolkata"
IST_OFFSET = "+05:30"  # India has no DST, so the offset is fixed
YEARS = (2024, 2025)
HOURLY = ("temperature_2m", "shortwave_radiation", "cloud_cover")
EXPECTED_ROWS_PER_YEAR = 91 * 24  # 1 Apr to 30 Jun, hourly
RAW_DIR = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "weather" / "lucknow_summer.csv"
COLUMNS = ["timestamp", "temperature_c", "shortwave_wm2", "cloud_cover_pct"]


def request_url(year: int) -> str:
    params = {
        "latitude": LAT,
        "longitude": LON,
        "start_date": f"{year}-04-01",
        "end_date": f"{year}-06-30",
        "hourly": ",".join(HOURLY),
        "timezone": TZ,
        "format": "csv",
    }
    return f"{API_URL}?{urllib.parse.urlencode(params)}"


def download(year: int, retries: int = 3) -> str:
    """Return the API's CSV response for one year, retrying transient network errors."""
    url = request_url(year)
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            time.sleep(2 * attempt)
    raise RuntimeError(f"download for {year} failed after {retries} attempts: {last_error}")


def parse_response(text: str, year: int) -> pd.DataFrame:
    """Parse one year of the API CSV (metadata block, then a ``time,...`` header) into an hourly frame."""
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith("time,")]
    if not starts:
        raise ValueError(f"{year}: response has no 'time,' header; first line: {lines[:1]!r}")
    table = pd.read_csv(io.StringIO("\n".join(lines[starts[0] :])))
    if table.shape[1] != len(HOURLY) + 1:
        raise ValueError(f"{year}: expected {len(HOURLY) + 1} columns, got {table.shape[1]}")
    table.columns = ["time", "temperature_c", "shortwave_wm2", "cloud_cover_pct"]
    if len(table) != EXPECTED_ROWS_PER_YEAR:
        raise ValueError(f"{year}: expected {EXPECTED_ROWS_PER_YEAR} hourly rows, got {len(table)}")
    local = pd.to_datetime(table["time"])  # the API returns local wall-clock time in Asia/Kolkata
    table.index = pd.DatetimeIndex(local.dt.tz_localize(TZ), name="timestamp")
    return table.drop(columns="time")


def load_year(year: int, refetch: bool) -> pd.DataFrame:
    raw_path = RAW_DIR / f"openmeteo_lucknow_{year}.csv"
    if refetch or not raw_path.is_file():
        text = download(year)
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(text, encoding="utf-8")
        print(f"downloaded {year}: {raw_path.relative_to(ROOT)}")
    else:
        text = raw_path.read_text(encoding="utf-8")
        print(f"using cached {year}: {raw_path.relative_to(ROOT)}")
    return parse_response(text, year)


def write_processed(frame: pd.DataFrame) -> None:
    out = frame.copy()
    out["temperature_c"] = out["temperature_c"].round(1)
    out["shortwave_wm2"] = out["shortwave_wm2"].round(1)
    out["cloud_cover_pct"] = out["cloud_cover_pct"].round(0).astype(int)
    out.insert(0, "timestamp", out.index.strftime("%Y-%m-%dT%H:%M") + IST_OFFSET)
    PROCESSED.parent.mkdir(parents=True, exist_ok=True)
    out[COLUMNS].to_csv(PROCESSED, index=False)


def summarise(frame: pd.DataFrame) -> None:
    daily_max = frame["temperature_c"].groupby(frame.index.normalize()).max()
    for year in YEARS:
        days = daily_max[daily_max.index.year == year]
        hot = (days >= 43).sum()
        very_hot = (days >= 45).sum()
        print(
            f"{year}: {int((frame.index.year == year).sum())} hourly rows, {len(days)} days, "
            f"max {days.max():.1f} C on {days.idxmax().date()}, days >=43 C: {hot}, days >=45 C: {very_hot}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--refetch", action="store_true", help="download even if the raw file exists")
    args = parser.parse_args(argv)

    try:
        frames = [load_year(year, args.refetch) for year in YEARS]
    except (RuntimeError, OSError) as exc:
        print(f"NETWORK OR DATA FAILURE: {exc}", file=sys.stderr)
        print(
            "No synthetic fallback is written by this script. Re-run when the API is reachable.",
            file=sys.stderr,
        )
        return 1
    frame = pd.concat(frames).sort_index()
    write_processed(frame)
    print(f"wrote {PROCESSED.relative_to(ROOT)} ({len(frame)} rows)")
    summarise(frame)
    return 0


if __name__ == "__main__":
    sys.exit(main())
