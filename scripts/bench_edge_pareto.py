"""Benchmark local single-thread latency & model size alongside Mathura Kaggle reference rows.

Usage:
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONPATH=src .venv/bin/python \\
        scripts/bench_edge_pareto.py --out outputs/edge_pareto
"""

from __future__ import annotations

import os

# Pin BLAS/OpenMP threads before importing numpy/pandas/lightgbm so local timings stay single-threaded.
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

import argparse
import csv
import json
import pickle
import platform
import re
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from dtg.forecasting import neighbourhood as nb
from dtg.forecasting import outage_risk as risk

DEFAULT_REF_DIR = Path("docs/validation/up-forecaster-ebc6fcc")


def _parse_mathura_references(ref_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read committed Mathura accuracy and speed references without hardcoding numbers."""
    mathura_path = ref_dir / "mathura.json"
    speed_path = ref_dir / "mathura_speed.txt"
    mathura = json.loads(mathura_path.read_text(encoding="utf-8"))
    speed_text = speed_path.read_text(encoding="utf-8")

    m_ours_speed = re.search(
        r"SPEED ours, one thread:\s*([0-9.]+)\s*s,\s*model file\s*([0-9.]+)\s*MB", speed_text
    )
    m_chronos_speed = re.search(r"SPEED chronos-2, one thread:\s*([0-9.]+)\s*s", speed_text)
    m_chronos_size = re.search(r"amazon/chronos-2 weights\s*([0-9.]+)\s*MB", speed_text)
    m_chronos_batch = re.search(
        r"amazon/chronos-2\s*\(\d+,\s*\d+,\s*\d+\)\s*\d+\s*s,\s*([0-9.]+)\s*s per forecast", speed_text
    )
    m_timesfm_batch = re.search(
        r"google/timesfm-2\.5-200m-pytorch\s*\(\d+,\s*\d+,\s*\d+\)\s*\d+\s*s,\s*([0-9.]+)\s*s per forecast",
        speed_text,
    )

    if not (m_ours_speed and m_chronos_speed and m_chronos_size):
        raise ValueError(f"failed to parse expected single-thread reference lines from {speed_path}")

    err = mathura["error_percent"]
    cov = mathura["band_holds"]
    rows: list[dict[str, Any]] = [
        {
            "source": f"mathura_kaggle_ref ({mathura_path.name} + {speed_path.name})",
            "model": "NeighbourhoodForecaster (ours)",
            "scope": "sealed Mathura (1804 forecasts, 1-thread)",
            "mathura_wape_pct": err["ours"],
            "mathura_band_coverage": cov["ours"],
            "latency_ms_median": float(m_ours_speed.group(1)) * 1000.0,
            "latency_ms_p95": None,
            "model_size_mb": float(m_ours_speed.group(2)),
            "pickle_size_mb": None,
            "notes": "Single-thread timing and LightGBM text model size from mathura_speed.txt.",
        },
        {
            "source": f"mathura_kaggle_ref ({mathura_path.name} + {speed_path.name})",
            "model": "amazon/chronos-2",
            "scope": "sealed Mathura (1804 forecasts, 1-thread)",
            "mathura_wape_pct": err["amazon/chronos-2"],
            "mathura_band_coverage": cov["amazon/chronos-2"],
            "latency_ms_median": float(m_chronos_speed.group(1)) * 1000.0,
            "latency_ms_p95": None,
            "model_size_mb": float(m_chronos_size.group(1)),
            "pickle_size_mb": None,
            "notes": (
                f"Batch throughput: {m_chronos_batch.group(1)} s/forecast."
                if m_chronos_batch
                else "Single-thread timing from mathura_speed.txt."
            ),
        },
        {
            "source": f"mathura_kaggle_ref ({mathura_path.name} + {speed_path.name})",
            "model": "google/timesfm-2.5-200m-pytorch",
            "scope": "sealed Mathura (1804 forecasts, NO 1-thread timing)",
            "mathura_wape_pct": err["google/timesfm-2.5-200m-pytorch"],
            "mathura_band_coverage": cov["google/timesfm-2.5-200m-pytorch"],
            "latency_ms_median": None,
            "latency_ms_p95": None,
            "model_size_mb": None,
            "pickle_size_mb": None,
            "notes": (
                "CAVEAT: No single-thread speed or weight-size line committed in mathura_speed.txt"
                + (
                    f" (batch throughput only: {m_timesfm_batch.group(1)} s/forecast)."
                    if m_timesfm_batch
                    else "."
                )
            ),
        },
    ]

    for rule_name in ("blend of recent days", "average of last 7 days", "same time yesterday"):
        rows.append(
            {
                "source": f"mathura_kaggle_ref ({mathura_path.name})",
                "model": rule_name,
                "scope": "sealed Mathura baseline (point only)",
                "mathura_wape_pct": err[rule_name],
                "mathura_band_coverage": None,
                "latency_ms_median": None,
                "latency_ms_p95": None,
                "model_size_mb": 0.0,
                "pickle_size_mb": 0.0,
                "notes": "Zero-parameter heuristic baseline; no speed measurement in mathura_speed.txt.",
            }
        )

    meta = {
        "forecasts": mathura["forecasts"],
        "days": mathura["days"],
        "span": mathura["span"],
        "mathura_json": str(mathura_path),
        "mathura_speed_txt": str(speed_path),
    }
    return rows, meta


def _synthetic_load_series(days: int = 45, seed: int = 7) -> nb.Series:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-01", periods=days * nb.DAY, freq="15min")
    hour = (idx.hour + idx.minute / 60.0).to_numpy(dtype=float)
    shape = 0.25 + 0.35 * np.exp(-(((hour - 20.0) / 2.2) ** 2)) + 0.12 * np.exp(-(((hour - 8.0) / 1.5) ** 2))
    drift = np.repeat(np.exp(np.cumsum(rng.normal(0.0, 0.04, days))), nb.DAY)
    noise = np.exp(rng.normal(0.0, 0.15, len(idx)))
    return nb.Series(shape * drift * noise, idx[0])


def _synthetic_outage_series(days: int = 45, seed: int = 11) -> tuple[np.ndarray, pd.Timestamp]:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-01", periods=days * risk.DAY, freq="15min")
    slot = np.arange(len(idx)) % risk.DAY
    base_prob = np.where((slot >= 52) & (slot < 64), 0.35, 0.06)
    out = (rng.random(len(idx)) < base_prob).astype(float)
    return out, idx[0]


def _benchmark_local(days: int = 45, repeats: int = 30) -> list[dict[str, Any]]:
    """Run synthetic local single-thread timing (< 10 s on laptop CPU)."""
    s = _synthetic_load_series(days=days)
    all_at = nb.origins(s, every=24)
    split = int(len(all_at) * 0.7)
    train_at, test_at = all_at[:split], all_at[split:]
    if len(test_at) == 0:
        raise ValueError("synthetic load series too short for train/test split")

    nb_model = nb.NeighbourhoodForecaster(rounds=200, threads=1).fit([(s, train_at)])
    nb_tree_mb = sum(len(t.model_to_string()) for ts in nb_model.trees.values() for t in ts) / 1e6
    nb_pickle_mb = len(pickle.dumps(nb_model)) / 1e6

    eval_idx = [int(test_at[i % len(test_at)]) for i in range(repeats)]
    # Warm up.
    for a in eval_idx[:3]:
        nb_model.predict(s, np.array([a]))

    nb_ms: list[float] = []
    for a in eval_idx:
        t0 = time.perf_counter()
        nb_model.predict(s, np.array([a]))
        nb_ms.append((time.perf_counter() - t0) * 1000.0)

    # NeighbourhoodForecaster + OnlineConformalBand (predict + causal calibrate + observe update).
    cal = nb.OnlineConformalBand(alpha=0.20, gamma=0.05, window=256)
    # Warm up ACI on strictly earlier origins.
    for a in train_at[-4:]:
        raw_prev = nb_model.predict(s, np.array([int(a)]))[0]
        cal.update(raw_prev, nb.target(s, np.array([int(a)]))[0])
    aci_ms: list[float] = []
    for a in eval_idx:
        y_a = nb.target(s, np.array([a]))[0]
        t0 = time.perf_counter()
        raw_a = nb_model.predict(s, np.array([a]))[0]
        _ = cal.calibrate(raw_a)
        aci_ms.append((time.perf_counter() - t0) * 1000.0)
        cal.update(raw_a, y_a)
    aci_pickle_mb = len(pickle.dumps((nb_model, cal))) / 1e6

    # OutageRisk benchmark on synthetic 45-day outage series.
    out, out_start = _synthetic_outage_series(days=days)
    out_at = risk.origins(out, out_start, every=24)
    out_split = int(len(out_at) * 0.7)
    x_all = risk.table(out, out_start, out_at)
    y_all = risk.truth(out, out_at)
    risk_model = risk.OutageRisk(rounds=200, threads=1).fit(x_all[:out_split], y_all[:out_split])
    risk_tree_mb = len(risk_model.model.model_to_string()) / 1e6
    risk_pickle_mb = len(pickle.dumps(risk_model)) / 1e6

    risk_test_idx = [int(out_at[out_split + (i % (len(out_at) - out_split))]) for i in range(repeats)]
    for a in risk_test_idx[:3]:
        risk_model.predict(risk.table(out, out_start, np.array([a])))
    risk_ms: list[float] = []
    for a in risk_test_idx:
        t0 = time.perf_counter()
        xa = risk.table(out, out_start, np.array([a]))
        risk_model.predict(xa)
        risk_ms.append((time.perf_counter() - t0) * 1000.0)

    machine = f"{platform.system()} {platform.machine()} / Python {platform.python_version()}"
    scope_tag = f"synthetic local timing ({days}d, 1-thread, {machine})"
    return [
        {
            "source": "synthetic_local_timing",
            "model": "NeighbourhoodForecaster",
            "scope": scope_tag,
            "mathura_wape_pct": None,
            "mathura_band_coverage": None,
            "latency_ms_median": float(np.median(nb_ms)),
            "latency_ms_p95": float(np.percentile(nb_ms, 95)),
            "model_size_mb": nb_tree_mb,
            "pickle_size_mb": nb_pickle_mb,
            "notes": f"rounds=200, threads=1, {repeats} single-origin predict calls.",
        },
        {
            "source": "synthetic_local_timing",
            "model": "NeighbourhoodForecaster + OnlineConformalBand",
            "scope": scope_tag,
            "mathura_wape_pct": None,
            "mathura_band_coverage": None,
            "latency_ms_median": float(np.median(aci_ms)),
            "latency_ms_p95": float(np.percentile(aci_ms, 95)),
            "model_size_mb": nb_tree_mb,
            "pickle_size_mb": aci_pickle_mb,
            "notes": (
                f"rounds=200, threads=1, {repeats} calls (predict + OnlineConformalBand.calibrate; "
                "update run after timer)."
            ),
        },
        {
            "source": "synthetic_local_timing",
            "model": "OutageRisk",
            "scope": scope_tag,
            "mathura_wape_pct": None,
            "mathura_band_coverage": None,
            "latency_ms_median": float(np.median(risk_ms)),
            "latency_ms_p95": float(np.percentile(risk_ms, 95)),
            "model_size_mb": risk_tree_mb,
            "pickle_size_mb": risk_pickle_mb,
            "notes": f"rounds=200, threads=1, {repeats} single-origin table+predict calls.",
        },
    ]


def _fmt(val: float | None, spec: str) -> str:
    return "n/a" if val is None else format(val, spec)


def _render_markdown(rows: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    ref_rows = [r for r in rows if r["source"].startswith("mathura_kaggle_ref")]
    local_rows = [r for r in rows if r["source"] == "synthetic_local_timing"]
    lines = [
        "# Edge Deployment Pareto Table",
        "",
        "## 1. Committed Mathura Kaggle Reference (Single-Thread Where Measured)",
        "",
        (
            f"Read directly from `{meta['mathura_json']}` and `{meta['mathura_speed_txt']}` "
            f"({meta['forecasts']} forecasts across {meta['days']} days, "
            f"{meta['span'][0]} to {meta['span'][1]})."
        ),
        "",
        "| Model | WAPE (%) | 10-90% Coverage | 1-Thread Latency (ms) | Model Size (MB) | Notes |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in ref_rows:
        lines.append(
            f"| {r['model']} | {_fmt(r['mathura_wape_pct'], '.3f')} | "
            f"{_fmt(r['mathura_band_coverage'], '.3f')} | {_fmt(r['latency_ms_median'], '.1f')} | "
            f"{_fmt(r['model_size_mb'], '.1f')} | {r['notes']} |"
        )
    lines += [
        "",
        "> **Caveat:** `google/timesfm-2.5-200m-pytorch` has **no** single-thread speed measurement "
        "or weight-size entry in `mathura_speed.txt`; only its batched throughput is recorded there.",
        "",
        "## 2. Local Synthetic Single-Thread Timing (`synthetic local timing`)",
        "",
        (
            "Measured on this machine with `OMP_NUM_THREADS=1` / `threads=1` on a **synthetic 45-day** "
            "15-minute series. These timings are for local regression/overhead comparison only and are "
            "not directly comparable to Mathura Kaggle CPU timings or accuracy scores."
        ),
        "",
        "| Model | Median (ms) | P95 (ms) | Tree Model Size (MB) | Pickle Size (MB) | Notes |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in local_rows:
        lines.append(
            f"| {r['model']} | {_fmt(r['latency_ms_median'], '.2f')} | "
            f"{_fmt(r['latency_ms_p95'], '.2f')} | {_fmt(r['model_size_mb'], '.3f')} | "
            f"{_fmt(r['pickle_size_mb'], '.3f')} | {r['notes']} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref-dir", type=Path, default=DEFAULT_REF_DIR)
    parser.add_argument("--out", type=Path, default=Path("outputs/edge_pareto"))
    parser.add_argument("--days", type=int, default=45)
    parser.add_argument("--repeats", type=int, default=30)
    args = parser.parse_args()

    ref_rows, meta = _parse_mathura_references(args.ref_dir)
    local_rows = _benchmark_local(days=args.days, repeats=args.repeats)
    all_rows = ref_rows + local_rows

    args.out.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "source",
        "model",
        "scope",
        "mathura_wape_pct",
        "mathura_band_coverage",
        "latency_ms_median",
        "latency_ms_p95",
        "model_size_mb",
        "pickle_size_mb",
        "notes",
    ]
    csv_path = args.out / "pareto.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    md_text = _render_markdown(all_rows, meta)
    md_path = args.out / "pareto.md"
    md_path.write_text(md_text, encoding="utf-8")
    print(md_text)
    print(f"wrote {csv_path} and {md_path}")


if __name__ == "__main__":
    main()
