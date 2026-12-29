"""GEFCom2014 load track: data access, official protocol, pinball scoring and benchmark adapters (#117).

Protocol, as reproduced from the released data package (the numbers it is checked against are in
``docs/benchmarks/gefcom2014.md``):

- The package holds 15 rounds. Round ``k`` forecasts the calendar month of Task ``k`` (Task 1 = Oct 2010,
  Task 15 = Dec 2011). Round ``k`` receives the cumulative train files ``L1..Lk``. File ``Lk`` carries the
  actual load and the 25 station temperatures of month ``k-1``, so at round ``k`` every observation before the
  first hour of the target month is known and nothing after it is (asserted per round).
- Forecast-month temperatures are not released before the solution. Only the Task 15 solution file has them.
  The honest forecasters here therefore use temperature climatology from prior years, not the actual
  temperatures. The oracle variant uses actual temperatures and is labelled as such.
- Scored rounds are Tasks 4..15 (Jan to Dec 2011), the twelve weeks of the organisers'
  provisional leaderboard.
  Tasks 1..3 are released but not scored.
- Score: pinball loss averaged over the 99 quantiles 0.01..0.99 and over the hours of the month. The
  overall score is the mean of the monthly scores. Coverage is the share of hours inside the 0.10..0.90
  quantile band (nominal 80 %).

Adapters share one evaluation loop (:func:`evaluate`): ``seasonal_naive_official`` (the organisers' benchmark
file, same month last year at every quantile), ``seasonal_naive_364d`` (ours: last year's same weekday-aligned
hour with a year-over-year error spread), ``vanilla_mlr_scenarios`` (Hong's Vanilla model, arXiv:1603.01376
section 4.1), and ``lgbm_cqr_climatology`` (ours: the dispatcher's ``QuantileGBM`` trained on 99 levels, with
split conformal calibration per symmetric pair using ``dtg.forecasting.conformal``).
``lgbm_cqr_oracle_temperature``
uses actual future temperatures and is an upper bound, not a forecast.

Standard library, numpy, pandas and lightgbm only. Everything is deterministic (fixed seeds, one thread).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.config import load_assumptions
from dtg.forecasting.conformal import ConformalCalibrator
from dtg.forecasting.quantile_gbm import QuantileGBM

TAUS = np.arange(1, 100) / 100.0
N_QUANTILES = len(TAUS)
IDX_P10 = 9  # TAUS[9] == 0.10
IDX_P90 = 89  # TAUS[89] == 0.90
RELEASED_TASKS = tuple(range(1, 16))
SCORED_TASKS = tuple(range(4, 16))  # Jan to Dec 2011; weeks 1..12 of the official leaderboard
TEMP_COLUMNS = tuple(f"w{i}" for i in range(1, 26))
SOLUTION_SRC = 16  # the solution files are the (single) source of month 15's realised values and temperatures
CAL_DAYS = 365  # calibration window: the last full year released before the target month (see docs)
CAL_PAIRS = 49  # symmetric pairs (k/100, 1 - k/100), k = 1..49, plus the median

# Protocol (docs/benchmarks/gefcom2014.md, "Protocol"). Choices are made on DEV_TASKS only.
# Rounds 4, 5, 6 (Jan to Mar 2011) are dev rounds. Rounds 7 to 15 are test rounds, read only for reporting
# after the dev choices are fixed. The grid below is declared here, before the protocol run.
# CAL_DAYS = 365 and the categorical Vanilla coding are the pre-registered defaults. They were picked earlier
# on scored data (see docs). They are reported as a pre-registered row, not as a dev choice.
DEV_TASKS = (4, 5, 6)
TEST_TASKS = (7, 8, 9, 10, 11, 12, 13, 14, 15)
CAL_DAYS_CANDIDATES = (30, 90, 180, 365)  # calibration windows, days
VANILLA_CODINGS = ("categorical", "numeric")  # Vanilla coding candidates; categorical is the default
SCENARIO_YEARS = 10  # Vanilla: ten weather years before the target year
VANILLA_TRAIN_MONTHS = 24  # Vanilla: 24 months of load and temperature before the target month

# Published numbers, transcribed from Table 4 of arXiv:1603.01376 (the "Lasso" paper; authors and PDF not
# re-checked in this pass, and the values were extracted from text, see docs/benchmarks/gefcom2014.md).
# Month m (1..12, 2011) is Task m + 3.
LASSO_PAPER_TABLE4 = {
    "lasso": (9.88, 9.54, 7.97, 4.89, 5.96, 5.86, 7.66, 10.70, 6.28, 5.20, 6.38, 8.99),
    "vanilla": (11.94, 10.95, 8.57, 5.05, 7.37, 6.75, 9.60, 11.21, 5.81, 3.53, 6.06, 9.74),
    "recency": (12.13, 10.57, 8.38, 4.80, 7.11, 7.35, 9.38, 11.30, 5.65, 3.40, 5.93, 9.45),
    "bl": (16.42, 11.87, 9.37, 5.62, 7.74, 6.55, 9.14, 11.35, 6.51, 4.80, 6.97, 10.89),
    "vanilla_5y": (11.78, 11.24, 8.70, 5.67, 7.98, 6.48, 9.08, 11.36, 6.19, 4.53, 6.50, 10.29),
}
LASSO_PAPER_AVERAGE = {"lasso": 7.44, "vanilla": 8.05, "recency": 7.95, "bl": 8.94, "vanilla_5y": 8.32}
LASSO_PAPER_REF = "arXiv:1603.01376, GEFCom2014-L, 12 months of 2011 (text extraction; re-check the PDF)"
LEADERBOARD_REF = "GEFCom2014 Provisional_Leaderboard_V2.xlsx, sheet L-score-0 (weekly pinball per team)"


# ---------------------------------------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------------------------------------


def pinball(actual: np.ndarray, quantiles: np.ndarray) -> float:
    """Mean pinball loss over hours and the 99 quantiles. ``quantiles`` has shape (n_hours, 99)."""
    y = np.asarray(actual, dtype=float)
    q = np.asarray(quantiles, dtype=float)
    if y.ndim != 1 or q.shape != (y.size, N_QUANTILES):
        raise ValueError(
            f"expected actual (n,) and quantiles (n, {N_QUANTILES}), got {y.shape} and {q.shape}"
        )
    if not (np.isfinite(y).all() and np.isfinite(q).all()):
        raise ValueError("pinball needs finite actuals and forecasts")
    diff = y[:, None] - q
    return float(np.mean(np.maximum(TAUS * diff, (TAUS - 1.0) * diff)))


def pinball_at(y: float, q: float, tau: float) -> float:
    """Single-quantile pinball loss, used by the tests as an independent reference."""
    return max(tau * (y - q), (tau - 1.0) * (y - q))


# ---------------------------------------------------------------------------------------------------------
# Timestamps and labels
# ---------------------------------------------------------------------------------------------------------


def label_for(stamp: pd.Timestamp) -> str:
    """Package label of an hour-beginning stamp: ``M D YYYY H:00``, H = hour ending (1..24 written as 0)."""
    end = stamp + pd.Timedelta(hours=1)
    return f"{end.month}{end.day}{end.year} {end.hour}:00"


def _first_label_candidates(label: str) -> list[pd.Timestamp]:
    """The M and D fields are not zero-padded, so ``1112011`` may be 1 Nov or 11 Jan. Return both."""
    date_token, hour_token = label.split(" ")
    hour = int(hour_token.split(":")[0])
    year = int(date_token[-4:])
    prefix = date_token[:-4]
    out = []
    for month_len in (1, 2):
        day_len = len(prefix) - month_len
        if day_len not in (1, 2):
            continue
        try:
            end = pd.Timestamp(year=year, month=int(prefix[:month_len]), day=int(prefix[month_len:]))
        except ValueError:
            continue
        out.append(end + pd.Timedelta(hours=hour) - pd.Timedelta(hours=1))
    return out


def stamps_from_labels(labels: Sequence[str]) -> pd.DatetimeIndex:
    """Hourly stamps for a file's labels. The unique start that reproduces every label is accepted."""
    if not labels:
        raise ValueError("no labels")
    matches = []
    for start in _first_label_candidates(labels[0]):
        stamps = pd.date_range(start, periods=len(labels), freq="h")
        if all(label_for(s) == lab for s, lab in zip(stamps, labels, strict=True)):
            matches.append(stamps)
    if len(matches) != 1:
        raise ValueError(
            f"cannot resolve the timeline from first label {labels[0]!r} ({len(matches)} matches)"
        )
    return matches[0]


