"""Guard the evidence check's file inventory and its timer comparison."""

import hashlib
import importlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_no_unchecked_timer_headline(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    review = importlib.import_module("check_review")
    review.compare_timer()


def test_checksum_file_edits_and_path_escape(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    review = importlib.import_module("check_review")
    sample = tmp_path / "page"
    sample.write_text("offline")
    digest = hashlib.sha256(sample.read_bytes()).hexdigest()
    (tmp_path / "SHA256SUMS.txt").write_text(f"{digest}  page\n")
    review.verify_files(tmp_path.resolve())
    sample.write_text("changed")
    with pytest.raises(ValueError, match="Changed file"):
        review.verify_files(tmp_path.resolve())
    (tmp_path / "SHA256SUMS.txt").write_text("000  ../outside")
    with pytest.raises(ValueError, match="Invalid path"):
        review.verify_files(tmp_path.resolve())
