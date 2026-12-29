"""Fast tests for the GEFCom2014 harness (#117). Tiny synthetic data only; no network, no real package."""

from __future__ import annotations

import copy
import importlib.util
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dtg.bench import gefcom
from dtg.bench.gefcom import (
    IDX_P10,
    IDX_P90,
    N_QUANTILES,
    TAUS,
    GefcomLoad,
    LightGBMCQR,
    SeasonalNaive364,
    Task,
    _assert_no_leakage,
    climatology,
    evaluate,
    label_for,
    pinball,
    pinball_at,
    read_leaderboard_load,
    select_on_dev,
    stamps_from_labels,
)
from dtg.config import load_assumptions
from dtg.forecasting.quantile_gbm import QuantileGBM

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------------------------------------
# Pinball and timestamps
# ---------------------------------------------------------------------------------------------------------


def test_pinball_constant_forecast_has_hand_value():
    # y = 10, q = 8 everywhere: loss at tau is tau * 2, mean over tau = 0.01..0.99 is 2 * 0.5 = 1.0.
    value = pinball(np.array([10.0]), np.full((1, N_QUANTILES), 8.0))
    assert value == pytest.approx(1.0)
    # Mirror case: y = 8, q = 10 gives (1 - tau) * 2, same mean.
    assert pinball(np.array([8.0]), np.full((1, N_QUANTILES), 10.0)) == pytest.approx(1.0)


def test_pinball_single_quantile_reference():
    assert pinball_at(10.0, 8.0, 0.9) == pytest.approx(0.9 * 2)
    assert pinball_at(8.0, 10.0, 0.1) == pytest.approx(0.9 * 2)


def test_pinball_rejects_bad_shapes_and_nonfinite():
    with pytest.raises(ValueError):
        pinball(np.zeros(3), np.zeros((3, 98)))
    with pytest.raises(ValueError):
        pinball(np.array([1.0, np.nan]), np.zeros((2, N_QUANTILES)))


def test_label_round_trip_across_month_boundary():
    stamps = pd.date_range("2011-01-30 00:00", periods=72, freq="h")
    labels = [label_for(s) for s in stamps]
    assert labels[0] == "1302011 1:00"  # hour ending 01:00 on 30 Jan 2011
    pd.testing.assert_index_equal(stamps_from_labels(labels), stamps)


def test_label_resolves_ambiguous_month_day_fields():
    # "1122011" is both 2 Nov and 12 Jan, so a short run is ambiguous and must be refused.
    short = pd.date_range("2011-11-01 00:00", periods=48, freq="h")
    with pytest.raises(ValueError):
        stamps_from_labels([label_for(s) for s in short])
    # A full month has enough distinct labels to settle the timeline (real files are monthly or longer).
    month = pd.date_range("2011-11-01 00:00", periods=30 * 24, freq="h")
    resolved = stamps_from_labels([label_for(s) for s in month])
    assert resolved[0] == pd.Timestamp("2011-11-01 00:00")


# ---------------------------------------------------------------------------------------------------------
# Leakage and climatology
# ---------------------------------------------------------------------------------------------------------


def _task(number: int, history: pd.DataFrame, start: str, hours: int = 24) -> Task:
    stamps = pd.date_range(start, periods=hours, freq="h")
    return Task(number, stamps, np.full(hours, 100.0), history, np.zeros((hours, N_QUANTILES)))


def test_leakage_guard_rejects_history_reaching_the_target_month():
    index = pd.date_range("2010-12-01", "2011-01-02", freq="h")
    history = pd.DataFrame({"load": 1.0, "temp": 1.0}, index=index)  # includes January: a leak
    task = _task(4, history, "2011-01-01")
    with pytest.raises(AssertionError):
        _assert_no_leakage(task)
    with pytest.raises(AssertionError):
        evaluate(SeasonalNaive364(), [task])


