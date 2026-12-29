"""Forecasts from leading pretrained models, given the same past load. Runs in its own Python environment.

usage: python scripts/up_rivals.py CONTEXTS.npz OUT.npz MODEL [MODEL ...]
CONTEXTS.npz holds ``context`` (n, steps) with NaN for missing readings. OUT.npz gets one (n, 96, 3) array
per model: the 10, 50 and 90 % levels.
"""

from __future__ import annotations

import sys
import time

import numpy as np
import torch

LEVELS = [0.1, 0.5, 0.9]


def fill(x: np.ndarray) -> np.ndarray:
    """Straight lines over gaps, for a model that cannot take missing values."""
    i, out = np.arange(x.shape[1]), x.copy()
    for row in out:
        ok = np.isfinite(row)
        row[~ok] = np.interp(i[~ok], i[ok], row[ok])
    return out


def chronos(name: str, context: np.ndarray, horizon: int) -> np.ndarray:
    from chronos import BaseChronosPipeline

    pipe = BaseChronosPipeline.from_pretrained(name, device_map="cpu", dtype=torch.float32)
    out = []
    for i in range(0, len(context), 32):
        batch = [torch.tensor(row, dtype=torch.float32) for row in context[i : i + 32]]
        q, _ = pipe.predict_quantiles(batch, prediction_length=horizon, quantile_levels=LEVELS)
        q = torch.stack([a.reshape(horizon, 3) for a in q]) if isinstance(q, list) else q
        out.append(q.numpy())
    return np.concatenate(out)


def timesfm(name: str, context: np.ndarray, horizon: int) -> np.ndarray:
    import timesfm as tf

    model = tf.TimesFM_2p5_200M_torch.from_pretrained(name)
    model.compile(
        tf.ForecastConfig(
            max_context=context.shape[1],
            max_horizon=128,
            normalize_inputs=True,
            use_continuous_quantile_head=True,
            infer_is_positive=True,
            fix_quantile_crossing=True,
            per_core_batch_size=16,
        )
    )
    _, q = model.forecast(horizon=horizon, inputs=list(fill(context)))
    return np.asarray(q)[:, :horizon][..., [1, 5, 9]]  # column 0 is the mean, then 10 to 90 %


def one_at_a_time(name: str, context: np.ndarray) -> float:
    """Median seconds for a single forecast on one CPU thread, model already loaded."""
    torch.set_num_threads(1)
    seconds = []
    from chronos import BaseChronosPipeline

    pipe = BaseChronosPipeline.from_pretrained(name, device_map="cpu", dtype=torch.float32)
    print(name, "weights", round(sum(p.numel() * 4 for p in pipe.model.parameters()) / 1e6), "MB")
    for row in context[:12]:
        t0 = time.perf_counter()
        pipe.predict_quantiles(
            [torch.tensor(row, dtype=torch.float32)], prediction_length=96, quantile_levels=LEVELS
        )
        seconds.append(time.perf_counter() - t0)
    return float(np.median(seconds))


def main() -> None:
    source, target, *models = sys.argv[1:]
    context = np.load(source)["context"]
    torch.set_num_threads(4)
    done = {}
    for name in models:
        t0 = time.time()
        try:
            done[name] = (timesfm if "timesfm" in name else chronos)(name, context, 96)
            took = time.time() - t0
            print(
                name, done[name].shape, f"{took:.0f} s, {took / len(context):.2f} s per forecast", flush=True
            )
        except Exception as error:  # a rival that does not run is reported, never silently dropped
            print("RIVAL FAILED", name, type(error).__name__, str(error)[:600], flush=True)
        np.savez(target, **done)
    if any(m.startswith("amazon/chronos-2") for m in done):
        print("SPEED chronos-2, one thread:", round(one_at_a_time("amazon/chronos-2", context), 3), "s")


if __name__ == "__main__":
    main()
