"""Develop the neighbourhood forecaster on Bareilly. Mathura stays sealed. Kaggle only.

``contexts`` writes the past load for the pretrained rivals. ``compare`` trains ours at the start of each
quarter on everything before it and scores all methods on the same forecasts.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.forecasting import neighbourhood as nb
from dtg.forecasting.up_meters import load_homes

SCORED_EVERY = 3  # rivals are slow: score every third origin, which still walks through all four times of day


def scored(s: nb.Series, first: str) -> np.ndarray:
    at = nb.origins(s)
    return at[s.time(at) >= first][::SCORED_EVERY]


def context(s: nb.Series, at: np.ndarray) -> np.ndarray:
    padded = np.concatenate([np.full(nb.CONTEXT, np.nan), s.kw])
    return np.stack([padded[i : i + nb.CONTEXT] for i in at])


def learning_parts(homes: pd.DataFrame, cutoff: pd.Timestamp, groups: int, seed: int = 0) -> list:
    """The whole group and random halves of it, with every target before ``cutoff``."""
    rng = np.random.default_rng(seed)
    parts = []
    for g in range(groups + 1):
        size = max(12, homes.shape[1] // 2)
        s = nb.group_mean(homes if g == 0 else homes.iloc[:, rng.permutation(homes.shape[1])[:size]])
        at = nb.origins(s, every=6 * 4 if g == 0 else 4 * 7)
        parts.append((s, at[s.time(at + nb.HORIZON) <= cutoff]))
    return [(s, at) for s, at in parts if len(at)]


def pinball(y: np.ndarray, q: np.ndarray) -> np.ndarray:
    d = y[..., None] - q
    level = np.array(nb.LEVELS)
    return np.maximum(level * d, (level - 1) * d).mean(axis=(1, 2))


def main() -> None:
    mode, folder = sys.argv[1], Path(sys.argv[2])
    homes = load_homes("Bareilly")
    s = nb.group_mean(homes)
    at = scored(s, "2020-01-01")
    if mode == "contexts":
        folder.mkdir(parents=True, exist_ok=True)
        np.savez(folder / "contexts.npz", context=context(s, at), at=at)
        print("homes", homes.shape[1], "| steps", len(s.kw), "| present", round(np.isfinite(s.kw).mean(), 3))
        print("scored forecasts", len(at), "from", s.time(at[:1])[0], "to", s.time(at[-1:])[0])
        return
    y = nb.target(s, at)
    quarter = s.time(at).to_period("Q")
    designs = {
        "first design": {"version": 1, "rounds": 200},
        "second design": {"rounds": 200},
        "second design, 400 rounds": {"rounds": 400},
        "second design, 3 seeds": {"rounds": 200, "seeds": 3},
    }
    middle, quantiles = {}, {}
    for name, settings in designs.items():
        t0 = time.time()
        full, tree, line = np.empty((len(at), 96, 3)), np.empty((len(at), 96)), np.empty((len(at), 96))
        for q in sorted(set(quarter)):
            m = quarter == q
            model = nb.NeighbourhoodForecaster(**settings).fit(learning_parts(homes, q.start_time, groups=3))
            p = model.parts(s, at[m])
            tree[m] = (p["reference"] + p["trees"][..., 1]) * p["scale"]
            line[m] = (p["reference"] + p["linear"]) * p["scale"]
            full[m] = model.predict(s, at[m])
        quantiles[name], middle[name] = full, full[..., 1]
        for w in (0, 0.3, 0.7, 1):
            middle[f"{name}, trees {w}"] = w * tree + (1 - w) * line
        print(name, f"{time.time() - t0:.0f} s for {len(set(quarter))} quarters", flush=True)
    middle |= nb.simple(s, at)
    with np.load(folder / "rivals.npz") as rivals:
        for name in rivals.files:
            quantiles[name] = rivals[name]
            middle[name] = rivals[name][..., 1]
    ours = middle["second design"]
    for name in rivals.files:
        middle[f"half ours, half {name}"] = 0.5 * ours + 0.5 * middle[name]
    error = {k: np.abs(v - y).mean(axis=1) for k, v in middle.items()}
    print(f"\n{len(at)} forecasts, average load {y.mean():.3f} kW per home. MAE as % of average load")
    for k, e in sorted(error.items(), key=lambda t: t[1].mean()):
        extra = ""
        if k in quantiles:
            z = quantiles[k]
            inside = ((y >= z[..., 0]) & (y <= z[..., 2])).mean()
            loss = 100 * pinball(y, z).mean() / y.mean()
            extra = f"  pinball {loss:.2f} %  80 % band holds {100 * inside:.0f} %"
        print(f"{100 * e.mean() / y.mean():6.2f} %  {k}{extra}")
    print("\nours minus rival, points of average load, 95 % interval by day:")
    day = s.time(at).normalize().to_numpy()
    for name in designs:
        for rival in rivals.files:
            d = pd.Series(error[name] - error[rival]).groupby(day)
            total, count = d.sum().to_numpy(), d.count().to_numpy()
            pick = np.random.default_rng(0).integers(0, len(total), (10_000, len(total)))
            low, high = np.percentile(total[pick].sum(1) / count[pick].sum(1), [2.5, 97.5]) * 100 / y.mean()
            mean = 100 * total.sum() / len(at) / y.mean()
            print(f"  {name} - {rival}: {mean:+.2f} [{low:+.2f}, {high:+.2f}]")
    lead = {
        k: np.abs(v - y).reshape(len(y), 4, 24).mean(axis=(0, 2)) / y.mean() * 100 for k, v in middle.items()
    }
    print("\nby quarter of the day ahead (%):")
    for k in ["first design", "second design", *rivals.files, "same time yesterday"]:
        print(k, lead[k].round(2).tolist())
    by = {}
    for q in sorted(set(quarter)):
        m, load = quarter == q, y[quarter == q].mean()
        shown = ["first design", "second design", *rivals.files]
        by[str(q)] = {k: round(100 * error[k][m].mean() / load, 2) for k in shown}
    print("\nby calendar quarter (%):", json.dumps(by, indent=0))


if __name__ == "__main__":
    main()