def _doy_pos(stamps: pd.DatetimeIndex) -> np.ndarray:
    """Position 0..365 of a stamp's month-day in a leap calendar, so Feb 29 has its own slot."""
    key = np.asarray(stamps.month) * 100 + np.asarray(stamps.day)
    return np.searchsorted(_LEAP_KEYS, key)


_LEAP_KEYS = np.array(
    [d.month * 100 + d.day for d in pd.date_range("2000-01-01", "2000-12-31", freq="D")], dtype=int
)


# ---------------------------------------------------------------------------------------------------------
# Data access
# ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Task:
    """One round. ``history`` holds only what was released before this round (rounds 1..number)."""

    number: int
    stamps: pd.DatetimeIndex  # hourly stamps of the target month
    actual: np.ndarray  # realised load of the target month
    history: pd.DataFrame  # columns load, temp; index = hourly stamps released by this round
    benchmark: np.ndarray  # the official naive benchmark file for this round, shape (n_hours, 99)

    @property
    def start(self) -> pd.Timestamp:
        return self.stamps[0]


def _read_xlsx_sheet(path: Path, sheet_name: str) -> dict[str, dict[str, str]]:
    """Read one sheet of a .xlsx file with the standard library. Returns {row number: {column: value}}."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    rel_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    with zipfile.ZipFile(path) as z:
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.iter(f"{ns}si"):
                strings.append("".join(t.text or "" for t in si.iter(f"{ns}t")))
        workbook = ET.fromstring(z.read("xl/workbook.xml"))
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        target = None
        for sheet in workbook.iter(f"{ns}sheet"):
            if sheet.get("name") == sheet_name:
                target = rels[sheet.get(f"{rel_ns}id")].lstrip("/")
                break
        if target is None:
            raise ValueError(f"sheet {sheet_name!r} not found in {path.name}")
        if not target.startswith("xl/"):
            target = "xl/" + target
        rows: dict[str, dict[str, str]] = {}
        for row in ET.fromstring(z.read(target)).iter(f"{ns}row"):
            cells = {}
            for cell in row.findall(f"{ns}c"):
                col = "".join(ch for ch in cell.get("r") if ch.isalpha())
                value = cell.find(f"{ns}v")
                if value is None:
                    inline = "".join(t.text or "" for t in cell.iter(f"{ns}t"))
                    cells[col] = inline
                elif cell.get("t") == "s":
                    cells[col] = strings[int(value.text)]
                else:
                    cells[col] = value.text
            rows[row.get("r")] = cells
    return rows


def read_leaderboard_load(path: Path) -> pd.DataFrame:
    """Published weekly pinball scores of every load-track team (index: team, columns: weeks 1..12).

    Team names are stripped of the trailing non-breaking spaces used in the workbook. Blank weeks are NaN.
    """
    rows = _read_xlsx_sheet(path, "L-score-0")
    header = rows["1"]
    week_cols = {col: int(name) for col, name in header.items() if name.isdigit()}
    records = {}
    for number, cells in rows.items():
        if number == "1" or "A" not in cells:
            continue
        team = cells["A"].replace("\xa0", " ").strip()
        records[team] = {
            week_cols[c]: float(v) for c, v in cells.items() if c in week_cols and v not in ("", None)
        }
    table = pd.DataFrame.from_dict(records, orient="index").reindex(columns=range(1, 13))
    table.index.name = "team"
    return table


def _read_train(path: Path) -> pd.DataFrame:
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    stamps = stamps_from_labels(raw["TIMESTAMP"].tolist())
    load = pd.to_numeric(raw["LOAD"].where(raw["LOAD"] != "", None))
    temps = raw[list(TEMP_COLUMNS)].apply(pd.to_numeric)
    if temps.isna().any().any():
        raise ValueError(f"{path.name}: missing station temperature")
    return pd.DataFrame({"load": load.to_numpy(float), "temp": temps.mean(axis=1).to_numpy()}, index=stamps)


def _read_solution(load_path: Path, temp_path: Path) -> pd.DataFrame:
    loads = pd.read_csv(load_path, dtype=str, keep_default_na=False)
    stamps = stamps_from_labels(loads["TIMESTAMP"].tolist())
    load = pd.to_numeric(loads["LOAD"]).to_numpy(float)
    temps_raw = pd.read_csv(temp_path, dtype=str, keep_default_na=False)
    temp_stamps = pd.to_datetime(temps_raw["date"], format="%m/%d/%Y") + pd.to_timedelta(
        temps_raw["hour"].astype(int) - 1, unit="h"
    )
    if len(temp_stamps) != len(stamps) or not np.array_equal(temp_stamps.to_numpy(), stamps.to_numpy()):
        raise ValueError("solution load and temperature files are not aligned")
    temp = temps_raw[list(TEMP_COLUMNS)].apply(pd.to_numeric).mean(axis=1).to_numpy()
    solution_loads_in_temp = pd.to_numeric(temps_raw["LOAD"]).to_numpy(float)
    if not np.allclose(solution_loads_in_temp, load):
        raise ValueError("solution load files disagree")
    return pd.DataFrame({"load": load, "temp": temp}, index=stamps)


class GefcomLoad:
    """The released load track, read from ``<root>`` (the ``Load`` folder of the data package)."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.frame = self._build_frame()

    def _build_frame(self) -> pd.DataFrame:
        pieces = []
        for k in RELEASED_TASKS:  # L_k releases month k-1; L_15 releases November 2011
            pieces.append(_with_src(_read_train(self._train_path(k)), k))
        solution = _read_solution(
            self.root / "Solution to Task 15" / "solution15_L.csv",
            self.root / "Solution to Task 15" / "solution15_L_temperature.csv",
        )
        pieces.append(_with_src(solution, SOLUTION_SRC))
        frame = pd.concat(pieces).sort_index()
        if frame.index.has_duplicates:
            raise ValueError("duplicate timestamps across released files")
        return frame

    def _train_path(self, k: int) -> Path:
        return self.root / f"Task {k}" / f"L{k}-train.csv"

    def task(self, number: int) -> Task:
        if number not in RELEASED_TASKS:
            raise ValueError(f"unknown task {number}")
        target_src = number + 1  # the file that releases this round's realised values
        target = self.frame.loc[self.frame["src"] == target_src]
        stamps = pd.DatetimeIndex(target.index)
        if stamps.empty or (stamps.to_series().diff().dropna() != pd.Timedelta(hours=1)).any():
            raise ValueError(f"task {number}: target month is not a contiguous hourly block")
        if not target["load"].notna().all():
            raise ValueError(f"task {number}: realised load missing")
        history = self.frame.loc[self.frame["src"] <= number, ["load", "temp"]]
        benchmark = _read_benchmark(self.root / f"Task {number}" / f"L{number}-benchmark.csv", stamps)
        task = Task(number, stamps, target["load"].to_numpy(float), history, benchmark)
        _assert_no_leakage(task)
        return task


