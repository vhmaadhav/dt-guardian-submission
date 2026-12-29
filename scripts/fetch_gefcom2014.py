"""Fetch the official GEFCom2014 data package (load track) and unpack it under data/raw/ (#117).

Usage:
    python scripts/fetch_gefcom2014.py            # use the cached download, unpack if needed
    python scripts/fetch_gefcom2014.py --refetch  # download again, then unpack

Source: the data package that Tao Hong links from the GEFCom2014 data page
(https://blog.drhongtao.com/2017/03/gefcom2014-load-forecasting-data.html). The same data was published
as the appendix of Hong et al. (2016), International Journal of Forecasting 32(3), 896-913,
DOI 10.1016/j.ijforecast.2016.02.001. The package is hosted on Dropbox by the author. No login is needed.
No licence is stated; the organiser asks users to cite the paper. See docs/PROVENANCE.md.

Writes (all gitignored under data/raw/):
    data/raw/gefcom2014/GEFCom2014.zip          outer package, verbatim, checked against SHA256 below
    data/raw/gefcom2014/L/Load/Task <n>/        load track: L<n>-train.csv and L<n>-benchmark.csv
    data/raw/gefcom2014/L/Load/Solution to Task 15/
    data/raw/gefcom2014/Provisional_Leaderboard_V2.xlsx   official weekly scores of all load teams
    data/raw/gefcom2014/MANIFEST.json           member names and SHA256 of what was unpacked
    data/gefcom2014_manifest.json               COMMITTED: source URL, archive SHA256,
                                                key-file SHA256, licence status

Downloaded files are data, never code: they are read with zipfile, pandas and the standard library only.
Standard library only. Exit code 1 if the download fails or the pinned hash does not match, with no
fallback data. A cached archive is used without a network call.
"""

import argparse
import hashlib
import json
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw" / "gefcom2014"
ARCHIVE = RAW_DIR / "GEFCom2014.zip"
MANIFEST = RAW_DIR / "MANIFEST.json"  # gitignored, full member list
COMMITTED_MANIFEST = ROOT / "data" / "gefcom2014_manifest.json"  # committed: source, hashes, licence status
URL = "https://www.dropbox.com/s/pqenrr2mcvl0hk9/GEFCom2014.zip?dl=1"
# Pinned on 2026-10-21 from a complete download (126,360,077 bytes, zip test passed).
EXPECTED_SIZE = 126_360_077
EXPECTED_SHA256 = "d68d957270edd93b26a37d0f9b5e901f942abdf34c75eacbe14e417beb16e154"
OUTER_PREFIX = "GEFCom2014 Data/"
LOAD_ARCHIVE = OUTER_PREFIX + "GEFCom2014-L_V2.zip"
LEADERBOARD = OUTER_PREFIX + "Provisional_Leaderboard_V2.xlsx"
README = OUTER_PREFIX + "READ ME_V2.txt"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def download(dest: Path, retries: int = 3) -> None:
    """Stream the archive to a temporary file, then move it into place only if the size matches."""
    tmp = dest.with_suffix(".part")
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(URL, timeout=120) as response, tmp.open("wb") as out:
                shutil.copyfileobj(response, out, length=1 << 20)
            if tmp.stat().st_size != EXPECTED_SIZE:
                raise OSError(f"size {tmp.stat().st_size} != expected {EXPECTED_SIZE} (incomplete transfer)")
            tmp.replace(dest)
            return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            time.sleep(5 * attempt)
    raise RuntimeError(f"download failed after {retries} attempts: {last_error}")


def safe_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """Reject absolute paths and '..' segments before anything is written to disk."""
    infos = archive.infolist()
    for info in infos:
        name = info.filename
        if name.startswith(("/", "\\")) or ".." in Path(name).parts or ":" in name.split("/")[0]:
            raise ValueError(f"unsafe member name in archive: {name!r}")
    return infos


def unpack(archive_path: Path) -> dict[str, str]:
    """Extract the load track and the leaderboard. Returns {relative path: sha256} for the manifest."""
    written: dict[str, str] = {}
    with zipfile.ZipFile(archive_path) as outer:
        if outer.testzip() is not None:
            raise ValueError(f"corrupt member in {archive_path.name}")
        names = {info.filename for info in safe_members(outer)}
        for required in (LOAD_ARCHIVE, LEADERBOARD, README):
            if required not in names:
                raise ValueError(f"expected member missing from package: {required!r}")
        target = RAW_DIR / "L_V2.zip"
        with outer.open(LOAD_ARCHIVE) as src, target.open("wb") as dst:
            shutil.copyfileobj(src, dst)
        for name, dest in ((LEADERBOARD, "Provisional_Leaderboard_V2.xlsx"), (README, "READ ME_V2.txt")):
            with outer.open(name) as src, (RAW_DIR / dest).open("wb") as dst:
                shutil.copyfileobj(src, dst)
            written[dest] = sha256(RAW_DIR / dest)
    written["L_V2.zip"] = sha256(RAW_DIR / "L_V2.zip")

    load_root = RAW_DIR / "L"
    if load_root.exists():
        shutil.rmtree(load_root)
    load_root.mkdir(parents=True)
    with zipfile.ZipFile(RAW_DIR / "L_V2.zip") as inner:
        if inner.testzip() is not None:
            raise ValueError("corrupt member in GEFCom2014-L_V2.zip")
        for info in safe_members(inner):
            if info.is_dir():
                continue
            if not info.filename.startswith("Load/"):
                raise ValueError(f"unexpected member in load archive: {info.filename!r}")
            dest = load_root / info.filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            with inner.open(info) as src, dest.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            written[f"L/{info.filename}"] = sha256(dest)
    return written


