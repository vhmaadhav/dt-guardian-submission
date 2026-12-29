"""Generate the forecast validation report and plot; never hand-edit reported metrics."""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from dtg.forecasting.evaluation import train_evaluate


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run chronological forecast validation and write markdown/json/plot."
    )
    parser.add_argument(
        "--aci-gamma",
        type=float,
        default=None,
        help="Opt-in Adaptive Conformal Inference step size (for example 0.005).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("docs/validation"),
        help="Output directory for forecast.{md,json} and fig/forecast_week.png.",
    )
    args = parser.parse_args(argv)
    if args.aci_gamma is not None and (not math.isfinite(args.aci_gamma) or args.aci_gamma < 0.0):
        parser.error("--aci-gamma must be a finite non-negative float")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    started = time.perf_counter()
    scores, details, testing, band = train_evaluate(aci_gamma=args.aci_gamma)
    runtime = time.perf_counter() - started
    root = args.output_dir
    (root / "fig").mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(12, 4))
    # Hottest available holdout week, selected by ambient forecast; no test tuning.
    daily = testing.groupby(testing.index.normalize()).ambient_fc_c.mean()
    peak = daily.rolling(7).mean().idxmax()
    mask = (testing.index >= peak - pd.Timedelta(days=6)) & (testing.index < peak + pd.Timedelta(days=1))
    ax.plot(testing.index[mask], testing.target_kva[mask], label="Synthetic actual", lw=0.9)
    ax.plot(testing.index[mask], band[mask, 1], label="P50", lw=0.8)
    ax.fill_between(testing.index[mask], band[mask, 0], band[mask, 2], alpha=0.25, label="80% CQR interval")
    ax.set(ylabel="Uncontrolled net DT kVA", title="Hottest holdout week — synthetic loads")
    ax.legend()
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(root / "fig/forecast_week.png", dpi=150)
    plt.close(fig)
    lines = [
        "# Forecast validation (generated)",
        "",
        "**SYNTHETIC loads**, driven by committed Lucknow reanalysis. Not field validation.",
        "",
        "| Model | Coverage | Width kVA | Pinball | MAE kVA | MAPE % |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, s in scores.items():
        lines.append(
            f"| {name} | {s['coverage']:.4f} | {s['mean_width_kva']:.3f} | "
            f"{s['pinball']:.3f} | {s['mae_kva']:.3f} | {s['mape_pct']:.3f} |"
        )
    lines += [
        "",
        f"Training + evaluation runtime: {runtime:.2f} s.",
        "",
        "```json",
        json.dumps(details, indent=2),
        "```",
        "",
        "![Forecast band](fig/forecast_week.png)",
        "",
        "Three pooled direct LightGBM quantile models use lead time as a feature. This shares "
        "data across 96 horizons and avoids recursive error accumulation. Lag and rolling "
        "features use observations strictly before the origin. Whole target horizons stay "
        "inside their chronological split.",
        "",
        "CQR uses finite-sample score ranks and a rolling 30-day window. Each test day is "
        "predicted before its outcomes update calibration. Time dependence means nominal "
        "coverage is not a formal guarantee.",
    ]
    if args.aci_gamma is not None:
        lines += [
            "",
            f"`quantile_gbm_aci` additionally applies Adaptive Conformal Inference (Gibbs & Candès 2021, "
            f"`gamma={args.aci_gamma:g}`) over the rolling CQR scores, updating `alpha_t` online per "
            "day for online-updated long-run coverage; this is not a finite-window coverage guarantee.",
        ]
    regen_cmd = ".venv/bin/python scripts/eval_forecast.py"
    if args.aci_gamma is not None:
        regen_cmd += f" --aci-gamma {args.aci_gamma:g}"
    lines += [
        "",
        "Limitations: both summers come from the same synthetic generator; PV forecasts are "
        "perfect and EV requests are assumed booked in advance. Ambient forecasts contain "
        "configured AR(1) error. This does not establish accuracy on a real feeder. The plot "
        "is the hottest holdout week, not the 2024 heatwave used in training.",
        "",
        "API reference: https://lightgbm.readthedocs.io/en/stable/Python-API.html",
        "",
        f"Regenerate with `{regen_cmd}`.",
    ]
    (root / "forecast.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (root / "forecast.json").write_text(
        json.dumps({"scores": scores, "data": details}, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(scores, indent=2))
    print(f"runtime={runtime:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