def _with_src(frame: pd.DataFrame, src: int) -> pd.DataFrame:
    out = frame.copy()
    out["src"] = src
    return out


def _read_benchmark(path: Path, stamps: pd.DatetimeIndex) -> np.ndarray:
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    labels = raw["TIMESTAMP"].tolist()
    if [label_for(s) for s in stamps] != labels:
        raise ValueError(f"{path.name}: benchmark timestamps do not match the target month")
    values = raw.iloc[:, 2:].apply(pd.to_numeric).to_numpy(float)
    if values.shape != (len(stamps), N_QUANTILES):
        raise ValueError(f"{path.name}: expected 99 quantile columns")
    return values


def _assert_no_leakage(task: Task) -> None:
    """Every released observation precedes the target month, and the month itself is never released."""
    if task.history.empty:
        raise ValueError(f"task {task.number}: empty history")
    if not task.history.index.max() < task.start:
        raise AssertionError(f"task {task.number}: history reaches the target month (leakage)")
    if task.history.index.max() != task.start - pd.Timedelta(hours=1):
        raise AssertionError(f"task {task.number}: history does not end at the origin")


# ---------------------------------------------------------------------------------------------------------
# Climatology and features
# ---------------------------------------------------------------------------------------------------------


def climatology(temp: pd.Series, targets: pd.DatetimeIndex) -> np.ndarray:
    """Mean station temperature for each target hour, from prior years only (+-3 days, same hour).

    The grid is built from ``temp`` (released data only). A target in year Y uses years < Y, so it never
    sees the temperature of its own year or of the future. Returns NaN where no prior year exists.
    """
    years = np.asarray(temp.index.year)
    y0 = int(years.min())
    n_years = int(years.max()) - y0 + 1
    grid = np.full((n_years, 366, 24), np.nan)
    grid[years - y0, _doy_pos(temp.index), np.asarray(temp.index.hour)] = temp.to_numpy(float)
    padded = np.pad(grid, ((0, 0), (3, 3), (0, 0)), constant_values=np.nan)
    window = np.stack([padded[:, 3 + s : 3 + s + 366, :] for s in range(-3, 4)])
    sums = np.nansum(window, axis=0)
    counts = np.sum(~np.isnan(window), axis=0)
    smooth = np.divide(sums, counts, out=np.full(sums.shape, np.nan), where=counts > 0)
    pos = _doy_pos(targets)
    hour = np.asarray(targets.hour)
    out = np.full(len(targets), np.nan)
    for year in np.unique(targets.year):
        prior = min(int(year) - y0, n_years)
        if prior <= 0:
            continue
        block = smooth[:prior]
        s = np.nansum(block, axis=0)
        c = np.sum(~np.isnan(block), axis=0)
        mean = np.divide(s, c, out=np.full(s.shape, np.nan), where=c > 0)
        sel = np.asarray(targets.year == year)
        out[sel] = mean[pos[sel], hour[sel]]
    return out