def check_layout(load_root: Path) -> None:
    tasks = sorted(p.name for p in (load_root / "Load").glob("Task *") if p.is_dir())
    if len(tasks) != 15:
        raise ValueError(f"expected 15 task folders under {load_root}, found {len(tasks)}")
    if not (load_root / "Load" / "Solution to Task 15" / "solution15_L.csv").is_file():
        raise ValueError("solution for task 15 missing from load archive")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--refetch", action="store_true", help="download again even if cached")
    args = parser.parse_args(argv)

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    cached = ARCHIVE.is_file() and not args.refetch
    if cached and (ARCHIVE.stat().st_size != EXPECTED_SIZE or sha256(ARCHIVE) != EXPECTED_SHA256):
        print("cached archive does not match the pinned SHA256; downloading again", file=sys.stderr)
        cached = False
    if cached:
        print(f"using cached archive: {ARCHIVE.relative_to(ROOT)}")
    else:
        try:
            download(ARCHIVE)
        except (RuntimeError, OSError, ValueError) as exc:
            print(f"DOWNLOAD FAILURE: {exc}", file=sys.stderr)
            print(
                "No synthetic or substitute data is written. Retry later or check the URL.", file=sys.stderr
            )
            return 1
        digest = sha256(ARCHIVE)
        if digest != EXPECTED_SHA256:
            print(
                f"SHA256 mismatch: got {digest}, pinned {EXPECTED_SHA256}. Not unpacking. "
                "Review the new file before changing the pin in this script.",
                file=sys.stderr,
            )
            return 1
        print(f"downloaded and verified: {ARCHIVE.relative_to(ROOT)} ({EXPECTED_SIZE} bytes)")

    try:
        written = unpack(ARCHIVE)
        check_layout(RAW_DIR / "L")
    except (ValueError, zipfile.BadZipFile) as exc:
        print(f"UNPACK FAILURE: {exc}", file=sys.stderr)
        return 1
    manifest = {
        "source": URL,
        "archive_sha256": EXPECTED_SHA256,
        "files": dict(sorted(written.items())),
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    COMMITTED_MANIFEST.write_text(json.dumps(committed_manifest(written), indent=2) + "\n", encoding="utf-8")
    print(f"unpacked {len(written)} files under {RAW_DIR.relative_to(ROOT)}; manifest {MANIFEST.name}")
    print(f"committed manifest: {COMMITTED_MANIFEST.relative_to(ROOT)} (source, SHA256, licence status)")
    return 0


KEY_FILES = (
    "L_V2.zip",
    "Provisional_Leaderboard_V2.xlsx",
    "READ ME_V2.txt",
    "L/Load/Solution to Task 15/solution15_L.csv",
    "L/Load/Solution to Task 15/solution15_L_temperature.csv",
)


def committed_manifest(written: dict[str, str]) -> dict:
    """Small, committed record of the source and what was checked. No raw data, no timestamps."""
    return {
        "dataset": "GEFCom2014 load track (Hong et al., International Journal of Forecasting 32(3), 2016)",
        "doi": "10.1016/j.ijforecast.2016.02.001",
        "source_url": URL,
        "source_description": (
            "Author-hosted package linked from https://blog.drhongtao.com/2017/03/"
            "gefcom2014-load-forecasting-data.html (Dropbox, no login)"
        ),
        "archive_name": "GEFCom2014.zip",
        "archive_bytes": EXPECTED_SIZE,
        "archive_sha256": EXPECTED_SHA256,
        "key_files_sha256": {name: written[name] for name in KEY_FILES if name in written},
        "licence": {
            "stated_by_publisher": False,
            "status": "UNVERIFIED: no licence is stated in the package or on the publisher's page",
            "terms": ("The package README asks users to cite Hong et al. (2016). No other terms were found."),
            "use_in_repo": (
                "Local research use only. Raw files live in data/raw/ (gitignored) and are never committed "
                "or redistributed. Cite the paper in any output."
            ),
            "checked": (
                "docs/research/benchmarks.md, section 2.4 and section 5 (verification pass 2026-10-21)"
            ),
        },
        "pinned_by": "scripts/fetch_gefcom2014.py (SHA256 and size pinned from a complete download)",
    }


if __name__ == "__main__":
    raise SystemExit(main())
