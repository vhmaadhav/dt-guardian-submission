"""Score the chosen oil model once on the sealed 30 %. Rules: docs/benchmarks/dtm-thermal.md. Kaggle only."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.config import load_assumptions
from dtg.thermal import dtm
from dtg.thermal.model import ThermalParams

CHOSEN = ("rated_kva", "tau_min", "offset_k")
RIVALS = ("start held", "same time yesterday", "regression", "regression + time of day")


def day_interval(diff: np.ndarray, origin: pd.DatetimeIndex, draws: int = 10_000) -> list[float]:
    """95 % interval of the mean difference, resampling whole days."""
    groups = pd.Series(diff).groupby(origin.normalize().to_numpy())
    total, count = groups.sum().to_numpy(), groups.count().to_numpy()
    pick = np.random.default_rng(0).integers(0, len(total), (draws, len(total)))
    means = total[pick].sum(axis=1) / count[pick].sum(axis=1)
    return [float(v) for v in np.percentile(means, [2.5, 97.5])]


def score(folder: Path) -> dict:
    base = ThermalParams.from_config(load_assumptions())
    r = base.r_loss_ratio
    fixed = {"offset_k": 0.0, "sun_k": 0.0, "dtheta_or_k": base.delta_theta_or_k}
    df, (_, val_end) = dtm.load(folder, open_holdout=True)
    # Cleaned apart, so no holdout reading can reach the training part through smoothing or gap filling.
    train = dtm.windows(dtm.clean(df[df.index < val_end]))
    test = dtm.windows(dtm.clean(df[df.index >= val_end]))
    fit = dtm.fit_physics(train, r, CHOSEN, fixed)
    no_load = [replace(w, kva=np.zeros_like(w.kva)) for w in (train, test)]
    fit0 = dtm.fit_physics(no_load[0], r, ("tau_min", "offset_k"), fixed)
    pred = {
        "physics + sensor offset": dtm.simulate(fit.vector, test, r),
        "same model without load": dtm.simulate(fit0.vector, no_load[1], r),
        "start held": np.repeat(test.start[:, None], dtm.HORIZON, 1),
        "same time yesterday": test.yesterday,
        "regression": dtm.regression(train, test, False),
        "regression + time of day": dtm.regression(train, test, True),
        "boosted trees": dtm.boosted(train, test),
    }
    err = {k: np.abs(p - test.oil).mean(axis=1) for k, p in pred.items()}
    ours = err["physics + sensor offset"]
    diff = {
        k: {"mean": float((ours - e).mean()), "interval": day_interval(ours - e, test.origin)}
        for k, e in err.items()
        if k != "physics + sensor offset"
    }
    p = pred["physics + sensor offset"]
    tau = fit.values["tau_min"]
    beats = {k: diff[k]["interval"][1] < 0 for k in (*RIVALS, "same model without load")}
    month = test.origin.to_period("M").astype(str)
    return {
        "holdout": [str(test.origin.min()), str(test.origin.max())],
        "forecasts": {"train": len(train), "holdout": len(test), "holdout_days": len(set(test.origin.date))},
        "fit": {"values": fit.values, "converged": fit.converged, "at_bounds": list(fit.at_bounds)},
        "mae_c": {k: float(e.mean()) for k, e in err.items()},
        "ours": {
            "rmse_c": float(np.sqrt(((p - test.oil) ** 2).mean())),
            "bias_c": float((p - test.oil).mean()),
            "p95_abs_error_c": float(np.percentile(np.abs(p - test.oil), 95)),
            "mae_by_month": {m: float(ours[month == m].mean()) for m in sorted(set(month))},
        },
        "ours_minus_other": diff,
        "rules": {
            "A_predicts": bool(len(test) >= 100 and ours.mean() <= 2.0 and all(beats[k] for k in RIVALS)),
            "B_load_visible": bool(beats["same model without load"]),
            "C_physical_values": bool(fit.converged and not fit.at_bounds and 90 <= tau <= 300),
        },
        "holdout_ranges": {
            k: [float(v) for v in np.percentile(getattr(test, k), [0, 50, 100])]
            for k in ("oil", "ambient", "kva")
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = score(dtm.find_data())
    args.out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, indent=2)
    (args.out / "holdout.json").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