def _lgbm_features(stamps: pd.DatetimeIndex, load: pd.Series, temp: np.ndarray) -> pd.DataFrame:
    """Calendar, climatological temperature and year-earlier load. Nothing observed at or after the origin."""
    x = pd.DataFrame(
        {
            "hour": np.asarray(stamps.hour, dtype=float),
            "dow": np.asarray(stamps.day_of_week, dtype=float),
            "month": np.asarray(stamps.month, dtype=float),
            "doy": _doy_pos(stamps).astype(float),
            "temp_c": np.asarray(temp, dtype=float),
        }
    )
    for days in (364, 728):
        x[f"load_lag_{days}d"] = load.reindex(stamps - pd.Timedelta(days=days)).to_numpy(float)
    return x


def _vanilla_design(stamps: pd.DatetimeIndex, temp: np.ndarray, coding: str = "categorical") -> np.ndarray:
    """Design matrix of Vanilla, equations (10)-(11) of arXiv:1603.01376.

    ``categorical`` codes MoY, DoW and HoD as indicator sets (baseline dropped), with the DoW x HoD term as
    indicator products and the temperature polynomial interacted with each indicator set. This is the coding
    that comes closest to the published monthly Vanilla scores (mean 8.23 against the paper's 8.05 on the
    12 months, so it is not an exact reproduction; see docs/benchmarks/gefcom2014.md). ``numeric`` takes the
    printed equations literally, MoY 1..12, DoW 1..7 (Sunday = 1), HoD 1..24 as linear terms. It is kept as a
    sensitivity, not as the Vanilla adapter.
    """
    t = np.asarray(temp, dtype=float)
    t_terms = [t, t**2, t**3]
    ones = np.ones_like(t)
    if coding == "numeric":
        moy = np.asarray(stamps.month, dtype=float)
        dow = ((np.asarray(stamps.day_of_week) + 1) % 7 + 1).astype(float)
        hod = (np.asarray(stamps.hour) + 1).astype(float)
        cols = [ones, moy, dow, hod, dow * hod, *t_terms]
        cols += [term * moy for term in t_terms] + [term * hod for term in t_terms]
        return np.column_stack(cols)
    if coding != "categorical":
        raise ValueError(f"unknown Vanilla coding {coding!r}")
    moy = _indicators(np.asarray(stamps.month), range(1, 13))
    dow = _indicators(np.asarray(stamps.day_of_week), range(7))
    hod = _indicators(np.asarray(stamps.hour), range(24))
    dow_hod = np.einsum("ni,nj->nij", dow, hod).reshape(len(t), -1)
    cols = [ones[:, None], moy, dow, hod, dow_hod]
    cols += [term[:, None] for term in t_terms]
    cols += [term[:, None] * moy for term in t_terms]
    cols += [term[:, None] * hod for term in t_terms]
    return np.hstack(cols)


