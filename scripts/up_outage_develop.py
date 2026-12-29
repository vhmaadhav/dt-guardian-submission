"""Develop the outage-risk forecast on Bareilly. Mathura stays sealed. Kaggle only.

Lines are found from the first 180 days. The frozen model is refitted at the start of each quarter on
everything before it. Also reports paired 7-day-block bootstrap intervals, power-on catch rate,
leave-one-line-out (LOLO) zero-shot transfer across lines, and single-thread edge latency/size.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.forecasting import outage_risk as risk
from dtg.forecasting.up_meters import load_voltage


def _caught_per_forecast(y: np.ndarray, p: np.ndarray, k: int = 10) -> np.ndarray:
    tie = 1e-9 * np.random.default_rng(0).random(y.shape)
    top = np.argsort(-(p + tie), axis=1)[:, :k]
    return np.take_along_axis(y, top, axis=1).sum(axis=1)


def _eval_report(
    label: str,
    y: np.ndarray,
    p: np.ndarray,
    rules: dict[str, np.ndarray],
    line: np.ndarray,
    when: pd.DatetimeIndex,
    out_now: np.ndarray,
) -> dict:
    methods = {"ours": p} | rules
    flat = float(((rules["always the average"] - y) ** 2).mean())
    print(f"\n=== {label}: {len(y)} day-ahead forecasts, cut share {y.mean():.4f} ===")
    metrics = {}
    for name, r in methods.items():
        b = float(((r - y) ** 2).mean())
        sk = 100.0 * (1.0 - b / flat) if flat > 0 else float("nan")
        a = risk.auc(y, r)
        metrics[name] = {"brier": round(b, 5), "skill_pct": round(sk, 2), "auc": round(a, 4)}
        print(f"  {name:40s} Brier {b:.5f}  skill {sk:5.1f} %  AUC {a:.3f}")

    # Paired 7-day-block bootstrap CIs on Brier differences
    b_ours = ((p - y) ** 2).mean(axis=1)
    brier_ci = {}
    print("\npaired 7-day-block bootstrap 95% CIs (Brier ours - rival; < 0 means ours is better):")
    for rival in ("how often near this time, last 28 days", "always the average"):
        b_riv = ((rules[rival] - y) ** 2).mean(axis=1)
        m, lo, hi = risk.block_bootstrap_ci(b_ours - b_riv, when)
        brier_ci[rival] = [round(m, 5), round(lo, 5), round(hi, 5)]
        print(f"  vs {rival:38s} {m:+.5f} [{lo:+.5f}, {hi:+.5f}]")

    # Top-10 warning catch (all forecasts & issued while power is ON)
    print("\nwarn for 10 of next 96 quarter hours (2.5 h): share of cut time caught")
    denom = y.sum(axis=1)
    c_ours = _caught_per_forecast(y, p)
    catch_all, catch_on = {}, {}
    on_mask = out_now < 0.5
    for name, r in methods.items():
        c = _caught_per_forecast(y, r)
        pct_all = 100.0 * c.sum() / denom.sum() if denom.sum() > 0 else float("nan")
        pct_on = 100.0 * c[on_mask].sum() / denom[on_mask].sum() if denom[on_mask].sum() > 0 else float("nan")
        catch_all[name] = round(float(pct_all), 2)
        catch_on[name] = round(float(pct_on), 2)
        print(f"  {name:40s} all {pct_all:5.1f} % | power-on {pct_on:5.1f} %")

    riv_name = "how often near this time, last 28 days"
    c_riv = _caught_per_forecast(y, rules[riv_name])
    cm, clo, chi = risk.block_ratio_diff_ci(c_ours, c_riv, denom, when)
    catch_ci_all = [round(100 * cm, 2), round(100 * clo, 2), round(100 * chi, 2)]
    cm_on, clo_on, chi_on = risk.block_ratio_diff_ci(
        c_ours[on_mask], c_riv[on_mask], denom[on_mask], when[on_mask]
    )
    catch_ci_on = [round(100 * cm_on, 2), round(100 * clo_on, 2), round(100 * chi_on, 2)]
    print(
        f"  catch diff vs 28d (all): {catch_ci_all[0]:+.2f}% [{catch_ci_all[1]:+.2f}, {catch_ci_all[2]:+.2f}]"
    )
    print(f"  catch diff vs 28d (on):  {catch_ci_on[0]:+.2f}% [{catch_ci_on[1]:+.2f}, {catch_ci_on[2]:+.2f}]")

    by_line = {}
    print("\nby line: hours out a day, AUC ours, AUC best rule")
    for k in sorted(set(line)):
        i = line == k
        best = max(risk.auc(y[i], r[i]) for r in rules.values())
        a_ours = risk.auc(y[i], p[i])
        by_line[int(k)] = {
            "hours_out_day": round(float(24 * y[i].mean()), 2),
            "auc_ours": round(a_ours, 3),
            "auc_best_rule": round(best, 3),
        }
        print(f"  {k}: {24 * y[i].mean():.2f}  {a_ours:.3f}  {best:.3f}")

    bins = np.digitize(p.ravel(), [0.02, 0.05, 0.1, 0.2, 0.3, 0.5])
    cal = []
    print("\ncalibration: forecast chance, what happened (n)")
    for b in range(7):
        i = bins == b
        if i.sum() > 200:
            fc, obs = float(p.ravel()[i].mean()), float(y.ravel()[i].mean())
            cal.append({"forecast": round(fc, 4), "observed": round(obs, 4), "n": int(i.sum())})
            print(f"  {fc:.3f}  {obs:.3f}  ({i.sum()})")

    return {
        "forecasts": int(len(y)),
        "cut_share": round(float(y.mean()), 5),
        "metrics": metrics,
        "brier_diff_ci": brier_ci,
        "catch_all_pct": catch_all,
        "catch_power_on_pct": catch_on,
        "catch_diff_vs_28d_all_pct": catch_ci_all,
        "catch_diff_vs_28d_power_on_pct": catch_ci_on,
        "by_line": by_line,
        "calibration": cal,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default="/kaggle/input")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    v = load_voltage("Bareilly", Path(args.root))
    silent_share = float(v.isna().mean().mean())
    dark = (v < risk.DARK_VOLTS).astype("float32").where(v.notna())
    begin = v.index[v.notna().sum(axis=1) >= 15][0]
    learn_lines = dark.loc[begin : begin + pd.Timedelta(days=180)]
    found = risk.lines(learn_lines)
    print(
        f"from {begin} | silent voltage {100 * silent_share:.1f}% | lines (homes): {[len(g) for g in found]}"
    )
    if not found:
        print("not evaluable: no lines found")
        return

    xs, ys, when_l, line_l = [], [], [], []
    cand_total, kept_total = 0, 0
    sample_series = None
    for k, g in enumerate(found):
        s = risk.line_state(dark, g)
        arr = s.to_numpy(float)
        all_at = np.arange(risk.BACK * risk.DAY, len(arr) - risk.HORIZON + 1)
        all_at = all_at[(all_at + (s.index[0].hour * 60 + s.index[0].minute) // 15) % 24 == 0]
        at = risk.origins(arr, s.index[0])
        cand_total += len(all_at)
        kept_total += len(at)
        if not len(at):
            continue
        if sample_series is None:
            sample_series = (arr, s.index[0], at)
        xs.append(risk.table(arr, s.index[0], at))
        ys.append(risk.truth(arr, at))
        when_l.append(s.index[at])
        line_l.append(np.full(len(at), k))
        print(
            "line", k, "homes", len(g), "forecasts", len(at), "hours out a day", round(24 * ys[-1].mean(), 2)
        )
    if not xs:
        print("not evaluable: no valid origins")
        return

    dropped_share = 1.0 - kept_total / max(cand_total, 1)
    print(f"candidate origins {cand_total}, kept {kept_total}, dropped {100 * dropped_share:.1f}%")

    x, y, line = np.concatenate(xs), np.concatenate(ys), np.concatenate(line_l)
    when = pd.DatetimeIndex(np.concatenate(when_l))
    first = begin + pd.Timedelta(days=180)
    quarters = sorted(set(when[when >= first].to_period("Q")))

    # 1. On-site quarterly refit (same as frozen development model)
    p_onsite, p_lolo, rules = np.full(y.shape, np.nan), np.full(y.shape, np.nan), {}
    last_model = None
    for q in quarters:
        tr = when + pd.Timedelta(days=1) <= max(q.start_time, first)
        te = (when.to_period("Q") == q) & (when >= first)
        model = risk.OutageRisk().fit(x[tr], y[tr])
        last_model = model
        p_onsite[te] = model.predict(x[te])
        for name, r in risk.simple(x[te], float(y[tr].mean())).items():
            rules.setdefault(name, np.full(y.shape, np.nan))[te] = r
        # Leave-one-line-out: predict each line using only the other lines' pre-quarter history
        for k in sorted(set(line[te])):
            tr_k = tr & (line != k)
            te_k = te & (line == k)
            if tr_k.any() and te_k.any():
                p_lolo[te_k] = risk.OutageRisk().fit(x[tr_k], y[tr_k]).predict(x[te_k])

    m = np.isfinite(p_onsite[:, 0])
    out_now = x[m, 0, risk.NAMES.index("out_now")]
    rules_m = {k: r[m] for k, r in rules.items()}
    res_onsite = _eval_report(
        "On-site quarterly refit", y[m], p_onsite[m], rules_m, line[m], when[m], out_now
    )

    ml = m & np.isfinite(p_lolo[:, 0])
    rules_l = {k: r[ml] for k, r in rules.items()}
    res_lolo = _eval_report(
        "Leave-one-line-out (zero-shot line transfer)",
        y[ml],
        p_lolo[ml],
        rules_l,
        line[ml],
        when[ml],
        x[ml, 0, risk.NAMES.index("out_now")],
    )

    # Edge latency and model size (single thread, table + predict)
    assert last_model is not None and sample_series is not None
    arr, start_ts, at_s = sample_series
    last_model.model.params["num_threads"] = 1
    size_mb = len(last_model.model.model_to_string()) / 1e6
    secs = []
    for a in at_s[:30]:
        t0 = time.perf_counter()
        xt = risk.table(arr, start_ts, np.array([a]))
        last_model.model.predict(xt.reshape(-1, xt.shape[2]), num_threads=1)
        secs.append(time.perf_counter() - t0)
    med_s = float(np.median(secs))
    print(f"\nSPEED outage_risk (1 thread, table+predict): {med_s:.4f} s, model {size_mb:.2f} MB")

    gain = pd.Series(last_model.model.feature_importance("gain"), risk.NAMES).sort_values(ascending=False)
    print("most used:", (100 * gain / gain.sum()).head(8).round(1).to_dict())

    if args.out:
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "city": "Bareilly",
            "begin": str(begin),
            "silent_voltage_share": round(silent_share, 4),
            "dropped_origin_share": round(dropped_share, 4),
            "lines_homes": [len(g) for g in found],
            "edge_median_s": round(med_s, 5),
            "model_mb": round(size_mb, 3),
            "onsite": res_onsite,
            "lolo": res_lolo,
        }
        (out_dir / "summary.json").write_text(json.dumps(payload, indent=1) + "\n")


if __name__ == "__main__":
    main()
