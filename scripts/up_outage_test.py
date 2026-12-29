"""Open the sealed Mathura outage-risk test, once. Kaggle only.

Rules: docs/benchmarks/up-outage.md

Evaluates the frozen OutageRisk model (no feature or hyperparameter changes) on Mathura, Uttar Pradesh:
  - Primary arm (`onsite_primary`): refit quarterly on Bareilly + Mathura targets ending before each quarter.
  - Secondary arm (`zero_shot_secondary`): refit quarterly on Bareilly targets ending before each quarter.

Mathura voltage is loaded with ``open_test=True`` only here. Use ``--smoke`` for synthetic local verification.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.forecasting import outage_risk as risk
from dtg.forecasting.up_meters import load_voltage

NON_CONSTANT_RULES = (
    "same as yesterday",
    "how often at this time, last 7 days",
    "how often near this time, last 7 days",
    "how often near this time, last 28 days",
    "recalibrated 28-day rule",
)


def _git_meta() -> dict:
    try:
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], text=True).strip())
        return {"git_sha": sha, "git_dirty": dirty}
    except Exception:
        return {"git_sha": "unknown", "git_dirty": None}


def _caught_per_forecast(y: np.ndarray, p: np.ndarray, k: int = 10) -> np.ndarray:
    tie = 1e-9 * np.random.default_rng(0).random(y.shape)
    top = np.argsort(-(p + tie), axis=1)[:, :k]
    return np.take_along_axis(y, top, axis=1).sum(axis=1)


def _fit_recalibrated_28d(x_tr: np.ndarray, y_tr: np.ndarray, base: float) -> tuple[float, float]:
    """2-parameter linear shrinkage of the 28-day near-time rate fitted strictly on pre-quarter targets."""
    idx = risk.NAMES.index("near_month")
    raw = x_tr[..., idx].ravel()
    feat = np.where(np.isfinite(raw), raw, base)
    target = y_tr.ravel()
    var = float(np.var(feat))
    if var < 1e-12:
        return float(target.mean()), 0.0
    slope = float(np.cov(feat, target, ddof=0)[0, 1] / var)
    intercept = float(target.mean() - slope * feat.mean())
    return intercept, slope


def _apply_recalibrated_28d(x_te: np.ndarray, base: float, coef: tuple[float, float]) -> np.ndarray:
    idx = risk.NAMES.index("near_month")
    raw = x_te[..., idx]
    feat = np.where(np.isfinite(raw), raw, base)
    a, b = coef
    return np.clip(a + b * feat, 0.0, 1.0)


def _extract_city(
    v: pd.DataFrame,
) -> tuple[pd.Timestamp, list[list[str]], np.ndarray, np.ndarray, pd.DatetimeIndex, np.ndarray, dict]:
    silent_share = float(v.isna().mean().mean())
    dark = (v < risk.DARK_VOLTS).astype("float32").where(v.notna())
    enough = v.index[v.notna().sum(axis=1) >= 15]
    empty_x = np.empty((0, risk.HORIZON, len(risk.NAMES)))
    empty_y = np.empty((0, risk.HORIZON))
    if not len(enough):
        return (
            v.index[0],
            [],
            empty_x,
            empty_y,
            pd.DatetimeIndex([]),
            np.empty(0, dtype=int),
            {"silent_voltage_share": round(silent_share, 4), "dropped_origin_share": 1.0},
        )
    begin = enough[0]
    first = begin + pd.Timedelta(days=180)
    found = risk.lines(dark.loc[begin:first])
    if not found:
        return (
            begin,
            [],
            empty_x,
            empty_y,
            pd.DatetimeIndex([]),
            np.empty(0, dtype=int),
            {"silent_voltage_share": round(silent_share, 4), "dropped_origin_share": 1.0},
        )
    xs, ys, when_l, line_l = [], [], [], []
    cand_total, kept_total = 0, 0
    unique_cut_qh, cut_days_set = 0, set()
    kept_pre24, drop_pre24 = [], []
    sample = None
    for k, g in enumerate(found):
        s = risk.line_state(dark, g)
        arr = s.to_numpy(float)
        # Count unique post-warmup (line, timestamp) dark quarter-hours without 4x origin overlap
        post_s = s.loc[s.index >= first]
        post_dark = post_s.dropna() >= 0.5
        unique_cut_qh += int(post_dark.sum())
        cut_days_set.update(post_dark.index[post_dark].normalize().tolist())

        all_at = np.arange(risk.BACK * risk.DAY, len(arr) - risk.HORIZON + 1)
        all_at = all_at[(all_at + (s.index[0].hour * 60 + s.index[0].minute) // 15) % 24 == 0]
        at = risk.origins(arr, s.index[0])
        cand_total += len(all_at)
        kept_total += len(at)
        at_set = set(at.tolist())
        for a in all_at:
            if s.index[a] < first:
                continue
            pre = arr[a - risk.DAY : a]
            rate = float(np.nanmean(pre >= 0.5)) if np.isfinite(pre).any() else np.nan
            if np.isfinite(rate):
                (kept_pre24 if int(a) in at_set else drop_pre24).append(rate)
        if not len(at):
            continue
        if sample is None:
            sample = (arr, s.index[0], at)
        xs.append(risk.table(arr, s.index[0], at))
        ys.append(risk.truth(arr, at))
        when_l.append(s.index[at])
        line_l.append(np.full(len(at), k, dtype=int))
    if not xs:
        return (
            begin,
            found,
            empty_x,
            empty_y,
            pd.DatetimeIndex([]),
            np.empty(0, dtype=int),
            {"silent_voltage_share": round(silent_share, 4), "dropped_origin_share": 1.0},
        )
    dropped = 1.0 - kept_total / max(cand_total, 1)
    meta = {
        "silent_voltage_share": round(silent_share, 4),
        "dropped_origin_share": round(dropped, 4),
        "candidate_origins": int(cand_total),
        "kept_origins": int(kept_total),
        "unique_post_warmup_cut_qh": int(unique_cut_qh),
        "unique_post_warmup_cut_days": int(len(cut_days_set)),
        "pre24h_cut_rate_kept_origins": round(float(np.mean(kept_pre24)), 4) if kept_pre24 else None,
        "pre24h_cut_rate_dropped_origins": round(float(np.mean(drop_pre24)), 4) if drop_pre24 else None,
        "sample": sample,
    }
    return (
        begin,
        found,
        np.concatenate(xs),
        np.concatenate(ys),
        pd.DatetimeIndex(np.concatenate(when_l)),
        np.concatenate(line_l),
        meta,
    )


def _score_arm(
    y: np.ndarray,
    p: np.ndarray,
    rules: dict[str, np.ndarray],
    line: np.ndarray,
    when: pd.DatetimeIndex,
    out_now: np.ndarray,
) -> dict:
    methods = {"ours": p} | rules
    flat = float(((rules["always the average"] - y) ** 2).mean())
    metrics = {}
    for name, r in methods.items():
        b = float(((r - y) ** 2).mean())
        sk = 100.0 * (1.0 - b / flat) if flat > 0 else float("nan")
        metrics[name] = {"brier": round(b, 5), "skill_pct": round(sk, 2), "auc": round(risk.auc(y, r), 4)}

    b_ours = ((p - y) ** 2).mean(axis=1)
    brier_ci = {}
    for rival in (*NON_CONSTANT_RULES, "always the average"):
        b_riv = ((rules[rival] - y) ** 2).mean(axis=1)
        m, lo, hi = risk.block_bootstrap_ci(b_ours - b_riv, when)
        brier_ci[rival] = [round(m, 5), round(lo, 5), round(hi, 5)]

    denom = y.sum(axis=1)
    on_mask = out_now < 0.5
    c_ours = _caught_per_forecast(y, p)
    catch_all, catch_on, c_by_rule = {}, {}, {}
    for name, r in methods.items():
        c = _caught_per_forecast(y, r)
        c_by_rule[name] = c
        catch_all[name] = round(float(100.0 * c.sum() / denom.sum()), 2) if denom.sum() > 0 else float("nan")
        catch_on[name] = (
            round(float(100.0 * c[on_mask].sum() / denom[on_mask].sum()), 2)
            if denom[on_mask].sum() > 0
            else float("nan")
        )
    best_catch_rule = max(NON_CONSTANT_RULES, key=lambda n: catch_on[n])
    catch_diff = {}
    for label, rname in (
        ("vs_28d_rule", "how often near this time, last 28 days"),
        ("vs_best_catch_rule", best_catch_rule),
    ):
        cm, clo, chi = risk.block_ratio_diff_ci(c_ours, c_by_rule[rname], denom, when)
        cm_on, clo_on, chi_on = risk.block_ratio_diff_ci(
            c_ours[on_mask], c_by_rule[rname][on_mask], denom[on_mask], when[on_mask]
        )
        catch_diff[label] = {
            "rule": rname,
            "all_pct": [round(100 * cm, 2), round(100 * clo, 2), round(100 * chi, 2)],
            "power_on_pct": [round(100 * cm_on, 2), round(100 * clo_on, 2), round(100 * chi_on, 2)],
        }

    by_line = {}
    for k in sorted(set(line)):
        i = line == k
        best = max(risk.auc(y[i], r[i]) for r in rules.values())
        by_line[int(k)] = {
            "forecasts": int(i.sum()),
            "hours_out_day": round(float(24 * y[i].mean()), 2),
            "auc_ours": round(risk.auc(y[i], p[i]), 3),
            "auc_best_rule": round(best, 3),
        }

    # Calibration with per-bin 7-day-block bootstrap CIs on (observed - forecast)
    bins = np.digitize(p, [0.02, 0.05, 0.1, 0.2, 0.3, 0.5])
    cal, cal_ok = [], True
    for b in range(7):
        mask = bins == b
        n_cells = int(mask.sum())
        if n_cells > 200:
            fc = float(p[mask].mean())
            obs = float(y[mask].mean())
            tol = max(0.03, 0.25 * fc)
            ok = abs(obs - fc) <= tol
            cal_ok = cal_ok and ok
            # Forecast-level ratio bootstrap of (obs - fc) inside this bin
            num_o = np.where(mask, y, 0.0).sum(axis=1)
            num_f = np.where(mask, p, 0.0).sum(axis=1)
            den_b = mask.sum(axis=1).astype(float)
            em, elo, ehi = risk.block_ratio_diff_ci(num_o, num_f, den_b, when)
            cal.append(
                {
                    "forecast": round(fc, 4),
                    "observed": round(obs, 4),
                    "obs_minus_fc_ci": [round(em, 4), round(elo, 4), round(ehi, 4)],
                    "n": n_cells,
                    "ok": ok,
                }
            )

    verdict = {
        "primary_better_than_all_simple_rules": bool(all(brier_ci[r][2] < 0 for r in NON_CONSTANT_RULES)),
        "useful_better_than_average": bool(brier_ci["always the average"][2] < 0),
        "honest_chances_calibrated": bool(cal_ok and len(cal) >= 3),
    }
    return {
        "forecasts": int(len(y)),
        "overlapping_cut_qh": int(y.sum()),
        "cut_share": round(float(y.mean()), 5),
        "metrics": metrics,
        "brier_diff_ci": brier_ci,
        "catch_all_pct": catch_all,
        "catch_power_on_pct": catch_on,
        "catch_diff": catch_diff,
        "by_line": by_line,
        "calibration": cal,
        "verdict": verdict,
    }


def run_eval(v_bareilly: pd.DataFrame, v_mathura: pd.DataFrame, rounds: int = 200) -> dict:
    _, found_b, xb, yb, wb, _, _ = _extract_city(v_bareilly)
    begin_m, found_m, xm, ym, wm, lm, meta_m = _extract_city(v_mathura)
    first_m = begin_m + pd.Timedelta(days=180)
    post_mask = wm >= first_m
    n_blocks = (
        int(((wm[post_mask].normalize() - wm[post_mask].normalize().min()).days // 7).nunique())
        if post_mask.any()
        else 0
    )
    header = _git_meta() | {
        "test": "mathura_outage",
        "bareilly_lines_homes": [len(g) for g in found_b],
        "mathura_begin": str(begin_m),
        "mathura_score_from": str(first_m),
        "mathura_lines_homes": [len(g) for g in found_m],
        "silent_voltage_share": meta_m["silent_voltage_share"],
        "dropped_origin_share": meta_m["dropped_origin_share"],
        "unique_post_warmup_cut_qh": meta_m.get("unique_post_warmup_cut_qh", 0),
        "unique_post_warmup_cut_days": meta_m.get("unique_post_warmup_cut_days", 0),
        "seven_day_blocks": n_blocks,
        "pre24h_cut_rate_kept_origins": meta_m.get("pre24h_cut_rate_kept_origins"),
        "pre24h_cut_rate_dropped_origins": meta_m.get("pre24h_cut_rate_dropped_origins"),
    }
    if not found_m or not len(ym) or not post_mask.any():
        return header | {"evaluable": False, "reason": "no lines or valid post-warmup origins in Mathura"}
    if meta_m.get("unique_post_warmup_cut_qh", 0) < 100:
        return header | {"evaluable": False, "reason": "fewer than 100 unique cut quarter-hours"}
    if meta_m.get("unique_post_warmup_cut_days", 0) < 10:
        return header | {"evaluable": False, "reason": "fewer than 10 cut days after warmup"}
    if n_blocks < 6:
        return header | {"evaluable": False, "reason": f"fewer than 6 seven-day blocks ({n_blocks})"}

    p_onsite = np.full(ym.shape, np.nan)
    p_zero = np.full(ym.shape, np.nan)
    rules: dict[str, np.ndarray] = {}
    last_model = None
    for q in sorted(set(wm[post_mask].to_period("Q"))):
        cutoff = max(q.start_time, first_m)
        tr_b = wb + pd.Timedelta(days=1) <= cutoff
        tr_m = wm + pd.Timedelta(days=1) <= cutoff
        te_m = (wm.to_period("Q") == q) & post_mask
        if not te_m.any():
            continue
        base_rate = float(ym[tr_m].mean()) if tr_m.any() else float(yb[tr_b].mean())
        x_tr = np.concatenate([xb[tr_b], xm[tr_m]]) if tr_m.any() else xb[tr_b]
        y_tr = np.concatenate([yb[tr_b], ym[tr_m]]) if tr_m.any() else yb[tr_b]
        recal_coef = _fit_recalibrated_28d(x_tr, y_tr, base_rate)
        q_rules = risk.simple(xm[te_m], base_rate) | {
            "recalibrated 28-day rule": _apply_recalibrated_28d(xm[te_m], base_rate, recal_coef)
        }
        for name, r in q_rules.items():
            rules.setdefault(name, np.full(ym.shape, np.nan))[te_m] = r
        m_on = risk.OutageRisk(rounds=rounds).fit(x_tr, y_tr)
        last_model = m_on
        p_onsite[te_m] = m_on.predict(xm[te_m])
        if tr_b.any():
            m_zs = risk.OutageRisk(rounds=rounds).fit(xb[tr_b], yb[tr_b])
            p_zero[te_m] = m_zs.predict(xm[te_m])

    m = np.isfinite(p_onsite[:, 0])
    out_now = xm[m, 0, risk.NAMES.index("out_now")]
    rules_m = {k: r[m] for k, r in rules.items()}
    onsite_res = _score_arm(ym[m], p_onsite[m], rules_m, lm[m], wm[m], out_now)

    mz = m & np.isfinite(p_zero[:, 0])
    rules_z = {k: r[mz] for k, r in rules.items()}
    zero_res = _score_arm(ym[mz], p_zero[mz], rules_z, lm[mz], wm[mz], xm[mz, 0, risk.NAMES.index("out_now")])

    assert last_model is not None and meta_m["sample"] is not None
    arr, start_ts, at_s = meta_m["sample"]
    size_mb = len(last_model.model.model_to_string()) / 1e6
    secs = []
    for a in at_s[:30]:
        t0 = time.perf_counter()
        xt = risk.table(arr, start_ts, np.array([a]))
        last_model.model.predict(xt.reshape(-1, xt.shape[2]), num_threads=1)
        secs.append(time.perf_counter() - t0)
    med_s = float(np.median(secs))

    return header | {
        "evaluable": True,
        "span": [str(wm[m].min())[:10], str(wm[m].max())[:10]],
        "edge": {
            "median_s_one_thread": round(med_s, 5),
            "model_mb": round(size_mb, 3),
            "passes_edge_limit": bool(med_s <= 1.0 and size_mb <= 5.0),
        },
        "onsite_primary": onsite_res,
        "zero_shot_secondary": zero_res,
    }


def _synthetic_city(days: int = 260, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2019-07-01", periods=days * 480, freq="3min")
    data = {}
    for g in range(3):
        cut = np.zeros(len(idx), dtype=bool)
        h0 = (8 + 5 * g) * 20
        for d in range(days):
            if rng.random() < 0.65:
                cut[d * 480 + h0 : d * 480 + h0 + 40] = True
        for j in range(5):
            v = np.where(cut, 0.0, 230.0 + rng.normal(0, 2.0, len(idx)))
            data[f"M{g}_{j}"] = v.astype("float32")
    return pd.DataFrame(data, index=idx)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default="/kaggle/input")
    ap.add_argument("--out", default="")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()

    out_file = Path(args.out) / "mathura_outage.json" if args.out else None
    if out_file is not None and out_file.exists():
        raise FileExistsError(f"Refusing to overwrite sealed test output: {out_file}")

    if args.smoke:
        res = {"synthetic": True} | run_eval(
            _synthetic_city(260, seed=1), _synthetic_city(260, seed=2), rounds=40
        )
    else:
        root = Path(args.root)
        v_b = load_voltage("Bareilly", root)
        v_m = load_voltage("Mathura", root, open_test=True)
        res = run_eval(v_b, v_m, rounds=200)

    text = json.dumps(res, indent=1)
    print(text)
    if out_file is not None:
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(text + "\n")


if __name__ == "__main__":
    main()