def _indicators(values: np.ndarray, levels: range) -> np.ndarray:
    """Indicator columns for every level except the first (the baseline)."""
    return np.column_stack([(values == level).astype(float) for level in list(levels)[1:]])


# ---------------------------------------------------------------------------------------------------------
# Adapters
# ---------------------------------------------------------------------------------------------------------


class SeasonalNaiveOfficial:
    """The organisers' benchmark file for each round: same month last year, same value at every quantile."""

    name = "seasonal_naive_official"

    def forecast(self, task: Task) -> np.ndarray:
        return task.benchmark


class VanillaScenario:
    """Hong's Vanilla model (arXiv:1603.01376 section 4.1, eq. 10-11), 24 months of training.

    Ten weather scenarios are the same calendar hours in the ten prior years. Each scenario is pushed through
    the fitted regression, and the 99 quantiles are the empirical quantiles of the ten forecasts.
    ``coding="numeric"`` is the literal linear reading of the printed equations, reported as a sensitivity.
    """

    def __init__(self, coding: str = "categorical"):
        self.coding = coding
        self.name = "vanilla_mlr_scenarios" if coding == "categorical" else "vanilla_numeric_sensitivity"

    def forecast(self, task: Task) -> np.ndarray:
        hist = task.history
        window_start = task.start - pd.DateOffset(months=VANILLA_TRAIN_MONTHS)
        fit = hist[(hist.index >= window_start) & (hist.index < task.start)].dropna()
        design = _vanilla_design(fit.index, fit["temp"], self.coding)
        beta, *_ = np.linalg.lstsq(design, fit["load"], rcond=None)
        scenario_loads = []
        for back in range(1, SCENARIO_YEARS + 1):
            shifted = task.stamps - pd.DateOffset(years=back)
            temp = hist["temp"].reindex(shifted).to_numpy(float)
            if not np.isfinite(temp).all():
                raise ValueError(f"task {task.number}: weather scenario {back} years back is incomplete")
            scenario_loads.append(_vanilla_design(task.stamps, temp, self.coding) @ beta)
        sample = np.column_stack(scenario_loads)
        return np.quantile(sample, TAUS, axis=1).T


