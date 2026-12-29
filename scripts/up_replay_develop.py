"""Develop the causal real-data summer closed-loop outage replay on Bareilly. Mathura stays sealed.

Replays real Bareilly feeder-line power cuts and scaled real Bareilly residential smart-meter load
over UP summer (Apr-Jun 2020, matched day-for-day to lucknow_summer.csv) with future outages strictly
hidden (step 0 true, steps 1..H-1 assumed grid-up) for every non-reference arm:
  battery_only, dtg_no_warning (0.25 floor, 30 kWh), dtg_no_warning_45kwh / 60kwh (virtual-battery
  comparison), dtg_constant_50 / 70 / 95 (constant soft floors), dtg_simple_rule (28-day outage rule),
  dtg_outage_aware (frozen OutageRisk -> soft floor), dtg_perfect_outage (same persistence load forecast,
  true future cuts known, upper-bound reference).

Synthetic overlays (explicitly labelled): clinic + telecom critical bus (~8 kW), EV yard, pumps, shops,
and Lucknow summer weather aligned by calendar (month, day). Synthetic opt-in AC is zeroed so metered
residential load (which already includes household AC) is never double-counted.
"""

from __future__ import annotations

import argparse
import copy
import json
import multiprocessing
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.config import load_assumptions, value
from dtg.forecasting import outage_risk as risk
from dtg.forecasting.up_meters import load_homes, load_voltage
from dtg.schema import STEP, TZ
from dtg.simulator.loads import LoadSet
from dtg.simulator.run import ScenarioRun
from dtg.simulator.weather import load_weather, to_15min

TARGET_HH_P99_KW = 115.0
RISK_LOOKAHEAD_STEPS = 16  # 4 hours of 15-min steps
BESS_KWH = 30.0
BESS_KW = 15.0
NORMAL_DT_LIFE_H = 180_000.0
WARMUP = pd.Timedelta(days=180)


