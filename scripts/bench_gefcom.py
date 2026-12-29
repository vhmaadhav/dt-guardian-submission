"""Run the GEFCom2014 load-track benchmark (#117): protocol with dev and test rounds, one evaluation loop.

Usage (run with the repo venv; see docs/benchmarks/gefcom2014.md):
    python scripts/fetch_gefcom2014.py                       # once, needs network: data/raw/gefcom2014/
    python -I scripts/bench_gefcom.py --fast                 # smoke: one round (Task 4). Not a result.
    python -I scripts/bench_gefcom.py --skip-lgbm            # cheap baselines on all 12 rounds (no LightGBM)
    python -I scripts/bench_gefcom.py --out DIR              # full protocol run (dev selection, then reports)

Full protocol: (1) choose the calibration window and the Vanilla coding on the dev rounds (4, 5, 6) only, and
write dev_selection.json before any test-round score is computed; (2) score the pre-registered defaults, the
dev-selected settings and the baselines on all 12 rounds; (3) headline numbers are the nine test rounds
(7 to 15),
with all 12 as a secondary table.

Default output: outputs/bench/gefcom2014/ (full) or outputs/bench/gefcom2014-fast/ (smoke).
Both are gitignored.
Writes: dev_selection.json, dev_scores.csv, scores.csv, summary.md, published_leaderboard_load.csv,
manifest.json.

Deterministic: fixed seeds from config/assumptions.yaml, one thread. The full protocol needs Kaggle (about 50
LightGBM evaluations).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dtg.bench.gefcom import (  # noqa: E402
    CAL_DAYS,
    CAL_DAYS_CANDIDATES,
    DEV_TASKS,
    LASSO_PAPER_AVERAGE,
    LASSO_PAPER_REF,
    LEADERBOARD_REF,
    SCORED_TASKS,
    TEST_TASKS,
    VANILLA_CODINGS,
    GefcomLoad,
    LightGBMCQR,
    SeasonalNaive364,
    SeasonalNaiveOfficial,
    VanillaScenario,
    evaluate,
    read_leaderboard_load,
    select_on_dev,
)

DATA_DIR = ROOT / "data" / "raw" / "gefcom2014"
COMMITTED_MANIFEST = ROOT / "data" / "gefcom2014_manifest.json"
FAST_TASKS = (4,)
DEFAULT_OUT = ROOT / "outputs" / "bench" / "gefcom2014"
DEFAULT_FAST_OUT = ROOT / "outputs" / "bench" / "gefcom2014-fast"

# Method labels. The dev sweep uses lgbm_cal{w}d and the Vanilla names; reported rows use the labels below.
VANILLA_CAT = "vanilla_mlr_scenarios"  # categorical coding, the default
VANILLA_NUM = "vanilla_numeric_sensitivity"  # literal numeric coding
SEASONAL_OFFICIAL = "seasonal_naive_official"
SEASONAL_364 = "seasonal_naive_364d"
PREREG = "lgbm_cqr_prereg"  # untouched defaults (CAL_DAYS = 365), all 12 rounds
SELECTED = "lgbm_cqr_selected"  # calibration window chosen on dev
ORACLE = "lgbm_oracle_selected"  # actual temperatures, upper bound, not a forecast
ORACLE_PREREG = "lgbm_oracle_prereg"  # the same oracle with the pre-registered defaults (smoke only)
METHOD_ORDER = (SEASONAL_OFFICIAL, SEASONAL_364, VANILLA_CAT, VANILLA_NUM, PREREG, SELECTED, ORACLE)


def git_head() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--fast", action="store_true", help="smoke run: Task 4 only, defaults; not a result")
    parser.add_argument("--skip-lgbm", action="store_true", help="omit every LightGBM variant")
    parser.add_argument("--out", type=Path, default=None, help="output directory (default under outputs/)")
    return parser.parse_args(argv)


def vanilla_model(coding: str) -> VanillaScenario:
    return VanillaScenario(coding=coding)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    load_root = DATA_DIR / "L" / "Load"
    if not load_root.is_dir():
        print("GEFCom2014 data not found. Run: python scripts/fetch_gefcom2014.py", file=sys.stderr)
        return 1
    archive = GefcomLoad(load_root)
    out_dir = (args.out or (DEFAULT_FAST_OUT if args.fast else DEFAULT_OUT)).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    lgbm = not args.skip_lgbm

    if args.fast:
        tasks = [archive.task(k) for k in FAST_TASKS]
        methods = [
            SeasonalNaiveOfficial(),
            SeasonalNaive364(),
            vanilla_model("categorical"),
            vanilla_model("numeric"),
        ]
        methods[2].name, methods[3].name = VANILLA_CAT, VANILLA_NUM
        if lgbm:
            prereg = LightGBMCQR(calibration_days=CAL_DAYS)
            prereg.name = PREREG
            methods += [prereg, _oracle(archive, CAL_DAYS, name=ORACLE_PREREG)]
        scores = _run(methods, tasks)
        write_outputs(out_dir, scores, None, None, archive, fast=True, lgbm=lgbm)
        return 0

    # Step 1: dev selection. Only DEV_TASKS are scored here.
    dev_tasks = [archive.task(k) for k in DEV_TASKS]
    dev_rows: list[dict] = []
    cal_candidates = [f"lgbm_cal{w}d" for w in CAL_DAYS_CANDIDATES]
    if lgbm:
        for window in CAL_DAYS_CANDIDATES:
            model = LightGBMCQR(calibration_days=window)
            model.name = f"lgbm_cal{window}d"
            dev_rows += evaluate(model, dev_tasks)
    vanilla_candidates = [VANILLA_CAT, VANILLA_NUM]
    for coding, name in zip(VANILLA_CODINGS, vanilla_candidates, strict=True):
        model = vanilla_model(coding)
        model.name = name
        dev_rows += evaluate(model, dev_tasks)
    chosen_vanilla = select_on_dev(dev_rows, vanilla_candidates, default=VANILLA_CAT)
    chosen_cal = None
    if lgbm:
        chosen_cal = int(
            select_on_dev(dev_rows, cal_candidates, default=f"lgbm_cal{CAL_DAYS}d")
            .removeprefix("lgbm_cal")
            .removesuffix("d")
        )
    selection = {
        "dev_tasks": list(DEV_TASKS),
        "test_tasks": list(TEST_TASKS),
        "rule": "lowest mean pinball over dev rounds; ties keep the pre-registered default",
        "calibration_days_candidates": list(CAL_DAYS_CANDIDATES) if lgbm else [],
        "calibration_days_default": CAL_DAYS,
        "calibration_days_chosen": chosen_cal,
        "vanilla_candidates": vanilla_candidates,
        "vanilla_default": VANILLA_CAT,
        "vanilla_chosen": chosen_vanilla,
        "dev_mean_pinball": {
            name: float(np.mean([r["pinball"] for r in dev_rows if r["method"] == name]))
            for name in (cal_candidates if lgbm else []) + vanilla_candidates
        },
    }
    pd.DataFrame(dev_rows).to_csv(out_dir / "dev_scores.csv", index=False, float_format="%.6f")
    (out_dir / "dev_selection.json").write_text(json.dumps(selection, indent=2) + "\n", encoding="utf-8")
    print(f"dev selection written: calibration_days={chosen_cal} vanilla={chosen_vanilla}", flush=True)

    # Step 2: all 12 rounds. Test rounds are read only for reporting, after the choices above are fixed.
    all_tasks = [archive.task(k) for k in SCORED_TASKS]
    vanilla_cat = vanilla_model("categorical")
    vanilla_cat.name = VANILLA_CAT
    vanilla_num = vanilla_model("numeric")
    vanilla_num.name = VANILLA_NUM
    methods = [SeasonalNaiveOfficial(), SeasonalNaive364(), vanilla_cat, vanilla_num]
    if lgbm:
        prereg = LightGBMCQR(calibration_days=CAL_DAYS)
        prereg.name = PREREG
        selected = LightGBMCQR(calibration_days=chosen_cal)
        selected.name = SELECTED
        methods += [prereg, selected, _oracle(archive, chosen_cal, name=ORACLE)]
    scores = _run(methods, all_tasks)
    write_outputs(out_dir, scores, selection, dev_rows, archive, fast=False, lgbm=lgbm)
    return 0


def _oracle(archive: GefcomLoad, window: int, name: str) -> LightGBMCQR:
    model = LightGBMCQR(oracle_frame=archive.frame, calibration_days=window)
    model.name = name
    return model


def _run(methods, tasks) -> pd.DataFrame:
    rows: list[dict] = []
    for method in methods:
        method_rows = evaluate(method, tasks)
        rows += method_rows
        print(
            f"{method.name}: "
            + ", ".join(
                f"{r['month']} pinball {r['pinball']:.4f} cov80 {r['coverage80']:.3f}" for r in method_rows
            ),
            flush=True,
        )
    frame = pd.DataFrame(rows)
    frame["split"] = np.where(frame["task"].isin(DEV_TASKS), "dev", "test")
    return frame


def write_outputs(out_dir, scores, selection, dev_rows, archive, fast: bool, lgbm: bool) -> None:
    scores.to_csv(out_dir / "scores.csv", index=False, float_format="%.6f")
    leaderboard = read_leaderboard_load(DATA_DIR / "Provisional_Leaderboard_V2.xlsx")
    leaderboard.round(5).to_csv(out_dir / "published_leaderboard_load.csv")
    (out_dir / "summary.md").write_text(
        build_markdown(scores, leaderboard, selection, fast=fast, lgbm=lgbm), encoding="utf-8"
    )
    committed = json.loads(COMMITTED_MANIFEST.read_text(encoding="utf-8"))
    manifest = {
        "mode": "fast" if fast else "protocol",
        "lgbm": lgbm,
        "tasks": sorted(scores["task"].unique().tolist()),
        "methods": list(scores["method"].drop_duplicates()),
        "dev_selection": selection,
        "archive_sha256": committed["archive_sha256"],
        "git_head": git_head(),
        "config_seed": "config/assumptions.yaml forecasting.seed",
        "lightgbm_threads": 1,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out_dir}/scores.csv, summary.md, manifest.json", flush=True)


def rank_against_teams(ours: float, leaderboard: pd.DataFrame) -> tuple[int, int, list[tuple[str, float]]]:
    """Rank by mean weekly pinball among teams with all 12 weeks. The official 'Rating' is not reproduced."""
    teams = leaderboard.drop(index="Benchmark - Load", errors="ignore").dropna()
    means = teams.mean(axis=1).sort_values()
    rank = int((means < ours).sum()) + 1
    return rank, len(means), list(means.head(5).items())


def _pivot(scores: pd.DataFrame, column: str, tasks) -> pd.DataFrame:
    wide = scores[scores["task"].isin(tasks)].pivot(index="task", columns="method", values=column)
    return wide.reindex(columns=[m for m in METHOD_ORDER if m in wide.columns])


def _split_means(scores: pd.DataFrame, tasks) -> pd.DataFrame:
    subset = scores[scores["task"].isin(tasks)]
    grouped = subset.groupby("method")[["pinball", "coverage80"]].mean()
    return grouped.reindex([m for m in METHOD_ORDER if m in grouped.index])


def _days(value) -> str:
    return f"{value} days" if value is not None else "n/a (LightGBM omitted)"


def _md_mean_table(means: pd.DataFrame, label: str) -> list[str]:
    lines = [f"| method ({label}) | mean pinball | mean coverage80 |", "|---|---|---|"]
    for name, row in means.iterrows():
        lines.append(f"| `{name}` | {row['pinball']:.3f} | {row['coverage80']:.3f} |")
    return lines


def build_markdown(scores: pd.DataFrame, leaderboard: pd.DataFrame, selection, fast: bool, lgbm: bool) -> str:
    months = scores.drop_duplicates("task").set_index("task")["month"]
    if fast:
        status = (
            "**SMOKE RUN (one round, Task 4 = Jan 2011, pre-registered defaults). "
            "Not a result, not a ranking.**"
        )
    else:
        status = "**PROTOCOL RUN.** Dev rounds 4 to 6 chose the settings. Headline = test rounds 7 to 15."
    if not lgbm:
        status += " LightGBM rows omitted (`--skip-lgbm`)."
    lines = [
        "# GEFCom2014 load track: benchmark (#117)",
        "",
        status,
        "",
        "Pinball loss = mean over the 99 quantiles 0.01..0.99 and over the hours of the month; "
        "lower is better. "
        "Coverage80 = share of hours inside the 0.10..0.90 band (nominal 0.80). Protocol: "
        "docs/benchmarks/gefcom2014.md.",
        "",
    ]
    if selection is not None:
        lines += [
            "## Dev selection (rounds 4 to 6 only, fixed before any test score)",
            "",
            "| candidate | mean dev pinball |",
            "|---|---|",
        ]
        for name, value in selection["dev_mean_pinball"].items():
            lines.append(f"| `{name}` | {value:.3f} |")
        lines += [
            "",
            f"- Calibration window chosen: **{_days(selection['calibration_days_chosen'])}** "
            f"(pre-registered default {CAL_DAYS}).",
            f"- Vanilla coding chosen: **`{selection['vanilla_chosen']}`** (default `{VANILLA_CAT}`).",
            "",
        ]
    if not fast:
        test = _split_means(scores, TEST_TASKS)
        allr = _split_means(scores, SCORED_TASKS)
        lines += ["## Headline: test rounds 7 to 15 (9 rounds)", ""]
        lines += _md_mean_table(test, "test")
        lines += ["", "## Secondary: all 12 rounds (4 to 15, includes dev rounds)", ""]
        lines += _md_mean_table(allr, "all 12")
        lines += [""]
    lines += [
        "## Pinball per round",
        "",
        _md_table(_pivot(scores, "pinball", sorted(scores["task"].unique())), months),
    ]
    lines += [
        "",
        "## Coverage80 per round",
        "",
        _md_table(_pivot(scores, "coverage80", sorted(scores["task"].unique())), months),
        "",
    ]
    if not fast and lgbm and PREREG in set(scores["method"]):
        all_means = _split_means(scores, SCORED_TASKS)
        ours = float(all_means.loc[SELECTED, "pinball"])
        rank, n_teams, top = rank_against_teams(ours, leaderboard)
        top_text = ", ".join(f"{name} {value:.3f}" for name, value in top)
        lines += [
            "## Rank among published teams (secondary, all 12 rounds)",
            "",
            f"- `{SELECTED}` mean pinball over the 12 rounds: **{ours:.3f}**. "
            f"Among the {n_teams} teams with all 12 "
            f"weekly scores it would rank **{rank}** (lower first). Top five: {top_text}. "
            "Not the official score.",
            "",
        ]
    if not fast:
        benchmark = leaderboard.loc["Benchmark - Load"]
        pinball = _pivot(scores, "pinball", SCORED_TASKS)
        lines += ["## Reproduction check: official benchmark vs leaderboard row `Benchmark - Load`", ""]
        lines += ["| task | week | ours | leaderboard | abs diff |", "|---|---|---|---|---|"]
        for task in SCORED_TASKS:
            week = task - 3
            ours_bm = float(pinball.loc[task, SEASONAL_OFFICIAL])
            published = float(benchmark[week])
            lines.append(
                f"| {task} | {week} | {ours_bm:.5f} | {published:.5f} | {abs(ours_bm - published):.2e} |"
            )
        lines.append("")
    lines += [
        "## Published reference numbers (not compared unless stated)",
        "",
        f"- Lasso paper Table 4 ({LASSO_PAPER_REF}); average over 12 months: "
        f"Lasso {LASSO_PAPER_AVERAGE['lasso']}, Vanilla {LASSO_PAPER_AVERAGE['vanilla']}, "
        f"Recency {LASSO_PAPER_AVERAGE['recency']}, BL {LASSO_PAPER_AVERAGE['bl']}, "
        f"Vanilla-5Y {LASSO_PAPER_AVERAGE['vanilla_5y']}. "
        "Transcribed from extracted text, not checked against the PDF.",
        f"- Organisers' leaderboard, {LEADERBOARD_REF}: "
        "weeks 1..12 = Tasks 4..15 (provisional, as packaged).",
        "",
    ]
    return "\n".join(lines)


def _md_table(frame: pd.DataFrame, months: pd.Series) -> str:
    header = "| task | month | " + " | ".join(frame.columns) + " |"
    sep = "|---|---|" + "---|" * len(frame.columns)
    body = []
    for task, row in frame.iterrows():
        cells = [str(task), str(months.get(task, ""))] + [
            "" if pd.isna(v) else f"{v:.3f}" for v in row.to_list()
        ]
        body.append("| " + " | ".join(cells) + " |")
    return "\n".join([header, sep, *body])


if __name__ == "__main__":
    raise SystemExit(main())
