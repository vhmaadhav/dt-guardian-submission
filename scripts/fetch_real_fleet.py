"""Fetch pinned data bytes, verify Hub identities, record SHA-256; never execute data.

Heavy data preparation is Kaggle-only. Raw files live under ignored data/raw/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.request
from pathlib import Path, PurePosixPath

from dtg.config import repo_root

PINS = Path("data/real_optional/fleet/source-pins.json")
REPOS = {"DAG-UPB/lotsa_energy", "shadenn/EV_Charging_demand"}


def verify(path: Path, asset: dict) -> str:
    size = path.stat().st_size
    if size != asset["bytes"]:
        raise ValueError(f"size mismatch: {asset['path']}")
    sha = hashlib.sha256()
    blob = hashlib.sha1(f"blob {size}\0".encode())
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
            blob.update(chunk)
    digest = sha.hexdigest()
    if asset.get("sha256") and digest != asset["sha256"]:
        raise ValueError(f"SHA-256 mismatch: {asset['path']}")
    if asset.get("git_blob_sha1") and blob.hexdigest() != asset["git_blob_sha1"]:
        raise ValueError(f"pinned Git blob mismatch: {asset['path']}")
    if not asset.get("sha256") and not asset.get("git_blob_sha1"):
        raise ValueError("asset has no immutable content identity")
    return digest


def fetch(pins: dict, raw: Path) -> dict:
    records = []
    for asset in pins["assets"]:
        relative = PurePosixPath(asset["path"])
        if (
            asset["repo"] not in REPOS
            or not re.fullmatch(r"[0-9a-f]{40}", asset["revision"])
            or relative.is_absolute()
            or ".." in relative.parts
            or relative.suffix not in (".csv", ".arrow")
        ):
            raise ValueError("unsupported or unsafe pinned data path")
        path = raw / asset["repo"].replace("/", "__") / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/datasets/{asset['repo']}/resolve/{asset['revision']}/{relative}"
        if not path.exists():
            part = path.with_name(path.name + ".part")
            with urllib.request.urlopen(url, timeout=120) as response, part.open("wb") as out:
                for chunk in iter(lambda: response.read(1024 * 1024), b""):
                    out.write(chunk)
            verify(part, asset)
            part.rename(path)
        digest = verify(path, asset)
        records.append({**asset, "sha256": digest, "local_path": str(path), "url": url})
        print(f"verified {asset['path']} ({path.stat().st_size} bytes)", flush=True)
    return {**pins, "assets": records, "raw_data_executed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pins", type=Path, default=repo_root() / PINS)
    parser.add_argument("--raw", type=Path, default=repo_root() / "data/raw/real_fleet")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = fetch(json.loads(args.pins.read_text()), args.raw)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
