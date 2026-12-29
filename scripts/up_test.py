"""Open the sealed tests of the neighbourhood forecaster, once. Kaggle only.

Rules: docs/benchmarks/up-forecaster.md

usage: up_test.py contexts|score mathura|slovenia FOLDER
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

SLOVENIA_SHA256 = "8278db817c018cfbfeadb08f980309d70187f07b4c8de4686f8fe1a98c141027"


def learning_parts(homes: pd.DataFrame, cutoff: pd.Timestamp) -> list:
    """The development recipe: all homes together and three random halves, targets before ``cutoff``."""
    rng = np.random.default_rng(0)
    size, parts = max(12, homes.shape[1] // 2), []
    for g in range(4):
        s = nb.group_mean(homes if g == 0 else homes.iloc[:, rng.permutation(homes.shape[1])[:size]])
        at = nb.origins(s, every=6 * 4 if g == 0 else 4 * 7)
        parts.append((s, at[s.time(at + nb.HORIZON) <= cutoff]))
    return [(s, at) for s, at in parts if len(at)]


def slovenia(path: Path) -> dict[str, nb.Series]:
    """Active power of each transformer station on a regular clock, UTC+1."""
    import hashlib

    assert hashlib.sha256(path.read_bytes()).hexdigest() == SLOVENIA_SHA256
    df = pd.read_csv(path, sep=None, engine="python")
    df.index = pd.to_datetime(df.pop("timestamp")) + pd.Timedelta(hours=1)
    df = df[~df.index.duplicated()].sort_index()
    df = df.reindex(pd.date_range(df.index[0], df.index[-1], freq="15min"))
    return {c: nb.Series(df[c].to_numpy(float), df.index[0]) for c in df}


def tests(which: str, folder: Path) -> list[tuple[str, nb.Series, np.ndarray]]:
    if which == "mathura":
        s = nb.group_mean(load_homes("Mathura", open_test=True))
        at = nb.origins(s)
        return [("Mathura", s, at[s.time(at) >= "2019-10-01"])]
    out = []
    for name, s in slovenia(folder / "P.csv").items():
        at = nb.origins(s)
        out.append((name, s, at[s.time(at) >= "2025-04-01"][::5]))
    return [t for t in out if len(t[2])]


def context(s: nb.Series, at: np.ndarray) -> np.ndarray:
    padded = np.concatenate([np.full(nb.CONTEXT, np.nan), s.kw])
    return np.stack([padded[i : i + nb.CONTEXT] for i in at])


def ours(which: str, sets: list, on_site: bool) -> np.ndarray:
    """Forecasts for every test origin, refitted each quarter on data from before that quarter."""
    homes = load_homes("Bareilly")
    out = [np.empty((len(at), nb.HORIZON, 3)) for _, _, at in sets]
    quarters = [s.time(at).to_period("Q") for _, s, at in sets]
    for q in sorted({q for qs in quarters for q in qs}):
        parts = learning_parts(homes, q.start_time)
        if on_site:
            for _, s, _ in sets:
                at = nb.origins(s, every=4 * 7)
                parts.append((s, at[s.time(at + nb.HORIZON) <= q.start_time]))
        model = nb.NeighbourhoodForecaster(rounds=200).fit([(s, at) for s, at in parts if len(at)])
        for k, (_, s, at) in enumerate(sets):
            m = quarters[k] == q
            if m.any():
                out[k][m] = model.predict(s, at[m])
    if which == "mathura":
        model.threads = 1
        size = sum(len(t.model_to_string()) for ts in model.trees.values() for t in ts) / 1e6
        _, s, at = sets[0]
        seconds = []
        for a in at[:30]:
            t0 = time.perf_counter()
            model.predict(s, np.array([a]))
            seconds.append(time.perf_counter() - t0)
        print(f"SPEED ours, one thread: {np.median(seconds):.4f} s, model file {size:.1f} MB")
    return np.concatenate(out)


def interval(diff: np.ndarray, day: np.ndarray) -> list[float]:
    if not np.isfinite(diff).all():
        return [float("nan"), float("nan")]
    d = pd.Series(diff).groupby(day)
    total, count = d.sum().to_numpy(), d.count().to_numpy()
    pick = np.random.default_rng(0).integers(0, len(total), (10_000, len(total)))
    return [float(v) for v in np.percentile(total[pick].sum(1) / count[pick].sum(1), [2.5, 97.5])]


def score_forecasts(
    which: str,
    y: np.ndarray,
    q: dict[str, np.ndarray],
    rules: dict[str, np.ndarray],
    name: np.ndarray,
    day: np.ndarray,
    rival_names: list[str] | None = None,
) -> dict:
    """Score quantile forecasts and simple rules, failing closed on any non-finite value."""
    if rival_names is None:
        rival_names = [k for k in q if not k.startswith("ours")]
    middle = {k: v[..., 1] for k, v in q.items()} | rules
    # Error as a share of the average load of that place, so every station counts the same.
    size = pd.Series(np.abs(y).mean(axis=1)).groupby(name).transform("mean").to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        error = {k: 100 * np.abs(v - y).mean(axis=1) / size for k, v in middle.items()}

    non_finite_count: dict[str, int] = {}
    arm_finite: dict[str, bool] = {}
    for k in middle:
        forecast_arr = q[k] if k in q else middle[k]
        nf = int((~np.isfinite(forecast_arr)).sum()) + int((~np.isfinite(error[k])).sum())
        non_finite_count[k] = nf
        arm_finite[k] = nf == 0

    band_holds: dict[str, float | None] = {}
    y_finite = bool(np.isfinite(y).all())
    for k, v in q.items():
        if bool(np.isfinite(v).all()) and y_finite:
            band_holds[k] = round(float(((y >= v[..., 0]) & (y <= v[..., 2])).mean()), 3)
        else:
            band_holds[k] = None

    places = list(dict.fromkeys(name))
    result: dict = {
        "test": which,
        "forecasts": len(y),
        "places": {n: int((name == n).sum()) for n in places},
        "days": len(set(day)),
        "span": [str(day.min())[:10], str(day.max())[:10]],
        "finite": arm_finite,
        "non_finite_count": non_finite_count,
        "error_percent": {k: round(float(e.mean()), 3) if arm_finite[k] else None for k, e in error.items()},
        "band_holds": band_holds,
        "by_place": {
            n: {
                k: (
                    round(float(error[k][name == n].mean()), 2)
                    if arm_finite[k] and bool(np.isfinite(error[k][name == n]).all())
                    else None
                )
                for k in ("ours", *rival_names)
            }
            for n in places
        },
        "ours_minus": {},
        "verdict": {},
    }
    for k in error:
        if k.startswith("ours"):
            continue
        if not arm_finite["ours"] or not arm_finite[k]:
            result["ours_minus"][k] = None
            result["verdict"][k] = "invalid (non-finite)"
            continue
        d = error["ours"] - error[k]
        if not bool(np.isfinite(d).all()):
            result["ours_minus"][k] = None
            result["verdict"][k] = "invalid (non-finite)"
            continue
        low, high = interval(d, day)
        mean_d = float(d.mean())
        if not (np.isfinite(mean_d) and np.isfinite(low) and np.isfinite(high)):
            result["ours_minus"][k] = None
            result["verdict"][k] = "invalid (non-finite)"
            continue
        result["ours_minus"][k] = [round(mean_d, 3), round(low, 3), round(high, 3)]
        margin = 0.02 * float(error[k].mean())
        result["verdict"][k] = (
            "more accurate" if high < 0 else "as accurate" if high < margin else "not shown"
        )
    ours_band = result["band_holds"]["ours"]
    result["verdict"]["honest band"] = bool(
        arm_finite["ours"] and ours_band is not None and 0.70 <= ours_band <= 0.90
    )
    return result


def main() -> None:
    mode, which, folder = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    sets = tests(which, folder)
    if mode == "contexts":
        np.savez(folder / "contexts.npz", context=np.concatenate([context(s, at) for _, s, at in sets]))
        print({name: len(at) for name, _, at in sets})
        return
    name = np.concatenate([[n] * len(at) for n, _, at in sets])
    day = np.concatenate([s.time(at).normalize().to_numpy() for _, s, at in sets])
    y = np.concatenate([nb.target(s, at) for _, s, at in sets])
    q = {"ours": ours(which, sets, on_site=which == "slovenia")}
    if which == "slovenia":
        q["ours, never saw these stations"] = ours("", sets, on_site=False)
    with np.load(folder / "rivals.npz") as rivals:
        names = list(rivals.files)
        q |= {n: rivals[n] for n in names}
    rules_list = [nb.simple(s, at) for _, s, at in sets]
    rules = {k: np.concatenate([r[k] for r in rules_list]) for k in rules_list[0]}
    result = score_forecasts(which, y, q, rules, name, day, rival_names=names)
    text = json.dumps(result, indent=1, allow_nan=False)
    (folder / f"{which}.json").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