class LightGBMCQR:
    """Ours: the dispatcher's ``QuantileGBM`` on 99 levels, with split conformal calibration (CQR).

    Per round two fits are made with the same class, hyperparameters and ``forecasting`` config block as the
    dispatcher (``config/assumptions.yaml``). Model A is trained on data before
    ``start - calibration_days`` and
    gives the calibration residuals on the last ``calibration_days`` released. Model B is trained on
    all released
    loads and gives the forecast. Each pair (k/100, 1-k/100) is corrected by
    :class:`dtg.forecasting.conformal.ConformalCalibrator` (alpha = 2k/100), and the output is
    re-sorted so the
    quantiles never cross.

    ``oracle_frame`` (the full released frame) is passed only by the oracle variant, which then
    reads the actual
    temperatures of the target month. The default variant never sees them.
    """

    def __init__(
        self,
        oracle_frame: pd.DataFrame | None = None,
        cfg: dict | None = None,
        calibration_days: int = CAL_DAYS,
    ):
        self.oracle_frame = oracle_frame
        self.cfg = load_assumptions() if cfg is None else cfg
        self.calibration_days = int(calibration_days)
        self.name = "lgbm_cqr_oracle_temperature" if oracle_frame is not None else "lgbm_cqr_climatology"

    def forecast(self, task: Task) -> np.ndarray:
        hist = task.history
        if self.oracle_frame is None:
            temp_hist = climatology(hist["temp"], hist.index)
            temp_target = climatology(hist["temp"], task.stamps)
        else:
            temp_hist = hist["temp"].to_numpy(float)
            temp_target = self.oracle_frame.loc[task.stamps, "temp"].to_numpy(float)
        load = hist["load"].to_numpy(float)
        x_hist = _lgbm_features(hist.index, hist["load"], temp_hist)
        known = hist["load"].notna().to_numpy()
        cal_start = task.start - pd.Timedelta(days=self.calibration_days)
        before_cal = known & (hist.index < cal_start)
        in_cal = known & (hist.index >= cal_start) & (hist.index < task.start)
        if in_cal.sum() < 24 * self.calibration_days // 2:
            raise ValueError(f"task {task.number}: too few calibration hours")

        model_a = QuantileGBM(cfg=self.cfg, levels=TAUS).fit(
            _training_table(x_hist[before_cal], load[before_cal])
        )
        raw_cal = model_a.raw(x_hist[in_cal])
        y_cal = load[in_cal]
        calibrators = []
        for k in range(1, CAL_PAIRS + 1):
            cal = ConformalCalibrator(alpha=2 * k / 100.0, window=int(in_cal.sum()))
            cal.update(y_cal, raw_cal[:, k - 1], raw_cal[:, N_QUANTILES - k])
            calibrators.append(cal)

        model_b = QuantileGBM(cfg=self.cfg, levels=TAUS).fit(_training_table(x_hist[known], load[known]))
        x_target = _lgbm_features(task.stamps, hist["load"], temp_target)
        raw = model_b.raw(x_target)
        out = np.empty_like(raw)
        for k, cal in enumerate(calibrators, start=1):
            band = cal.apply(raw[:, k - 1], raw[:, CAL_PAIRS], raw[:, N_QUANTILES - k])
            out[:, k - 1] = band[:, 0]
            out[:, N_QUANTILES - k] = band[:, 2]
        out[:, CAL_PAIRS] = raw[:, CAL_PAIRS]
        return np.sort(np.maximum(out, 0.0), axis=1)


