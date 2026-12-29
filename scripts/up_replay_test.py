"""Open the sealed Mathura causal summer closed-loop outage replay, once. Kaggle only.

Rules: docs/benchmarks/up-replay.md (must be committed before opening Mathura).

Mathura data is loaded with ``open_test=True`` only here. ``--penalty`` and ``--rival-floor`` must be
locked from Bareilly summer development before the run. Use ``--smoke`` for synthetic local verification.

Causality: feeder lines, warmup cut ranking and load scale use only Mathura's first 180 days. Each
quarter's OutageRisk model is refitted on Bareilly + Mathura targets ending before that quarter.
Forecasts are issued whenever past 28-day coverage suffices (never looking at future availability).
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from up_replay_develop import (
    BESS_KW,
    BESS_KWH,
    TARGET_HH_P99_KW,
    WARMUP,
    _causal_origins,
    _cut_windows,
    _discover_sorted,
    _impute_load_during_cuts,
    _make_issued_forecast_lookup,
    _make_weather_for_index,
    _run_arm_task,
)

from dtg.config import load_assumptions
from dtg.forecasting import outage_risk as risk
from dtg.forecasting.up_meters import load_homes, load_voltage
from dtg.schema import STEP, TZ

MIN_CUTS = 8
AWARE, RIVAL, NO_WARNING, RULE = "dtg_outage_aware", "dtg_rival_constant", "dtg_no_warning", "dtg_simple_rule"


def _git_meta() -> dict:
    try:
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], text=True).strip())
        return {"git_sha": sha, "git_dirty": dirty}
    except Exception:
        return {"git_sha": "unknown", "git_dirty": None}


def _targets(dark: pd.DataFrame, found: list[list[str]]) -> tuple[np.ndarray, np.ndarray, pd.DatetimeIndex]:
    xs, ys, when = [], [], []
    for g in found:
        s = risk.line_state(dark, g)
        arr = s.to_numpy(float)
        at = risk.origins(arr, s.index[0])
        if len(at):
            xs.append(risk.table(arr, s.index[0], at))
            ys.append(risk.truth(arr, at))
            when.append(s.index[at])
    if not xs:
        empty = np.empty((0, risk.HORIZON, len(risk.NAMES)))
        return empty, np.empty((0, risk.HORIZON)), pd.DatetimeIndex([])
    return np.concatenate(xs), np.concatenate(ys), pd.DatetimeIndex(np.concatenate(when))


def _forecasts(
    line: pd.Series,
    bareilly: tuple,
    mathura: tuple,
    first: pd.Timestamp,
    start: pd.Timestamp,
    end: pd.Timestamp,
    rounds: int,
) -> tuple[dict, dict]:
    xb, yb, wb = bareilly
    xm, ym, wm = mathura
    arr = line.to_numpy(float)
    at = _causal_origins(arr, line.index[0])
    at = at[(line.index[at] >= start) & (line.index[at] < end)]
    if not len(at):
        return {}, {}
    when = line.index[at]
    x = risk.table(arr, line.index[0], at)
    p_model = np.full((len(at), risk.HORIZON), np.nan)
    p_rule = p_model.copy()
    quarters = when.to_period("Q")
    day = pd.Timedelta(days=1)
    for q in quarters.unique():
        cutoff = max(q.start_time, first)
        tr_b, tr_m = wb + day <= cutoff, wm + day <= cutoff
        y_tr = np.concatenate([yb[tr_b], ym[tr_m]])
        te = quarters == q
        model = risk.OutageRisk(rounds=rounds).fit(np.concatenate([xb[tr_b], xm[tr_m]]), y_tr)
        p_model[te] = model.predict(x[te])
        base = float(ym[tr_m].mean()) if tr_m.any() else float(y_tr.mean())
        p_rule[te] = risk.simple(x[te], base)["how often near this time, last 28 days"]
    return _make_issued_forecast_lookup(when, p_model), _make_issued_forecast_lookup(when, p_rule)


def _build_tasks(common: dict, lookups: tuple[dict, dict], base_rate: float, args) -> list[dict]:
    def arm(name, controller="dt_guardian", mode="none", penalty=None, hide=True, **extra):
        return common | extra | {
            "arm_name": name,
            "controller": controller,
            "hide_future_outages": hide,
            "floor_mode": mode,
            "penalty": penalty,
        }  # fmt: skip

    aware, rule = lookups
    pen = args.penalty
    return [
        arm("battery_only", "battery_only"),
        arm(NO_WARNING, mode="const", penalty=pen, floor_val=0.25),
        arm("dtg_no_warning_45kwh", mode="const", penalty=pen, floor_val=0.25, bess_kwh=45.0),
        arm("dtg_no_warning_60kwh", mode="const", penalty=pen, floor_val=0.25, bess_kwh=60.0),
        arm(RIVAL, mode="const", penalty=pen, floor_val=args.rival_floor),
        arm(RULE, mode="lookup", penalty=pen, lookup=rule, base_rate=base_rate),
        arm(AWARE, mode="lookup", penalty=pen, lookup=aware, base_rate=base_rate),
        arm("dtg_perfect_outage", mode="const", penalty=pen, floor_val=0.25, hide=False),
    ]


def _compare(daily: dict[str, pd.DataFrame]) -> tuple[dict, dict]:
    aware = daily[AWARE]
    out, upper = {}, {}
    for rival in (RIVAL, NO_WARNING, "dtg_no_warning_45kwh", "dtg_no_warning_60kwh", RULE):
        other = daily[rival]
        row = {}
        for key, col in (("eens_kwh", "critical_unserved_kwh"), ("cost_inr", "running_cost_inr")):
            diff = risk.block_bootstrap_ci((aware[col] - other[col]).to_numpy(), aware.index)
            ref = float(other[col].mean())
            upper[rival, key] = diff[2]
            row[f"{key}_diff_per_day"] = [round(v, 4) for v in diff]
            row[f"{key}_rival_mean_per_day"] = round(ref, 4)
            row[f"{key}_diff_pct_of_rival"] = (
                [round(100 * v / abs(ref), 2) for v in diff] if abs(ref) > 1e-9 else None
            )
        out[rival] = row
    margin = 0.05 * float(daily[RIVAL]["critical_unserved_kwh"].mean())
    verdict = {
        "eens_within_5pct_of_rival": bool(upper[RIVAL, "eens_kwh"] <= margin + 1e-9),
        "cheaper_than_rival": bool(upper[RIVAL, "cost_inr"] < 0),
        "better_reliability_than_no_warning": bool(upper[NO_WARNING, "eens_kwh"] < 0),
        "matches_or_beats_45kwh_no_warning_eens": bool(upper["dtg_no_warning_45kwh", "eens_kwh"] <= 1e-9),
        "matches_or_beats_60kwh_no_warning_eens": bool(upper["dtg_no_warning_60kwh", "eens_kwh"] <= 1e-9),
    }
    return out, verdict


def run_replay(
    v_bareilly: pd.DataFrame,
    v_mathura: pd.DataFrame,
    homes: pd.DataFrame,
    args,
    *,
    rounds: int = 200,
    min_cuts: int = MIN_CUTS,
) -> dict:
    header = _git_meta() | {
        "test": "mathura_replay",
        "line": args.line,
        "start_requested": args.start,
        "days": args.days,
        "penalty": args.penalty,
        "rival_floor": args.rival_floor,
    }

    def not_evaluable(reason: str) -> dict:
        return header | {"evaluable": False, "reason": reason}

    begin, dark, found = _discover_sorted(v_mathura)
    first = begin + WARMUP
    header |= {
        "mathura_begin": str(begin),
        "mathura_score_from": str(first),
        "mathura_lines_homes": [len(g) for g in found],
    }
    if not 0 <= args.line < len(found):
        return not_evaluable(f"line {args.line} requested, {len(found)} lines discovered")

    start = max(pd.Timestamp(args.start), first.ceil("D"))
    idx = pd.date_range(start, periods=args.days * 96, freq=STEP)
    if idx[-1] > v_mathura.index[-1]:
        return not_evaluable("Mathura record ends before the replay span does")
    line = risk.line_state(dark, found[args.line])
    seen = line.reindex(idx)
    is_dark = seen.fillna(0.0) >= 0.5
    idx_tz = idx.tz_localize(TZ)
    windows = _cut_windows(pd.Series(is_dark.to_numpy(bool), index=idx_tz))
    header |= {
        "span": [str(idx_tz[0]), str(idx_tz[-1])],
        "n_cuts": len(windows),
        "cut_share": round(float(is_dark.mean()), 4),
        "line_observed_share": round(float(seen.notna().mean()), 4),
    }
    if len(windows) < min_cuts:
        return not_evaluable(f"fewer than {min_cuts} cuts in the replay span")

    city_kw = homes.mean(axis=1)
    warm_kw = city_kw.loc[begin:first].dropna()
    p99 = float(np.percentile(warm_kw, 99)) if len(warm_kw) else 0.0
    if p99 <= 0:
        return not_evaluable("no usable load in the Mathura warmup period")
    scale = TARGET_HH_P99_KW / p99
    load, imputed_share = _impute_load_during_cuts(city_kw.reindex(idx) * scale, is_dark)
    header |= {"warmup_scale_factor": round(scale, 4), "imputed_load_share": round(imputed_share, 4)}

    _, dark_b, found_b = _discover_sorted(v_bareilly)
    bareilly = _targets(dark_b, found_b)
    mathura = _targets(dark, found)
    if not len(bareilly[1]):
        return not_evaluable("no Bareilly training targets")
    end = start + pd.Timedelta(days=args.days)
    lookups = _forecasts(line, bareilly, mathura, first, start, end, rounds)
    if not lookups[0]:
        return not_evaluable("no forecast could be issued in the replay span")

    past = line.loc[: first - STEP].dropna()
    base_rate = float((past >= 0.5).mean()) if len(past) else float(bareilly[1].mean())

    common = {
        "base_spec": {
            "variant": "DT-REF",
            "seed": 20261207,
            "days": {"synthetic": {"tmax": 38.0, "tmin": 28.0, "n": args.days}},
            "forecaster": {"name": "persistence", "params": {"spread_frac": 0.1}},
            "bess_kwh": BESS_KWH,
            "bess_topology": "lv_busbar",
            "overrides": {"bess.p_max_kw": BESS_KW, "bess.soc_init": 0.50},
            "events": {
                "overrides": {
                    "outages": [(str(a), str(b)) for a, b in windows],
                    "disable": ["comms", "meter", "timeouts"],
                }
            },
            "headroom_every_steps": 4,
        },
        "weather_df": _make_weather_for_index(idx_tz),
        "real_hh_kw": pd.Series(load.to_numpy(float), index=idx_tz),
        "cfg": load_assumptions(),
    }
    tasks = _build_tasks(common, lookups, base_rate, args)
    if args.workers > 1:
        spawn = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=args.workers, mp_context=spawn) as pool:
            outputs = list(pool.map(_run_arm_task, tasks))
    else:
        outputs = [_run_arm_task(t) for t in tasks]

    comparisons, verdict = _compare({name: r["daily"] for name, r in outputs})
    return header | {
        "evaluable": True,
        "weather_source": "lucknow_summer.csv aligned day-for-day by (month, day)",
        "synthetic_overlays": ["clinic+telecom ~8 kW", "EV yard", "pumps", "shops"],
        "synthetic_ac_zeroed": True,
        "arms": {name: r["summary"] for name, r in outputs},
        "comparisons_aware_minus": comparisons,
        "aware_vs_simple_rule": comparisons[RULE],
        "verdict": verdict,
    }


def _synthetic_city(days: int = 300, seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2019-07-01", periods=days * 480, freq="3min")
    volts = {}
    for g, hours in enumerate(((2, 10, 18), (6, 14), (22,))):
        step_of_day = np.arange(len(idx)) % 480
        cut = np.isin(step_of_day // 20, hours)
        for j in range(5):
            volts[f"S{g}_{j}"] = np.where(cut, 0.0, 230.0 + rng.normal(0, 2.0, len(idx))).astype("float32")
    quarter = pd.date_range(idx[0], periods=days * 96, freq=STEP)
    hour = (quarter.hour + quarter.minute / 60).to_numpy(float)
    kw = 0.4 + 0.6 * np.exp(-(((hour - 20.0) / 3.0) ** 2))
    homes = pd.DataFrame({f"S{j}": kw * rng.uniform(0.9, 1.1, len(kw)) for j in range(5)}, index=quarter)
    return pd.DataFrame(volts, index=idx), homes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default="/kaggle/input")
    ap.add_argument("--start", default="2020-04-01", help="Summer start date (YYYY-MM-DD, post-warmup)")
    ap.add_argument("--days", type=int, default=84, help="Post-warmup Mathura summer days (84 = 12 blocks)")
    ap.add_argument("--line", type=int, default=0, help="Line index by warmup cut share (0 = highest)")
    ap.add_argument("--penalty", type=float, default=50.0, help="Shortfall penalty, locked from Bareilly")
    ap.add_argument("--rival-floor", type=float, default=0.70, help="Constant floor, locked from Bareilly")
    ap.add_argument("--workers", type=int, default=4, help="Parallel worker processes across arms")
    ap.add_argument("--out", default="")
    ap.add_argument("--smoke", action="store_true", help="1-day run on synthetic data")
    args = ap.parse_args()

    out_file = Path(args.out) / "mathura_replay.json" if args.out else None
    if out_file is not None and out_file.exists():
        raise FileExistsError(f"Refusing to overwrite sealed test output: {out_file}")

    if args.smoke:
        args.days = 1
        args.start = "2020-04-01"
        v_b, _ = _synthetic_city(seed=1)
        v_m, homes = _synthetic_city(seed=2)
        res = {"synthetic": True} | run_replay(v_b, v_m, homes, args, rounds=20, min_cuts=1)
    else:
        root = Path(args.root)
        res = run_replay(
            load_voltage("Bareilly", root),
            load_voltage("Mathura", root, open_test=True),
            load_homes("Mathura", root, open_test=True),
            args,
        )

    text = json.dumps(res, indent=1)
    print(text)
    if out_file is not None:
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(text + "\n")


if __name__ == "__main__":
    main()
