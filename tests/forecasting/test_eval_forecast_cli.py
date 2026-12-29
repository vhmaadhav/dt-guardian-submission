"""CLI tests for ``scripts/eval_forecast.py`` (opt-in --aci-gamma wiring, roadmap B5)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dtg.config import repo_root
from dtg.schema import STEP, TZ


def _load_script():
    path = repo_root() / "scripts" / "eval_forecast.py"
    spec = importlib.util.spec_from_file_location("eval_forecast", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_outputs(*, aci_gamma=None):
    index = pd.date_range("2025-05-01 00:00", periods=96 * 8, freq=STEP, tz=TZ)
    testing = pd.DataFrame(
        {
            "ambient_fc_c": np.linspace(30.0, 42.0, len(index)),
            "target_kva": np.full(len(index), 140.0),
        },
        index=index,
    )
    band = np.column_stack(
        [np.full(len(index), 120.0), np.full(len(index), 140.0), np.full(len(index), 160.0)]
    )
    scores = {
        "persistence": {
            "coverage": 0.70,
            "mean_width_kva": 30.0,
            "pinball": 1.2,
            "mae_kva": 10.0,
            "mape_pct": 7.0,
        },
        "quantile_gbm_raw": {
            "coverage": 0.69,
            "mean_width_kva": 25.0,
            "pinball": 0.92,
            "mae_kva": 8.0,
            "mape_pct": 5.5,
        },
        "quantile_gbm_cqr": {
            "coverage": 0.80,
            "mean_width_kva": 28.0,
            "pinball": 0.91,
            "mae_kva": 8.0,
            "mape_pct": 5.5,
        },
    }
    details = {"synthetic": True, "test_rows": len(index)}
    if aci_gamma is not None:
        scores["quantile_gbm_aci"] = {
            "coverage": 0.805,
            "mean_width_kva": 28.4,
            "pinball": 0.905,
            "mae_kva": 8.0,
            "mape_pct": 5.5,
        }
        details["aci"] = {"gamma": aci_gamma, "final_alpha_t": 0.195, "updates": 8}
    return scores, details, testing, band


def test_default_cli_omits_aci_and_preserves_three_rows(monkeypatch, tmp_path: Path):
    mod = _load_script()
    seen = {}

    def fake_eval(*, aci_gamma=None):
        seen["aci_gamma"] = aci_gamma
        return _fake_outputs(aci_gamma=aci_gamma)

    monkeypatch.setattr(mod, "train_evaluate", fake_eval)
    assert mod.main(["--output-dir", str(tmp_path)]) == 0
    assert seen["aci_gamma"] is None
    md = (tmp_path / "forecast.md").read_text(encoding="utf-8")
    assert "quantile_gbm_cqr" in md
    assert "quantile_gbm_aci" not in md
    assert (tmp_path / "fig/forecast_week.png").is_file()
    payload = json.loads((tmp_path / "forecast.json").read_text(encoding="utf-8"))
    assert list(payload["scores"]) == ["persistence", "quantile_gbm_raw", "quantile_gbm_cqr"]


def test_opt_in_aci_gamma_wires_into_report_and_json(monkeypatch, tmp_path: Path):
    mod = _load_script()
    seen = {}

    def fake_eval(*, aci_gamma=None):
        seen["aci_gamma"] = aci_gamma
        return _fake_outputs(aci_gamma=aci_gamma)

    monkeypatch.setattr(mod, "train_evaluate", fake_eval)
    assert mod.main(["--aci-gamma", "0.005", "--output-dir", str(tmp_path)]) == 0
    assert seen["aci_gamma"] == pytest.approx(0.005)
    md = (tmp_path / "forecast.md").read_text(encoding="utf-8")
    assert "quantile_gbm_aci" in md
    assert "online-updated long-run coverage" in md
    assert "not a finite-window coverage guarantee" in md
    assert "--aci-gamma 0.005" in md
    payload = json.loads((tmp_path / "forecast.json").read_text(encoding="utf-8"))
    assert "quantile_gbm_aci" in payload["scores"]
    assert payload["data"]["aci"]["gamma"] == pytest.approx(0.005)


def test_rejects_negative_aci_gamma(tmp_path: Path):
    mod = _load_script()
    with pytest.raises(SystemExit):
        mod.parse_args(["--aci-gamma", "-0.01", "--output-dir", str(tmp_path)])
