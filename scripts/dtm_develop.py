"""Compare model versions on the unsealed data with expanding-window folds. Holdout not read. KAGGLE ONLY.

Each fold trains on everything before a month and predicts that month, 24 h at a time.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from dtg.config import load_assumptions
from dtg.thermal import dtm
from dtg.thermal.model import ThermalParams

VERSIONS = {  # name: free parameters. The rest stay at the fixed values below.
    "physics: load + ambient": ("rated_kva", "tau_min"),
    "physics + sensor offset": ("rated_kva", "tau_min", "offset_k"),
    "physics + sun": ("rated_kva", "tau_min", "sun_k"),
    "physics + sun + offset": ("rated_kva", "tau_min", "offset_k", "sun_k"),
    "physics + sun, free rated rise": ("rated_kva", "tau_min", "sun_k", "dtheta_or_k"),
}


def main() -> None:
    base = ThermalParams.from_config(load_assumptions())
    fixed = {"offset_k": 0.0, "sun_k": 0.0, "dtheta_or_k": base.delta_theta_or_k}
    df, (train_end, val_end) = dtm.load(dtm.find_data())
    grid = dtm.clean(df)
    w = dtm.windows(grid)
    print("R", base.r_loss_ratio, "rated rise", base.delta_theta_or_k, "| grid share present")
    print(grid.notna().mean().round(3).to_dict(), "| windows", len(w))
    month = w.origin.to_period("M")
    print(month.value_counts().sort_index().to_dict())
    errors: dict[str, list[np.ndarray]] = {}
    for m in sorted(set(month))[2:]:
        # A training window must end before the test month starts.
        tr = w.take(w.origin + pd.Timedelta(hours=24) <= m.start_time)
        te = w.take(month == m)
        if len(tr) < 40 or len(te) < 8:
            print("skip", m, len(tr), len(te))
            continue
        pred = {
            "start held": np.repeat(te.start[:, None], dtm.HORIZON, 1),
            "same time yesterday": te.yesterday,
            "regression": dtm.regression(tr, te, False),
            "regression + time of day": dtm.regression(tr, te, True),
            "boosted trees": dtm.boosted(tr, te),
        }
        for name, free in VERSIONS.items():
            fit = dtm.fit_physics(tr, base.r_loss_ratio, free, fixed)
            pred[name] = dtm.simulate(fit.vector, te, base.r_loss_ratio)
            shown = {k: round(fit.values[k], 2) for k in free}
            print(m, name, shown, "converged" if fit.converged else "NOT converged", fit.at_bounds)
        for name, p in pred.items():
            errors.setdefault(name, []).append(np.abs(p - te.oil).mean(axis=1))
        print(m, "windows", len(tr), len(te), {k: round(float(v[-1].mean()), 2) for k, v in errors.items()})
    print("\nMAE over all folds (degC)")
    for name, e in sorted(errors.items(), key=lambda kv: np.concatenate(kv[1]).mean()):
        print(f"{np.concatenate(e).mean():6.2f}  {name}")


if __name__ == "__main__":
    main()