def test_climatology_uses_prior_years_only():
    index = pd.date_range("2008-01-01", "2011-12-31 23:00", freq="h")
    years = np.asarray(index.year)
    temp = pd.Series(np.where(years == 2011, 1000.0, 10.0), index=index)
    targets = pd.date_range("2011-01-01", periods=48, freq="h")
    assert np.allclose(climatology(temp, targets), 10.0)  # 2011 readings are never used for 2011 targets
    assert np.isnan(climatology(temp, pd.date_range("2008-06-01", periods=24, freq="h"))).all()


# ---------------------------------------------------------------------------------------------------------
# On-disk layout, read through the real reader
# ---------------------------------------------------------------------------------------------------------


def _month(m: int) -> pd.DatetimeIndex:
    """Calendar month m, with m = 0 for Sep 2010 and m = 15 for Dec 2011 (Task k targets month k)."""
    start = pd.Timestamp("2010-09-01") + pd.DateOffset(months=m)
    return pd.date_range(start, start + pd.DateOffset(months=1) - pd.Timedelta(hours=1), freq="h")


def _train_frame(stamps: pd.DatetimeIndex, rng: np.random.Generator) -> pd.DataFrame:
    hour = np.asarray(stamps.hour)
    load = 100 + 20 * np.sin(2 * np.pi * hour / 24) + rng.normal(0, 2, len(stamps))
    temps = 20 + 5 * np.sin(2 * np.pi * hour / 24)[:, None] + rng.normal(0, 1, (len(stamps), 25))
    frame = pd.DataFrame(
        {
            "ZONEID": 1,
            "TIMESTAMP": [label_for(s) for s in stamps],
            "LOAD": np.round(load, 1).astype(str),
        }
    )
    for i, column in enumerate(gefcom.TEMP_COLUMNS):
        frame[column] = np.round(temps[:, i]).astype(int)
    return frame


def _write_layout(load_root: Path) -> None:
    rng = np.random.default_rng(7)
    for k in range(1, 16):
        folder = load_root / f"Task {k}"
        folder.mkdir(parents=True, exist_ok=True)
        if k == 1:  # L1 carries the history before Oct 2010 (here Jun to Sep 2010)
            stamps = pd.date_range("2010-06-01", "2010-09-30 23:00", freq="h")
        else:  # L_k releases month k-1
            stamps = _month(k - 1)
        _train_frame(stamps, rng).to_csv(folder / f"L{k}-train.csv", index=False)
        target = _month(k)
        bench = pd.DataFrame({"ZONEID": 1, "TIMESTAMP": [label_for(s) for s in target]})
        for tau in TAUS:
            bench[f"{tau:.2f}"] = 100.0 + 10 * tau
        bench.to_csv(folder / f"L{k}-benchmark.csv", index=False)
    solution = load_root / "Solution to Task 15"
    solution.mkdir(parents=True, exist_ok=True)
    stamps = _month(15)
    load = 100 + 20 * np.sin(2 * np.pi * np.asarray(stamps.hour) / 24)
    pd.DataFrame(
        {"ZONEID": 1, "TIMESTAMP": [label_for(s) for s in stamps], "LOAD": np.round(load, 1)}
    ).to_csv(solution / "solution15_L.csv", index=False)
    temp = pd.DataFrame(
        {
            "date": [f"{s.month}/{s.day}/{s.year}" for s in stamps],
            "hour": np.asarray(stamps.hour) + 1,
            "LOAD": np.round(load, 1),
        }
    )
    for column in gefcom.TEMP_COLUMNS:
        temp[column] = 20
    temp.to_csv(solution / "solution15_L_temperature.csv", index=False)


def test_gefcom_load_builds_rounds_without_leakage(tmp_path):
    load_root = tmp_path / "Load"
    _write_layout(load_root)
    archive = GefcomLoad(load_root)
    for k in (1, 4, 15):
        task = archive.task(k)
        assert task.stamps[0] == _month(k)[0]
        assert len(task.stamps) == len(_month(k))
        assert task.history.index.max() == task.start - pd.Timedelta(hours=1)
        assert task.benchmark.shape == (len(task.stamps), N_QUANTILES)
        assert np.isfinite(task.actual).all()
    # The target of Task 15 comes from the solution file, not from a training file.
    assert archive.task(15).actual.size == len(_month(15))


