"""Forecast a real transformer's load with the controller's own forecaster, once. Kaggle only.

Rules: docs/benchmarks/real-claims.md, part E.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.config import load_assumptions, value
from dtg.forecasting.evaluation import examples, metrics
from dtg.forecasting.features import origin_features
from dtg.forecasting.quantile_gbm import QuantileGBM
from dtg.thermal import dtm

DAY = pd.Timedelta(days=1)


def history(readings: pd.DataFrame) -> pd.DataFrame:
    """Cleaned data in the forecaster's format. The ambient "forecast" is the last 24 h repeated."""
    grid = dtm.clean(readings).tz_localize("Asia/Kolkata")
    out = pd.DataFrame({"kva": grid.kva, "ambient_c": grid.ambient})
    out["ambient_fc_c"] = out.ambient_c.shift(96)
    out["pv_fc_kw"], out["ev_request_count"] = 0.0, 0.0
    return out[out.kva.notna()]


def daily(hist: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> list[pd.DataFrame]:
    """One table per complete day in [start, end) that also has the same time yesterday."""
    days = []
    for t in pd.date_range(start.normalize(), end, freq="D"):
        future = hist.loc[t : t + DAY - pd.Timedelta(minutes=15)]
        if t < start or t + DAY > end or len(future) != 96:
            continue
        x = origin_features(hist, t, future)
        if x.lag_1_day.notna().all():
            days.append(x.assign(target_kva=future.kva.to_numpy()))
    return days


def interval(diff: np.ndarray) -> list[float]:
    pick = np.random.default_rng(0).integers(0, len(diff), (10_000, len(diff)))
    return [float(v) for v in np.percentile(diff[pick].mean(axis=1), [2.5, 97.5])]


def score(folder: Path) -> dict:
    cfg = load_assumptions()
    raw, (_, cut) = dtm.load(folder, open_holdout=True)
    # Cleaned apart, then joined: no holdout reading can reach the training part.
    before, after = history(raw[raw.index < cut]), history(raw[raw.index >= cut])
    hist = pd.concat([before, after])
    past_days = before.index.normalize().unique()
    cal_start = past_days[int(len(past_days) * 0.75)]
    training = examples(
        before, before[before.index < cal_start], int(value(cfg, "forecasting.origin_stride"))
    )
    calibration = daily(before, cal_start, before.index[-1])
    test = daily(hist, after.index[0], hist.index[-1])

    model = QuantileGBM(hist, cfg).fit(training)
    model.calibrate(pd.concat(calibration))
    train_load = before.kva[before.index < cal_start]
    profile = train_load.groupby(train_load.index.hour * 4 + train_load.index.minute // 15).mean().to_numpy()
    bands, actual, err = [], [], {"ours": [], "same time yesterday": [], "average day": []}
    for day in test:
        y = day.target_kva.to_numpy()
        b = model.raw(day.drop(columns="target_kva"))
        band = model.calibrator.apply(b[:, 0], b[:, 1], b[:, 2])
        model.calibrator.update(y, b[:, 0], b[:, 2])  # only after the day has been forecast
        bands.append(band)
        actual.append(y)
        err["ours"].append(np.abs(band[:, 1] - y).mean())
        err["same time yesterday"].append(np.abs(day.lag_1_day.to_numpy() - y).mean())
        err["average day"].append(np.abs(profile - y).mean())
    e = {k: np.array(v) for k, v in err.items()}
    ours = metrics(np.concatenate(actual), np.vstack(bands))
    diff = {
        k: {"mean": float((e["ours"] - v).mean()), "interval": interval(e["ours"] - v)}
        for k, v in e.items()
        if k != "ours"
    }
    return {
        "days": {"calibration": len(calibration), "test": len(test)},
        "training_rows": len(training),
        "test_span": [str(test[0].index[0]), str(test[-1].index[-1])],
        "mean_load_kva": float(np.concatenate(actual).mean()),
        "mae_kva": {k: float(v.mean()) for k, v in e.items()},
        "ours": ours,
        "ours_minus_other": diff,
        "rules": {
            "E1_better_than_simple": bool(
                len(test) >= 40 and all(d["interval"][1] < 0 for d in diff.values())
            ),
            "E2_honest_band": bool(0.70 <= ours["coverage"] <= 0.90),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    text = json.dumps(score(dtm.find_data()), indent=2)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "load.json").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
