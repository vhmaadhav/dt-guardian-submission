"""Download ETT-small from its official source, pinned by commit and sha256 (#123).

Source: https://github.com/zhouhaoyi/ETDataset (Zhou et al., Informer, AAAI 2021). Files are fetched
from raw.githubusercontent.com at a pinned commit, so the URL cannot move under us.

Modes:
  python scripts/fetch_ett.py            verify each file against data/ett/manifest.json, download if missing
  python scripts/fetch_ett.py --record   first-time pinning: download, compute sha256, write the manifest

The raw files go to data/raw/ett/ (gitignored). Only the manifest is committed. Downloaded content is
DATA: it is never executed; the only consumer is pandas (see src/dtg/thermal/ett.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "ett" / "manifest.json"
RAW_DIR = ROOT / "data" / "raw" / "ett"

REPO = "zhouhaoyi/ETDataset"
COMMIT = "1d16c8f4f943005d613b5bc962e9eeb06058cf07"  # main as of 2021-06-04 (last push), verified 2026-10-22
COMMIT_DATE = "2021-06-04T02:36:13Z"
FILES = ["ETT-small/ETTh1.csv", "ETT-small/ETTh2.csv", "ETT-small/ETTm1.csv", "ETT-small/ETTm2.csv"]
LICENSE_FILE = "LICENSE"
MAX_BYTES = 30 * 1024 * 1024  # the four CSVs are 2.4 to 10.4 MB


def raw_url(path: str) -> str:
    return f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{path}"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path) -> int:
    """Stream ``url`` to ``dest`` (via a temp file). Returns the byte count."""
    if not url.startswith("https://"):
        raise ValueError(f"refusing non-https URL: {url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    written = 0
    with urllib.request.urlopen(url, timeout=60) as resp, tmp.open("wb") as out:  # noqa: S310 (https only)
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            written += len(chunk)
            if written > MAX_BYTES:
                tmp.unlink(missing_ok=True)
                raise ValueError(f"{url}: exceeds {MAX_BYTES} bytes, refusing")
            out.write(chunk)
    tmp.replace(dest)
    return written


def load_manifest() -> dict:
    return json.loads(MANIFEST.read_text())


def record() -> None:
    entries = []
    for path in FILES:
        dest = RAW_DIR / Path(path).name
        size = download(raw_url(path), dest)
        entries.append(
            {"name": Path(path).name, "url": raw_url(path), "bytes": size, "sha256": sha256_of(dest)}
        )
        print(f"recorded {path}: {size} bytes sha256={entries[-1]['sha256']}")
    lic_dest = RAW_DIR / "LICENSE"
    lic_size = download(raw_url(LICENSE_FILE), lic_dest)
    manifest = {
        "dataset": "ETT-small (Electricity Transformer Temperature), ETDataset",
        "source": f"https://github.com/{REPO}",
        "commit": COMMIT,
        "commit_date": COMMIT_DATE,
        "citation": "Zhou et al., Informer: Beyond Efficient Transformer for Long Sequence Time-Series "
        "Forecasting, AAAI 2021 (arXiv:2012.07436)",
        "licence": {
            "file": "LICENSE",
            "url": raw_url(LICENSE_FILE),
            "bytes": lic_size,
            "sha256": sha256_of(lic_dest),
            "name_from_file": "Creative Commons Attribution-NoDerivatives 4.0 International (CC BY-ND 4.0)",
            "checked_on": "2026-10-22",
            "redistribution": (
                "CC BY-ND 4.0 allows sharing with attribution but forbids derivatives. Raw CSVs are "
                "gitignored and never committed. Derived tables must be summaries, not modified copies of "
                "the data. The Hugging Face loader's CC BY 4.0 reading is superseded by this LICENSE file."
            ),
        },
        "columns": ["date", "HUFL", "HULL", "MUFL", "MULL", "LUFL", "LULL", "OT"],
        "ambient_temperature": "absent",
        "nameplate_rating": "absent",
        "files": entries,
    }
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"wrote {MANIFEST.relative_to(ROOT)}")


def verify_or_fetch() -> int:
    manifest = load_manifest()
    status = 0
    for entry in manifest["files"]:
        dest = RAW_DIR / entry["name"]
        if not dest.exists():
            download(entry["url"], dest)
        digest = sha256_of(dest)
        ok = digest == entry["sha256"]
        print(f"{entry['name']}: {'OK' if ok else 'SHA256 MISMATCH'} ({digest})")
        if not ok:
            status = 1
    lic = manifest["licence"]
    lic_dest = RAW_DIR / "LICENSE"
    if not lic_dest.exists():
        download(lic["url"], lic_dest)
    lic_ok = sha256_of(lic_dest) == lic["sha256"]
    print(f"LICENSE: {'OK' if lic_ok else 'SHA256 MISMATCH'}")
    if not lic_ok:
        status = 1
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--record", action="store_true", help="first-time pinning: write the manifest")
    args = parser.parse_args(argv)
    if args.record:
        record()
        return 0
    return verify_or_fetch()


if __name__ == "__main__":
    sys.exit(main())
