"""Fit the IS 2026-7 top-oil model to ETT-small OT and compare it with baselines (#123).

Protocol (fixed before any test-set number was seen):
- Chronological Informer split: 12 / 4 / 4 months of 30 days (``--full``), or a proportional 18 / 6 / 6 day
  split of the first ``--smoke-days`` days (smoke only, for the laptop).
- Fit on the train slice only. Free run from the first training OT, first 2 days of residuals dropped.
- Two tasks, both reported for val and test:
  A. free run: the physics model and the baselines get the loads (and the fitted ambient) but NO test OT.
     Persistence holds the last training OT; seasonal-naive repeats the last training day; linear
     regression on load; linear regression on load plus the same ambient basis (matched features).
  B. one-step ahead: each prediction for time t may use the observed OT at t-1 (persistence, physics step) or
     at t-24 h (seasonal naive). Linear regressions are memoryless, so they are the same as in task A.
- No hyperparameter was tuned on val or test. The load proxy (sum of |six features|) was chosen on train only.

Outputs (gitignored) go to ``--out``: metrics.csv, metrics.md, fit.json.
Usage:  python scripts/ett_thermal_fit.py --file ETTh1 --smoke-days 30
        python scripts/ett_thermal_fit.py --file ETTh1 --full --out outputs/ett/ETTh1-full
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.config import load_assumptions
from dtg.thermal import ett
from dtg.thermal.model import ThermalParams

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw" / "ett"
MANIFEST = ROOT / "data" / "ett" / "manifest.json"


def _rows(model: str, task: str, split: str, y: np.ndarray, yhat: np.ndarray) -> dict:
    return {"split": split, "task": task, "model": model, **ett.metrics(y, yhat)}


def _markdown(table: pd.DataFrame) -> str:
    cols = list(table.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for _, row in table.iterrows():
        cells = [f"{v:.4f}" if isinstance(v, float) else str(v) for v in row.tolist()]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def run(file_stem: str, smoke_days: int | None, out: Path) -> None:
    name = f"{file_stem}.csv"
    manifest = json.loads(MANIFEST.read_text())
    ett.verify_manifest(RAW_DIR, [name], MANIFEST)
    file_sha = next(f["sha256"] for f in manifest["files"] if f["name"] == name)
    df = ett.load_ett(RAW_DIR / name)
    dt_min = ett.step_minutes(df)
    spd = round(1440 / dt_min)
    if smoke_days is not None:
        if smoke_days % 5 != 0:
            raise SystemExit("--smoke-days must be a multiple of 5 (18/6/6 split)")
        df = df.iloc[: smoke_days * spd].reset_index(drop=True)
        unit = smoke_days // 5
        splits = ett.split_slices(len(df), spd, 3 * unit, unit, unit)
        mode = f"smoke-{smoke_days}d"
    else:
        splits = ett.split_slices(len(df), spd)
        mode = "full-informer"

    base = ThermalParams.from_config(load_assumptions())
    ot = df[ett.TARGET_COL].to_numpy(dtype=float)
    load = ett.load_magnitude(df)
    dates = pd.DatetimeIndex(df["date"])
    tr, va, te = splits["train"], splits["val"], splits["test"]

    fit = ett.fit_top_oil(ot[tr], load[tr], dates[tr], base, dt_min, spd)
    ambient_all = ett.ambient_proxy(fit, dates)

    # Task A: free run from the first training OT (no OT after the training split is read).
    free_path = ett.run_free(fit, load[: te.stop], dates[: te.stop], ot[0], base, dt_min)
    lr_load = ett.fit_linear(load[tr], ot[tr])
    basis_all = ett.ambient_basis(dates, fit.include_annual)[:, 1:]
    lr_matched = ett.fit_linear(np.column_stack([load[tr], basis_all[tr]]), ot[tr])

    rows: list[dict] = []
    for split_name, sl in (("val", va), ("test", te)):
        y = ot[sl]
        n = sl.stop - sl.start
        rows.append(_rows("physics_IS2026-7", "A_free_run", split_name, y, free_path[sl]))
        rows.append(
            _rows(
                "persistence_last_train",
                "A_free_run",
                split_name,
                y,
                ett.baseline_persistence_free(ot[tr], n),
            )
        )
        rows.append(
            _rows(
                "seasonal_naive_last_train_day",
                "A_free_run",
                split_name,
                y,
                ett.baseline_seasonal_naive_free(ot[tr], n, spd),
            )
        )
        rows.append(
            _rows(
                "linreg_load",
                "A_free_run",
                split_name,
                y,
                ett.predict_linear(lr_load, load[sl]),
            )
        )
        rows.append(
            _rows(
                "linreg_load_plus_ambient_basis",
                "A_free_run",
                split_name,
                y,
                ett.predict_linear(lr_matched, np.column_stack([load[sl], basis_all[sl]])),
            )
        )
        # Task B: one-step ahead from the observed OT at t-1 (physics) or t-24h (seasonal naive).
        prev = ot[sl.start - 1 : sl.stop - 1]
        rows.append(
            _rows(
                "physics_IS2026-7",
                "B_one_step",
                split_name,
                y,
                ett.run_one_step(fit, load[sl], dates[sl], prev, base, dt_min),
            )
        )
        rows.append(_rows("persistence_t_minus_1", "B_one_step", split_name, y, prev))
        rows.append(
            _rows(
                "seasonal_naive_t_minus_24h",
                "B_one_step",
                split_name,
                y,
                ot[sl.start - spd : sl.stop - spd],
            )
        )

    out.mkdir(parents=True, exist_ok=True)
    table = pd.DataFrame(rows)
    table.to_csv(out / "metrics.csv", index=False, float_format="%.6g")
    md = _markdown(table)
    (out / "metrics.md").write_text(md + "\n")
    summary = {
        "file": name,
        "mode": mode,
        "manifest_sha256": file_sha,
        "step_minutes": dt_min,
        "steps_per_day": spd,
        "rows_used": int(te.stop),
        "rows_in_file": int(len(df)),
        "splits": {
            k: [int(v.start), int(v.stop), str(dates[v.start]), str(dates[v.stop - 1])]
            for k, v in splits.items()
        },
        "load_proxy": "sum of |HUFL|,|HULL|,|MUFL|,|MULL|,|LUFL|,|LULL|",
        "fixed_from_profile": {
            "r_loss_ratio": base.r_loss_ratio,
            "k11": base.k11,
            "k22": base.k22,
            "tau_w_min": base.tau_w_min,
            "profile": base.profile,
        },
        "fit": {
            "rated_load_proxy_units": fit.phys.rated_load,
            "dtheta_or_k": fit.phys.dtheta_or_k,
            "tau_o_min": fit.phys.tau_o_min,
            "x_exp": fit.phys.x_exp,
            "ambient_coef": [float(c) for c in fit.ambient_coef],
            "ambient_terms": ["const", "cos_daily", "sin_daily"]
            + (["cos_annual", "sin_annual"] if fit.include_annual else []),
            "burn_steps": fit.burn_steps,
            "rmse_fit_c": fit.rmse_fit_c,
            "jacobian_cond": fit.jacobian_cond if np.isfinite(fit.jacobian_cond) else None,
            "converged": fit.converged,
            "at_bounds": list(fit.at_bounds),
            "n_iter": fit.n_iter,
            "start_costs": list(fit.start_costs),
        },
        "ambient_proxy_c_range": [float(ambient_all.min()), float(ambient_all.max())],
    }
    (out / "fit.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(md)
    print(
        f"fit: tau_o={fit.phys.tau_o_min:.1f} min, dtheta_or={fit.phys.dtheta_or_k:.2f} K, "
        f"x={fit.phys.x_exp:.3f}, rated_load_proxy={fit.phys.rated_load:.3f}, "
        f"cond(J)={fit.jacobian_cond:.3g}, converged={fit.converged}, at_bounds={list(fit.at_bounds)}"
    )
    print(f"wrote {out}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--file", default="ETTh1", choices=["ETTh1", "ETTh2", "ETTm1", "ETTm2"])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--smoke-days", type=int, help="laptop smoke: first N days of the file, proportional split"
    )
    group.add_argument("--full", action="store_true", help="full Informer split (Kaggle)")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    mode = f"smoke{args.smoke_days}d" if args.smoke_days else "full"
    out = args.out or (ROOT / "outputs" / "ett" / f"{args.file}-{mode}")
    run(args.file, args.smoke_days, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