def test_task_history_never_contains_future_rows(tmp_path):
    load_root = tmp_path / "Load"
    _write_layout(load_root)
    task = GefcomLoad(load_root).task(5)
    assert task.history.index.max() < task.start
    assert task.history.index.max() < _month(5)[0]


def test_read_leaderboard_load_from_minimal_workbook(tmp_path):
    rows = [
        ["Team", "1", "2", "3"],
        ["Benchmark - Load ", "18.7", "22.7", "13.2"],
        ["Team A ", "10.0", "", "9.5"],
    ]
    path = tmp_path / "board.xlsx"
    _write_minimal_xlsx(path, rows)
    table = read_leaderboard_load(path)
    assert list(table.index) == ["Benchmark - Load", "Team A"]
    assert list(table.columns) == list(range(1, 13))
    assert table.loc["Team A", 1] == pytest.approx(10.0)
    assert np.isnan(table.loc["Team A", 2])
    assert table.loc["Benchmark - Load", 2] == pytest.approx(22.7)


def _write_minimal_xlsx(path: Path, rows: list[list[str]]) -> None:
    def col(i: int) -> str:
        return "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[i]

    cells = []
    for r, row in enumerate(rows, start=1):
        items = []
        for c, value in enumerate(row):
            ref = f"{col(c)}{r}"
            if value == "":
                continue
            try:
                float(value)
                items.append(f'<c r="{ref}"><v>{value}</v></c>')
            except ValueError:
                items.append(f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>')
        cells.append(f'<row r="{r}">{"".join(items)}</row>')
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(cells)}</sheetData></worksheet>"
    )
    workbook = (
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="L-score-0" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>'
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)


# ---------------------------------------------------------------------------------------------------------
# Adapters and loop
# ---------------------------------------------------------------------------------------------------------


def test_seasonal_naive_364_is_exact_for_a_364_day_periodic_series():
    period = 364 * 24
    history_index = pd.date_range("2008-01-01", "2010-12-31 23:00", freq="h")
    hours = np.arange(len(history_index))
    load = 100 + 10 * np.sin(2 * np.pi * (hours % period) / period) + (hours % 24)
    history = pd.DataFrame({"load": load, "temp": 10.0}, index=history_index)
    task = _task(4, history, "2011-01-01", hours=24 * 31)
    forecast = SeasonalNaive364().forecast(task)
    assert forecast.shape == (len(task.stamps), N_QUANTILES)
    assert np.all(np.diff(forecast, axis=1) >= 0)
    lag = history.load.reindex(task.stamps - pd.Timedelta(days=364)).to_numpy()
    assert np.allclose(forecast, lag[:, None])


def test_lgbm_cqr_produces_ordered_99_quantiles_on_tiny_history():
    cfg = copy.deepcopy(load_assumptions())
    cfg["forecasting"]["num_boost_round"]["value"] = 3
    index = pd.date_range("2010-06-01", "2010-12-31 23:00", freq="h")
    hours = np.arange(len(index))
    rng = np.random.default_rng(3)
    load = 100 + 20 * np.sin(2 * np.pi * hours / 24) + rng.normal(0, 3, len(index))
    temp = 20 + 5 * np.sin(2 * np.pi * hours / 24 + 0.5)
    history = pd.DataFrame({"load": load, "temp": temp}, index=index)
    task = _task(4, history, "2011-01-01", hours=72)
    method = LightGBMCQR(cfg=cfg, calibration_days=30)
    forecast = method.forecast(task)
    assert forecast.shape == (72, N_QUANTILES)
    assert np.all(forecast >= 0)
    assert np.all(np.diff(forecast, axis=1) >= 0)
    assert np.all(forecast[:, IDX_P10] <= forecast[:, IDX_P90])