def _cut_windows(dark_15m: pd.Series) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Convert a boolean 15-minute dark Series (tz-aware) into half-open [start, end) outage windows."""
    windows: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    idx = dark_15m.index
    vals = dark_15m.to_numpy(bool)
    in_cut = False
    start = None
    for i, is_dark in enumerate(vals):
        if is_dark and not in_cut:
            start = idx[i]
            in_cut = True
        elif not is_dark and in_cut:
            windows.append((start, idx[i]))
            in_cut = False
    if in_cut and start is not None:
        windows.append((start, idx[-1] + STEP))
    return windows


def _impute_load_during_cuts(kw: pd.Series, is_dark: pd.Series) -> tuple[pd.Series, float]:
    """Impute missing or grid-out residential load strictly from earlier days at the same clock step."""
    out = kw.copy()
    mask = is_dark | out.isna()
    imputed_share = float(mask.mean())
    arr = out.to_numpy(float, copy=True)
    m_arr = mask.to_numpy(bool)
    for i in np.flatnonzero(m_arr):
        past = [arr[i - d * 96] for d in range(1, 8) if i - d * 96 >= 0 and np.isfinite(arr[i - d * 96])]
        if past:
            arr[i] = float(np.median(past))
        elif i > 0 and np.isfinite(arr[i - 1]):
            arr[i] = arr[i - 1]
        else:
            arr[i] = 0.0
    return pd.Series(arr, index=kw.index), imputed_share


def _make_weather_for_index(index: pd.DatetimeIndex) -> pd.DataFrame:
    """Align real Lucknow summer weather (lucknow_summer.csv, 2024 summer) day-for-day by (month, day)."""
    lucknow = to_15min(load_weather())
    ref_year = int(lucknow.index[0].year)
    ref_summer = lucknow.loc[lucknow.index.year == ref_year]
    by_md = {
        (ts.month, ts.day): grp[["temperature_c", "shortwave_wm2"]].to_numpy(float)
        for ts, grp in ref_summer.groupby(ref_summer.index.normalize())
        if len(grp) == 96
    }
    fallback_days = list(by_md.values())
    parts = []
    for d, day_ts in enumerate(index.normalize().unique()):
        arr = by_md.get((day_ts.month, day_ts.day), fallback_days[d % len(fallback_days)])
        parts.append(arr)
    stacked = np.vstack(parts)[: len(index)]
    return pd.DataFrame(stacked, index=index, columns=["temperature_c", "shortwave_wm2"])


def _replace_households(loads: LoadSet, real_hh_kw: pd.Series) -> LoadSet:
    """Replace synthetic residential columns with scaled real neighbourhood load; remove synthetic AC."""
    new_loads = copy.deepcopy(loads)
    meta = new_loads.meta
    hh_cols = meta.loc[
        meta["load_class"].str.startswith("household_") & (meta["control"] == "behavioural"), "id"
    ].tolist()
    if not hh_cols:
        raise RuntimeError("No behavioural household columns found to replace")

    # Zero out synthetic opt-in AC so real metered residential load (which includes AC) is not doubled.
    ac_cols = meta.loc[meta["load_class"] == "household_ac_opt_in", "id"].tolist()
    if ac_cols:
        new_loads.p_kw.loc[:, ac_cols] = 0.0
        new_loads.q_kvar.loc[:, ac_cols] = 0.0
        ac_set = set(ac_cols)
        new_loads.flex_loads = [f for f in new_loads.flex_loads if f.id not in ac_set]

    aligned_real = real_hh_kw.reindex(new_loads.p_kw.index).ffill().bfill().to_numpy(float)
    old_p = new_loads.p_kw[hh_cols].to_numpy(float)
    old_sum = old_p.sum(axis=1, keepdims=True)
    shares = np.where(old_sum > 1e-6, old_p / np.maximum(old_sum, 1e-6), 1.0 / len(hh_cols))
    new_p = shares * aligned_real[:, None]
    pfs = meta.set_index("id").loc[hh_cols, "pf"].to_numpy(float)
    tan_phi = np.tan(np.arccos(np.clip(pfs, 0.5, 1.0)))
    new_loads.p_kw.loc[:, hh_cols] = new_p
    new_loads.q_kvar.loc[:, hh_cols] = new_p * tan_phi[None, :]
    return new_loads


def _daily_costs(frame: pd.DataFrame, cfg: dict, bess_kwh: float, soc_init: float) -> pd.DataFrame:
    """Per-day essential EENS and complete economic running cost (energy + wear + economic ageing +
    non-essential unserved + discomfort + terminal SoC valuation on the final day)."""
    step_h = 0.25
    w_energy = float(value(cfg, "dispatch.weights.energy"))
    w_deg = float(value(cfg, "dispatch.weights.degradation"))
    w_unmet = float(value(cfg, "dispatch.weights.unmet"))
    w_disc = float(value(cfg, "dispatch.weights.discomfort"))
    ageing_inr_h = float(value(cfg, "dispatch.ageing.dt_replacement_cost_inr")) / NORMAL_DT_LIFE_H

    energy_inr = w_energy * step_h * frame["tod_price_inr_kwh"] * frame["dt_p_kw"]
    wear_inr = w_deg * step_h * frame["bess_p_kw"].abs()
    ageing_inr = ageing_inr_h * step_h * frame["rel_ageing"]
    non_ess_unserved = (frame["unserved_kw"] - frame["critical_unserved_kw"]).clip(lower=0.0)
    non_ess_inr = w_unmet * step_h * non_ess_unserved
    discomfort_inr = w_disc * step_h * frame["curtailed_kw"]

    terminal_inr = np.zeros(len(frame), dtype=float)
    if bess_kwh > 0 and pd.notna(frame["bess_soc"].iloc[-1]):
        soc_end = float(frame["bess_soc"].iloc[-1])
        mean_price = float(frame["tod_price_inr_kwh"].mean())
        terminal_inr[-1] = (soc_init - soc_end) * bess_kwh * mean_price

    df = pd.DataFrame(
        {
            "critical_unserved_kwh": frame["critical_unserved_kw"] * step_h,
            "energy_cost_inr": energy_inr,
            "wear_cost_inr": wear_inr,
            "ageing_cost_inr": ageing_inr,
            "non_ess_unserved_inr": non_ess_inr,
            "discomfort_inr": discomfort_inr,
            "terminal_soc_inr": terminal_inr,
            "running_cost_inr": (
                energy_inr + wear_inr + ageing_inr + non_ess_inr + discomfort_inr + terminal_inr
            ),
            "bess_throughput_kwh": frame["bess_p_kw"].abs() * step_h,
            "loss_of_life_h": frame["rel_ageing"] * step_h,
        },
        index=frame.index,
    )
    return df.groupby(df.index.normalize()).sum()


def _risk_floor_from_probs(
    prob_horizon: np.ndarray,
    crit_kw: float,
    cfg: dict,
    energy_kwh: float = BESS_KWH,
) -> np.ndarray:
    """Soft SoC floor at step k: soc_min + expected critical energy over next 4 h, using config leaves."""
    soc_min = float(value(cfg, "bess.soc_min"))
    soc_max = float(value(cfg, "bess.soc_max"))
    eta_d = float(value(cfg, "bess.eta_discharge"))
    h = len(prob_horizon)
    out = np.empty(h, dtype=float)
    for k in range(h):
        window = prob_horizon[k : min(k + RISK_LOOKAHEAD_STEPS, h)]
        exp_kwh = float(np.sum(window)) * crit_kw * 0.25
        out[k] = np.clip(soc_min + exp_kwh / (eta_d * energy_kwh), soc_min, soc_max)
    return out


def _causal_origins(out: np.ndarray, start: pd.Timestamp) -> np.ndarray:
    """Filter on past 28-day coverage only (never future availability)."""
    back = risk.BACK * risk.DAY
    ok = np.concatenate([[0], np.cumsum(np.isfinite(out))])
    at = np.arange(back, len(out))
    at = at[(at + (start.hour * 60 + start.minute) // 15) % 24 == 0]
    return at[ok[at] - ok[at - back] >= 0.8 * back]


def _discover_sorted(v: pd.DataFrame) -> tuple[pd.Timestamp, pd.DataFrame, list[list[str]]]:
    """Discover feeder lines from first 180 days only, sorted by warmup cut share descending."""
    dark = (v < risk.DARK_VOLTS).astype("float32").where(v.notna())
    enough = v.index[v.notna().sum(axis=1) >= 15]
    if not len(enough):
        return v.index[0], dark, []
    warm = dark.loc[enough[0] : enough[0] + WARMUP]
    found = risk.lines(warm)
    found.sort(key=lambda g: float(risk.line_state(warm, g).mean()), reverse=True)
    return enough[0], dark, found


def _run_arm(
    arm_name: str,
    base_spec: dict,
    weather_df: pd.DataFrame,
    real_hh_kw: pd.Series,
    cfg: dict,
    *,
    controller: str = "dt_guardian",
    hide_future_outages: bool = True,
    reserve_floor_fn=None,
    reserve_shortfall_penalty: float | None = None,
    bess_kwh: float | None = None,
) -> dict:
    spec = copy.deepcopy(base_spec)
    spec["name"] = f"up_replay_{arm_name}"
    spec["controller"] = {"name": controller, "params": {}}
    if bess_kwh is not None:
        spec["bess_kwh"] = float(bess_kwh)
    actual_kwh = float(spec["bess_kwh"])
    soc_init = float(spec.get("overrides", {}).get("bess.soc_init", value(cfg, "bess.soc_init")))
    run = ScenarioRun(
        spec,
        hide_future_outages=hide_future_outages,
        reserve_floor_fn=reserve_floor_fn,
        reserve_shortfall_penalty=reserve_shortfall_penalty,
        weather_override=weather_df,
        loads_transform=lambda ls: _replace_households(ls, real_hh_kw),
    )
    for i in range(run.n_steps):
        ctx = run.begin_step(i)
        plan = run.plan_with(run.controller, ctx)
        run.apply(ctx, plan)
    res = run.finish(write=False)
    frame = res.timeseries
    daily = _daily_costs(frame, cfg, actual_kwh, soc_init)

    sup = frame["supply_available"].to_numpy(bool)
    onsets = np.flatnonzero((~sup) & np.r_[True, sup[:-1]])
    onset_socs = [
        float(frame["bess_soc"].iloc[max(0, idx - 1)])
        for idx in onsets
        if pd.notna(frame["bess_soc"].iloc[max(0, idx - 1)])
    ]
    cuts_outlasted = 0
    for start_i in onsets:
        end_i = start_i
        while end_i < len(sup) and not sup[end_i]:
            end_i += 1
        if float(frame["critical_unserved_kw"].iloc[start_i:end_i].sum()) > 1e-6:
            cuts_outlasted += 1

    return {
        "daily": daily,
        "summary": {
            "bess_kwh": actual_kwh,
            "critical_unserved_kwh": round(float(daily["critical_unserved_kwh"].sum()), 4),
            "running_cost_inr": round(float(daily["running_cost_inr"].sum()), 2),
            "energy_cost_inr": round(float(daily["energy_cost_inr"].sum()), 2),
            "wear_cost_inr": round(float(daily["wear_cost_inr"].sum()), 2),
            "ageing_cost_inr": round(float(daily["ageing_cost_inr"].sum()), 2),
            "non_ess_unserved_inr": round(float(daily["non_ess_unserved_inr"].sum()), 2),
            "terminal_soc_inr": round(float(daily["terminal_soc_inr"].sum()), 2),
            "bess_throughput_kwh": round(float(daily["bess_throughput_kwh"].sum()), 2),
            "peak_kva": round(float(res.summary["peak_kva"]), 2),
            "max_hot_spot_c": round(float(res.summary["max_hot_spot_c"]), 2),
            "loss_of_life_h": round(float(res.summary["loss_of_life_h"]), 3),
            "mean_soc_at_onset": round(float(np.mean(onset_socs)), 3) if onset_socs else None,
            "n_cuts": int(len(onsets)),
            "cuts_outlasting_battery": int(cuts_outlasted),
        },
    }


def _make_issued_forecast_lookup(
    origins_ts: pd.DatetimeIndex,
    probs: np.ndarray,
) -> dict[pd.Timestamp, np.ndarray]:
    return {ts: probs[i] for i, ts in enumerate(origins_ts)}


def _slice_prob_horizon(
    t: pd.Timestamp,
    fi: pd.DatetimeIndex,
    lookup: dict[pd.Timestamp, np.ndarray],
    fallback: float,
) -> np.ndarray:
    """Most recent 00/06/12/18h forecast at or before t, sliced by elapsed steps and tail-padded."""
    t_naive = t.tz_localize(None) if t.tzinfo is not None else t
    issued_hour = (t_naive.hour // 6) * 6
    origin = t_naive.normalize() + pd.Timedelta(hours=issued_hour)
    if origin not in lookup:
        origin = origin - pd.Timedelta(hours=6)
    if origin not in lookup:
        return np.full(len(fi), fallback, dtype=float)
    elapsed = int((t_naive - origin) / pd.Timedelta(minutes=15))
    arr = lookup[origin]
    if elapsed >= len(arr):
        return np.full(len(fi), float(arr[-1]), dtype=float)
    tail = arr[elapsed:]
    if len(tail) < len(fi):
        tail = np.concatenate([tail, np.full(len(fi) - len(tail), float(arr[-1]))])
    return tail[: len(fi)]


def _run_arm_task(task: dict) -> tuple[str, dict]:
    """Top-level picklable worker executing one replay arm with single-threaded BLAS/HiGHS."""
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    arm_name = task["arm_name"]
    mode = task["floor_mode"]
    cfg = task["cfg"]
    bess_kwh = float(task.get("bess_kwh", task["base_spec"]["bess_kwh"]))
    if mode == "none":
        floor_fn = None
    elif mode == "const":
        fl = float(task["floor_val"])

        def floor_fn(_t, fi, fl=fl):
            return np.full(len(fi), fl, dtype=float)
    elif mode == "lookup":
        lookup = task["lookup"]
        base_rate = float(task["base_rate"])

        def floor_fn(t, fi, lk=lookup, br=base_rate, c=cfg, ek=bess_kwh):
            return _risk_floor_from_probs(
                _slice_prob_horizon(t, fi, lk, br), crit_kw=8.0, cfg=c, energy_kwh=ek
            )
    else:
        raise ValueError(f"unknown floor_mode {mode!r}")
    res = _run_arm(
        arm_name,
        task["base_spec"],
        task["weather_df"],
        task["real_hh_kw"],
        cfg,
        controller=task["controller"],
        hide_future_outages=task["hide_future_outages"],
        reserve_floor_fn=floor_fn,
        reserve_shortfall_penalty=task["penalty"],
        bess_kwh=bess_kwh,
    )
    return arm_name, res


def _write_json_atomic(path: Path, payload: dict) -> None:
    """Write JSON atomically via a sibling temp file and os.replace."""
    tmp = path.with_suffix(f"{path.suffix}.tmp")
    tmp.write_text(json.dumps(payload, indent=1) + "\n")
    os.replace(tmp, path)


def run_smoke(out_dir: str = "") -> None:
    """1-day synthetic smoke test verifying household replacement, AC removal, and soft floor."""
    cfg = load_assumptions()
    idx = pd.date_range("2020-05-15", periods=96, freq=STEP, tz=TZ)
    weather_df = _make_weather_for_index(idx)
    hour = (idx.hour + idx.minute / 60.0).to_numpy(float)
    real_hh = pd.Series(60.0 + 45.0 * np.exp(-(((hour - 20.0) / 3.0) ** 2)), index=idx)
    base_spec = {
        "variant": "DT-REF",
        "seed": 20261207,
        "days": {"synthetic": {"tmax": 38.0, "tmin": 28.0, "n": 1}},
        "forecaster": {"name": "persistence", "params": {"spread_frac": 0.1}},
        "bess_kwh": BESS_KWH,
        "bess_topology": "lv_busbar",
        "overrides": {"bess.p_max_kw": BESS_KW, "bess.soc_init": 0.30},
        "events": {
            "overrides": {
                "outages_local": [["14:00", "17:00"]],
                "disable": ["comms", "meter", "timeouts"],
            }
        },
        "headroom_every_steps": 4,
    }

    def prob_aware(_t, fi):
        return _risk_floor_from_probs(
            np.where((fi.hour >= 14) & (fi.hour < 17), 0.75, 0.02), crit_kw=8.0, cfg=cfg
        )

    arms = {
        "battery_only": dict(controller="battery_only", hide_future_outages=True),
        "dtg_no_warning": dict(
            hide_future_outages=True,
            reserve_floor_fn=lambda _t, fi: np.full(len(fi), 0.25),
            reserve_shortfall_penalty=50.0,
        ),
        "dtg_outage_aware": dict(
            hide_future_outages=True,
            reserve_floor_fn=prob_aware,
            reserve_shortfall_penalty=50.0,
        ),
    }
    out = {}
    for name, kw in arms.items():
        r = _run_arm(name, base_spec, weather_df, real_hh, cfg, **kw)
        out[name] = r["summary"]
        s = r["summary"]
        print(
            f"{name:20s} EENS={s['critical_unserved_kwh']:6.2f} kWh "
            f"cost={s['running_cost_inr']:8.1f} INR onsetSoC={s['mean_soc_at_onset']}"
        )
    if out_dir:
        p = Path(out_dir)
        p.mkdir(parents=True, exist_ok=True)
        (p / "smoke.json").write_text(json.dumps(out, indent=1) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default="/kaggle/input")
    ap.add_argument("--start", default="2020-04-01", help="Summer start date (YYYY-MM-DD, post-warmup)")
    ap.add_argument("--days", type=int, default=84, help="Replay span in days (84 = 12 seven-day blocks)")
    ap.add_argument(
        "--line", type=int, default=0, help="Warmup-ranked line index (0 = highest warmup cut share)"
    )
    ap.add_argument("--penalties", default="30,80", help="Comma-separated shortfall penalties to sweep")
    ap.add_argument("--arms", default="", help="Optional comma-separated subset of arm names to run")
    ap.add_argument("--workers", type=int, default=4, help="Parallel worker processes across arms")
    ap.add_argument("--out", default="")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()

    if args.smoke:
        run_smoke(args.out)
        return

    cfg = load_assumptions()
    root = Path(args.root)
    v = load_voltage("Bareilly", root)
    homes = load_homes("Bareilly", root)
    begin, dark, found = _discover_sorted(v)
    first = begin + WARMUP
    if args.line >= len(found):
        raise SystemExit(f"requested line {args.line}, only {len(found)} lines discovered")
    print(f"Bareilly from {begin} | lines (homes): {[len(g) for g in found]} | replaying line {args.line}")

    # Collect training targets across all Bareilly lines
    xs, ys, when_l = [], [], []
    line_series = {}
    for k, g in enumerate(found):
        s = risk.line_state(dark, g)
        line_series[k] = s
        arr = s.to_numpy(float)
        at = risk.origins(arr, s.index[0])
        if len(at):
            xs.append(risk.table(arr, s.index[0], at))
            ys.append(risk.truth(arr, at))
            when_l.append(s.index[at])
    x_all, y_all, w_all = np.concatenate(xs), np.concatenate(ys), pd.DatetimeIndex(np.concatenate(when_l))

    start_day = max(pd.Timestamp(args.start), first.ceil("D"))
    end_day = start_day + pd.Timedelta(days=args.days)
    s_line = line_series[args.line]
    arr_line = s_line.to_numpy(float)
    at_c = _causal_origins(arr_line, s_line.index[0])
    at_c = at_c[(s_line.index[at_c] >= start_day) & (s_line.index[at_c] < end_day)]
    when_c = s_line.index[at_c]
    x_c = risk.table(arr_line, s_line.index[0], at_c)

    p_aware = np.full((len(at_c), risk.HORIZON), np.nan)
    p_rule = np.full((len(at_c), risk.HORIZON), np.nan)
    quarters = when_c.to_period("Q")
    day = pd.Timedelta(days=1)
    for q in quarters.unique():
        cutoff = max(q.start_time, first)
        tr = w_all + day <= cutoff
        te = quarters == q
        model = risk.OutageRisk(rounds=200).fit(x_all[tr], y_all[tr])
        p_aware[te] = model.predict(x_c[te])
        p_rule[te] = risk.simple(x_c[te], float(y_all[tr].mean()))["how often near this time, last 28 days"]

    aware_lookup = _make_issued_forecast_lookup(when_c, p_aware)
    rule_lookup = _make_issued_forecast_lookup(when_c, p_rule)
    past_line = s_line.loc[: first - STEP].dropna()
    base_rate = float((past_line >= 0.5).mean()) if len(past_line) else float(y_all[w_all < first].mean())

    # Warmup scale factor computed strictly on pre-`first` data (zero leakage)
    city_kw = homes.mean(axis=1)
    warm_kw = city_kw.loc[begin:first].dropna()
    scale_factor = TARGET_HH_P99_KW / float(np.percentile(warm_kw, 99))

    idx_naive = pd.date_range(start_day, periods=args.days * 96, freq=STEP)
    seen = s_line.reindex(idx_naive)
    line_obs_share = float(seen.notna().mean())
    dark_15m = seen.fillna(0.0) >= 0.5
    raw_scaled_kw = city_kw.reindex(idx_naive) * scale_factor
    imputed_kw, imputed_share = _impute_load_during_cuts(raw_scaled_kw, dark_15m)

    idx_tz = idx_naive.tz_localize(TZ)
    dark_tz = pd.Series(dark_15m.to_numpy(bool), index=idx_tz)
    hh_tz = pd.Series(imputed_kw.to_numpy(float), index=idx_tz)
    weather_df = _make_weather_for_index(idx_tz)
    windows = _cut_windows(dark_tz)
    print(
        f"Summer replay: {idx_tz[0]} to {idx_tz[-1]} ({args.days} d) | "
        f"cuts: {len(windows)} ({100 * dark_15m.mean():.1f}%) | obs: {100 * line_obs_share:.1f}% | "
        f"imputed load: {100 * imputed_share:.1f}% | warmup scale: {scale_factor:.2f}x",
        flush=True,
    )

    base_spec = {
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
    }

    penalties = [float(p.strip()) for p in args.penalties.split(",") if p.strip()]
    ref_pen = penalties[-1]
    common = {"base_spec": base_spec, "weather_df": weather_df, "real_hh_kw": hh_tz, "cfg": cfg}

    def arm(name, controller="dt_guardian", mode="none", penalty=None, hide=True, **extra):
        return common | extra | {
            "arm_name": name,
            "controller": controller,
            "hide_future_outages": hide,
            "floor_mode": mode,
            "penalty": penalty,
        }  # fmt: skip

    tasks = [
        arm("battery_only", "battery_only"),
        arm("dtg_no_warning", mode="const", penalty=ref_pen, floor_val=0.25),
        arm("dtg_no_warning_45kwh", mode="const", penalty=ref_pen, floor_val=0.25, bess_kwh=45.0),
        arm("dtg_no_warning_60kwh", mode="const", penalty=ref_pen, floor_val=0.25, bess_kwh=60.0),
        arm("dtg_constant_50", mode="const", penalty=ref_pen, floor_val=0.50),
        arm("dtg_constant_70", mode="const", penalty=ref_pen, floor_val=0.70),
        arm("dtg_constant_95", mode="const", penalty=ref_pen, floor_val=0.95),
        arm(
            f"dtg_simple_rule_p{int(ref_pen)}",
            mode="lookup",
            penalty=ref_pen,
            lookup=rule_lookup,
            base_rate=base_rate,
        ),
        *[
            arm(
                f"dtg_outage_aware_p{int(pen)}",
                mode="lookup",
                penalty=pen,
                lookup=aware_lookup,
                base_rate=base_rate,
            )
            for pen in penalties
        ],
        # Same persistence load forecaster & 0.25 soft floor, differing ONLY in true future supply_available
        arm("dtg_perfect_outage", mode="const", penalty=ref_pen, floor_val=0.25, hide=False),
    ]
    if args.arms:
        wanted = {a.strip() for a in args.arms.split(",") if a.strip()}
        tasks = [t for t in tasks if t["arm_name"] in wanted]
        if not tasks:
            raise SystemExit(f"no tasks matched --arms={args.arms!r}")

    task_order = [t["arm_name"] for t in tasks]
    total = len(tasks)
    out_dir = Path(args.out) if args.out else None
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    base_meta = {
        "city": "Bareilly",
        "line": args.line,
        "days": args.days,
        "span": [str(idx_tz[0]), str(idx_tz[-1])],
        "n_cuts": len(windows),
        "cut_share": round(float(dark_15m.mean()), 4),
        "line_observed_share": round(line_obs_share, 4),
        "imputed_load_share": round(imputed_share, 4),
        "warmup_scale_factor": round(scale_factor, 4),
        "weather_source": "lucknow_summer.csv aligned day-for-day by (month, day)",
        "synthetic_overlays": ["clinic+telecom ~8 kW", "EV yard", "pumps", "shops"],
        "synthetic_ac_zeroed": True,
    }

    results_by_name: dict[str, dict] = {}
    daily_by_name: dict[str, pd.DataFrame] = {}
    t0 = time.monotonic()

    def _record(name: str, r: dict) -> None:
        done = len(results_by_name) + 1
        elapsed = time.monotonic() - t0
        results_by_name[name] = r["summary"]
        daily_by_name[name] = r["daily"]
        s = r["summary"]
        print(
            f"  [{done}/{total} | {elapsed:.0f}s] "
            f"{name:24s} ({s['bess_kwh']:4.0f}kWh) EENS={s['critical_unserved_kwh']:7.2f} kWh "
            f"cost={s['running_cost_inr']:9.1f} INR age={s['ageing_cost_inr']:6.1f} "
            f"onsetSoC={str(s['mean_soc_at_onset']):>5s} "
            f"outlast={s['cuts_outlasting_battery']}/{s['n_cuts']}",
            flush=True,
        )
        if out_dir is not None:
            csv_path = out_dir / f"daily_{name}.csv"
            tmp_csv = csv_path.with_suffix(".csv.tmp")
            r["daily"].to_csv(tmp_csv)
            os.replace(tmp_csv, csv_path)
            partial = base_meta | {
                "completed_arms": done,
                "total_arms": total,
                "elapsed_seconds": round(elapsed, 1),
                "arms": {k: results_by_name[k] for k in task_order if k in results_by_name},
            }
            _write_json_atomic(out_dir / "partial_summary.json", partial)

    if args.workers > 1:
        spawn = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=args.workers, mp_context=spawn) as pool:
            futs = [pool.submit(_run_arm_task, t) for t in tasks]
            for fut in as_completed(futs):
                name, r = fut.result()
                _record(name, r)
    else:
        for t in tasks:
            name, r = _run_arm_task(t)
            _record(name, r)

    results = {k: results_by_name[k] for k in task_order}
    daily_tables = {k: daily_by_name[k] for k in task_order}

    aware_key = f"dtg_outage_aware_p{int(ref_pen)}"
    comparisons = {}
    if aware_key in daily_tables:
        aware_d = daily_tables[aware_key]
        print(f"\nPaired 7-day-block bootstrap 95% CIs ({aware_key} minus rival):")
        for rival in (
            "dtg_no_warning",
            "dtg_no_warning_45kwh",
            "dtg_no_warning_60kwh",
            "dtg_constant_50",
            "dtg_constant_70",
            "dtg_constant_95",
            f"dtg_simple_rule_p{int(ref_pen)}",
        ):
            if rival not in daily_tables:
                continue
            riv_d = daily_tables[rival]
            eens_ci = risk.block_bootstrap_ci(
                (aware_d["critical_unserved_kwh"] - riv_d["critical_unserved_kwh"]).to_numpy(), aware_d.index
            )
            cost_ci = risk.block_bootstrap_ci(
                (aware_d["running_cost_inr"] - riv_d["running_cost_inr"]).to_numpy(), aware_d.index
            )
            comparisons[rival] = {
                "eens_diff_kwh_per_day": [round(v, 4) for v in eens_ci],
                "cost_diff_inr_per_day": [round(v, 2) for v in cost_ci],
            }
            print(
                f"  vs {rival:24s} EENS/d {eens_ci[0]:+.3f} [{eens_ci[1]:+.3f}, {eens_ci[2]:+.3f}] | "
                f"cost/d {cost_ci[0]:+.1f} [{cost_ci[1]:+.1f}, {cost_ci[2]:+.1f}] INR"
            )

    if out_dir is not None:
        payload = base_meta | {
            "arms": results,
            "comparisons_vs_ref_aware": comparisons,
        }
        _write_json_atomic(out_dir / "summary.json", payload)


if __name__ == "__main__":
    main()
