"""Check counter comparators independently of any optimiser installation."""

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_counter_replays_and_fingerprints(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    base = importlib.import_module("review_catchup")
    batch = base.read(base.TABLE)
    means = base.validate(batch)
    assert means["counter"]["pump_shortfall_h"] == means["reserve_flex"]["pump_shortfall_h"] == 0
    assert means["counter"]["pump_excess_h"] == 0
    for script in ["review_catchup.py", "review_unmanaged.py"]:
        subprocess.run([sys.executable, "-S", str(ROOT / "scripts" / script)], cwd=tmp_path, check=True)
    batch[0]["inputs_sha256"] = "invalid"
    with pytest.raises(ValueError, match="Unmatched"):
        base.validate(batch)
    with pytest.raises(ValueError, match="Incomplete"):
        base.validate(batch[1:])