def test_quantile_gbm_levels_are_configurable_and_default_is_unchanged():
    cfg = copy.deepcopy(load_assumptions())
    cfg["forecasting"]["num_boost_round"]["value"] = 3
    rng = np.random.default_rng(5)
    x = pd.DataFrame({"a": rng.normal(size=300), "b": rng.normal(size=300)})
    df = x.assign(target_kva=np.abs(x.a) + 1.0)
    model = QuantileGBM(cfg=cfg, levels=(0.2, 0.5, 0.8)).fit(df)
    assert model.raw(x).shape == (300, 3)
    with pytest.raises(ValueError):
        model.calibrate(df)
    default = QuantileGBM(cfg=cfg).fit(df)
    assert default.levels == (0.1, 0.5, 0.9)
    assert default.raw(x).shape == (300, 3)
    with pytest.raises(ValueError):
        QuantileGBM(cfg=cfg, levels=(0.5, 0.2))


def test_evaluate_reports_pinball_and_80_percent_coverage():
    class Fixed:
        name = "fixed"

        def forecast(self, task):
            # Band of +-4 around the actual value: every hour is inside the 0.10..0.90 quantile range.
            return task.actual[:, None] + (TAUS - 0.5)[None, :] * 10

    task = _task(
        4,
        pd.DataFrame({"load": 1.0, "temp": 1.0}, index=pd.date_range("2010-12-31", periods=24, freq="h")),
        "2011-01-01",
    )
    rows = evaluate(Fixed(), [task])
    assert rows[0]["coverage80"] == 1.0
    assert rows[0]["pinball"] > 0
    assert IDX_P10 < IDX_P90 < N_QUANTILES


def test_fetch_script_rejects_path_traversal_members(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "fetch_gefcom2014", ROOT / "scripts" / "fetch_gefcom2014.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("../escape.txt", "x")
    with zipfile.ZipFile(evil) as z:
        with pytest.raises(ValueError):
            module.safe_members(z)


def _dev_rows(scores: dict[str, dict[int, float]]) -> list[dict]:
    return [
        {"method": name, "task": task, "pinball": value}
        for name, per_task in scores.items()
        for task, value in per_task.items()
    ]


def test_select_on_dev_ignores_test_rounds_and_keeps_default_on_tie():
    dev = {4: 1.0, 5: 1.0, 6: 1.0}
    test = {task: 0.0 for task in range(7, 16)}
    # "b" is better on the test rounds only. The choice must not move because of it.
    rows = _dev_rows({"a": {**dev, **{t: 9.0 for t in test}}, "b": {**{4: 2.0, 5: 2.0, 6: 2.0}, **test}})
    assert select_on_dev(rows, ["a", "b"], default="a") == "a"
    # A dev win for "b" is chosen even though "a" is the default.
    rows = _dev_rows({"a": {4: 3.0, 5: 3.0, 6: 3.0}, "b": {4: 1.0, 5: 1.0, 6: 1.0}})
    assert select_on_dev(rows, ["a", "b"], default="a") == "b"
    # A tie keeps the default.
    rows = _dev_rows({"a": {4: 1.0, 5: 1.0, 6: 1.0}, "b": {4: 1.0, 5: 1.0, 6: 1.0}})
    assert select_on_dev(rows, ["b", "a"], default="a") == "a"


def test_select_on_dev_needs_every_dev_round_and_a_listed_default():
    rows = _dev_rows({"a": {4: 1.0, 5: 1.0}, "b": {4: 1.0, 5: 1.0, 6: 1.0}})
    with pytest.raises(ValueError):
        select_on_dev(rows, ["a", "b"], default="a")
    with pytest.raises(ValueError):
        select_on_dev(_dev_rows({"b": {4: 1.0, 5: 1.0, 6: 1.0}}), ["b"], default="a")