class SeasonalNaive364:
    """Ours: a simple probabilistic seasonal naive baseline, with no temperature and no fitting.

    The median is the load of the same hour 364 days earlier (same weekday). The 99 quantiles add
    the empirical
    quantiles of the year-over-year differences released in the ``CAL_DAYS`` before the target month.
    """

    name = "seasonal_naive_364d"

    def forecast(self, task: Task) -> np.ndarray:
        load = task.history["load"]
        lag = load.reindex(task.stamps - pd.Timedelta(days=364)).to_numpy(float)
        if not np.isfinite(lag).all():
            raise ValueError(f"task {task.number}: last year's load is missing for the target month")
        window_start = task.start - pd.Timedelta(days=CAL_DAYS)
        recent = load.loc[(load.index >= window_start) & (load.index < task.start)]
        year_ago = load.reindex(recent.index - pd.Timedelta(days=364)).to_numpy(float)
        diff = recent.to_numpy(float) - year_ago
        diff = diff[np.isfinite(diff)]
        if diff.size < 24 * CAL_DAYS // 2:
            raise ValueError(f"task {task.number}: too few year-over-year differences")
        spread = np.quantile(diff, TAUS)
        return np.maximum(lag[:, None] + spread[None, :], 0.0)


def _training_table(x: pd.DataFrame, y: np.ndarray) -> pd.DataFrame:
    return x.assign(target_kva=y)


# ---------------------------------------------------------------------------------------------------------
# Evaluation loop
# ---------------------------------------------------------------------------------------------------------


def evaluate(method, tasks: Sequence[Task]) -> list[dict]:
    """Run one adapter over rounds and score each month. Every adapter sees only ``task.history``.

    ``coverage80`` is the share of hours inside the 0.10..0.90 quantile band (nominal 0.80).
    """
    rows = []
    for task in tasks:
        if not task.history.index.max() < task.start:
            raise AssertionError(f"task {task.number}: history reaches the target month")
        forecast = method.forecast(task)
        inside = (task.actual >= forecast[:, IDX_P10]) & (task.actual <= forecast[:, IDX_P90])
        rows.append(
            {
                "method": method.name,
                "task": task.number,
                "month": task.start.strftime("%Y-%m"),
                "n_hours": len(task.stamps),
                "pinball": pinball(task.actual, forecast),
                "coverage80": float(inside.mean()),
            }
        )
    return rows


def select_on_dev(rows: Sequence[dict], candidates: Sequence[str], default: str) -> str:
    """Pick one candidate by mean pinball over the DEV_TASKS rounds only.

    Rows from any other round are ignored, so a test-round score can never change the choice.
    The candidate with
    the lowest mean dev pinball wins. If the default ties with the best, the default is kept. Every candidate
    needs a score on every dev round, otherwise this raises.
    """
    if default not in candidates:
        raise ValueError(f"default {default!r} must be one of the candidates")
    means: dict[str, float] = {}
    for name in candidates:
        dev_values = [r["pinball"] for r in rows if r["method"] == name and r["task"] in DEV_TASKS]
        if sorted({r["task"] for r in rows if r["method"] == name and r["task"] in DEV_TASKS}) != list(
            DEV_TASKS
        ):
            raise ValueError(f"{name}: needs a dev score for every dev round {DEV_TASKS}")
        means[name] = float(np.mean(dev_values))
    best = min(means.values())
    if means[default] == best:
        return default
    return min(candidates, key=lambda name: (means[name], name))
