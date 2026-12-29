"""Identity and path guards with tiny bytes; no network or dataset ingestion."""

import hashlib
import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "fleet_fetch", Path(__file__).parents[1] / "scripts/fetch_real_fleet.py"
)
FETCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FETCH)


def test_sha256_and_git_blob_pins_are_verified(tmp_path):
    path = tmp_path / "tiny.csv"
    data = b"x,y\n1,2\n"
    path.write_bytes(data)
    asset = {"path": "tiny.csv", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    assert FETCH.verify(path, asset) == asset["sha256"]
    blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
    assert FETCH.verify(path, {**asset, "sha256": None, "git_blob_sha1": blob}) == asset["sha256"]
    path.write_bytes(b"x,y\n1,3\n")
    with pytest.raises(ValueError, match="SHA-256"):
        FETCH.verify(path, asset)
    with pytest.raises(ValueError, match="Git blob"):
        FETCH.verify(path, {**asset, "sha256": None, "git_blob_sha1": blob})


@pytest.mark.parametrize(
    "change", [{"path": "../escape.csv"}, {"repo": "unapproved/source"}, {"revision": "main"}]
)
def test_unsafe_or_unpinned_assets_rejected_before_network(tmp_path, monkeypatch, change):
    asset = {"repo": "DAG-UPB/lotsa_energy", "revision": "a" * 40, "path": "safe.csv", **change}
    monkeypatch.setattr(
        FETCH.urllib.request, "urlopen", lambda *a, **k: pytest.fail("must not reach network")
    )
    with pytest.raises(ValueError, match="unsafe"):
        FETCH.fetch({"assets": [asset]}, tmp_path)
