"""Generate results/secondlife.{md,csv} + manifest: second-life vs new LFP BESS sensitivity (#181).

Run from the repository root (after scripts/secondlife_throughput.py has written its CSV):

    make secondlife
    # or: PYTHONPATH=src .venv/bin/python scripts/secondlife_report.py

The model is in ``dtg.experiments.secondlife``; this file loads the register, the measured daily
throughput (results/secondlife_throughput.csv), the committed ``outage_6h_30kwh_busbar`` pair in
results/headline.csv (with its manifest step counts) and the scenario's PCS rating, then writes the
outputs. No network, no simulation.

SYNTHETIC sensitivity, not field data. The costs are sourced ranges (docs/research/secondlife-bess.md),
the throughput is a one-day synthetic simulation, and the outage value is the committed managed-storage
comparison, not a measured reliability record.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
import subprocess
import time
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from dtg.config import load_assumptions, repo_root
from dtg.experiments import economics as E
from dtg.experiments import secondlife as S

SCENARIO = "outage_6h_30kwh_busbar"
THROUGHPUT_NAME = "secondlife_throughput.csv"
OUTPUTS = ("secondlife.md", "secondlife.csv", "secondlife_manifest.json")
CSV_NAME = "secondlife.csv"
MD_NAME = "secondlife.md"
MANIFEST_NAME = "secondlife_manifest.json"
CASE_LABELS = {
    "low": "low (cost-favourable bounds)",
    "central": "central (point values)",
    "high": "high (cost-unfavourable bounds)",
    "central_throughput_normal": "central, throughput: normal day, no outage",
    "central_throughput_mop": "central, throughput: 1.5 cycles/day (MoP grid-scale reference)",
    "central_discount_8pct": "central, discount 8 % (IEG 2018 floor)",
}
CSV_COLUMNS = (
    "case", "arm", "nameplate_kwh", "soh_start", "eol_soh", "fade_pp_per_yr", "cycles_per_day",
    "pack_inr_kwh", "capex_inr", "replacement_interval_yr", "n_replacements", "pv_capex_inr",
    "pv_replacement_inr", "pv_om_inr", "pv_cost_inr", "pv_kwh", "lcos_inr_per_kwh", "npv_cost_inr",
    "outage_value_inr_per_yr", "pv_outage_inr", "npv_with_outage_inr", "breakeven_stress_days_per_yr",
    "discount_rate",
)  # fmt: skip


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo_root(), text=True).strip()


def _version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


def _pcs_kw() -> float:
    spec = yaml.safe_load((repo_root() / "scenarios" / f"{SCENARIO}.yaml").read_text(encoding="utf-8"))
    overrides = spec.get("overrides", {})
    if "bess.p_max_kw" in overrides:
        return float(overrides["bess.p_max_kw"])
    raise SystemExit(f"scenario {SCENARIO} has no bess.p_max_kw override")


def _outage_pair(results_dir: Path) -> tuple[E.PairedRun, str]:
    headline = pd.read_csv(results_dir / "headline.csv").reset_index(drop=True).copy()
    manifest = json.loads((results_dir / "manifest.json").read_text(encoding="utf-8"))
    steps = {
        tuple(cell[k] for k in ("scenario", "controller")): int(cell["n_steps"]) for cell in manifest["cells"]
    }
    headline["n_steps"] = [
        steps[(s, c)] for s, c in zip(headline["scenario"], headline["controller"], strict=True)
    ]
    headline["group"] = "headline"
    pairs = E.pairs_from_frame(headline, source="results/headline.csv", key_columns=("scenario",))
    matches = [p for p in pairs if p.scenario == SCENARIO]
    if len(matches) != 1:
        raise SystemExit(f"expected one {SCENARIO} pair, found {len(matches)}")
    return matches[0], _sha256(results_dir / "headline.csv")


def _throughput(results_dir: Path) -> tuple[dict[str, float], str]:
    path = results_dir / THROUGHPUT_NAME
    if not path.is_file():
        raise SystemExit(f"missing {path}; run scripts/secondlife_throughput.py first")
    frame = pd.read_csv(path).set_index("case")
    cycles = {
        "central": float(frame.loc["outage_6h_daily", "equivalent_cycles_per_day"]),
        "normal": float(frame.loc["normal_no_outage", "equivalent_cycles_per_day"]),
    }
    return cycles, _sha256(path)


def _case_rows(
    cfg: dict[str, Any],
    outage: E.PairedRun,
    pcs_kw: float,
    unmet: float,
    discomfort: float,
    cycles: dict[str, float],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    rate_point = E.assumption(cfg, "bess_secondlife.discount_rate").point
    mop = E.assumption(cfg, "bess_secondlife.cycles_per_day").point
    specs = [
        ("low", {"case": "low", "cycles_per_day": cycles["central"]}),
        ("central", {"case": "central", "cycles_per_day": cycles["central"]}),
        ("high", {"case": "high", "cycles_per_day": cycles["central"]}),
        ("central_throughput_normal", {"case": "central", "cycles_per_day": cycles["normal"]}),
        ("central_throughput_mop", {"case": "central", "cycles_per_day": mop}),
        (
            "central_discount_8pct",
            {"case": "central", "cycles_per_day": cycles["central"], "discount_rate": 0.08},
        ),
    ]
    value = S.outage_value(
        outage.essential_eens_avoided_kwh,
        outage.nonessential_eens_avoided_kwh,
        outage.days,
        unmet_inr_kwh=unmet,
        discomfort_inr_kwh=discomfort,
    )
    for label, kwargs in specs:
        case = kwargs.pop("case")
        rate = kwargs.get("discount_rate") or rate_point
        new, second = S.build_arms(cfg, pcs_kw=pcs_kw, **{"case": case}, **kwargs)
        for params in (new, second):
            res = S.arm_results(params)
            pv_out = S.pv_outage_value(value, params.horizon, rate)
            rows.append(
                {
                    "case": label,
                    "arm": params.arm,
                    "nameplate_kwh": params.nameplate_kwh,
                    "soh_start": params.soh_start,
                    "eol_soh": params.eol_soh,
                    "fade_pp_per_yr": params.fade_per_yr * 100.0,
                    "cycles_per_day": params.cycles_per_yr / E.DAYS_PER_YEAR,
                    "pack_inr_kwh": params.pack_inr_kwh,
                    "capex_inr": res.capex_inr,
                    "replacement_interval_yr": res.replacement_interval_yr,
                    "n_replacements": res.n_replacements,
                    "pv_capex_inr": res.pv_capex_inr,
                    "pv_replacement_inr": res.pv_replacement_inr,
                    "pv_om_inr": res.pv_om_inr,
                    "pv_cost_inr": res.pv_cost_inr,
                    "pv_kwh": res.pv_kwh,
                    "lcos_inr_per_kwh": res.lcos_inr_per_kwh,
                    "npv_cost_inr": res.npv_cost_inr,
                    "outage_value_inr_per_yr": value.annual_inr,
                    "pv_outage_inr": pv_out,
                    "npv_with_outage_inr": pv_out - res.pv_cost_inr,
                    "breakeven_stress_days_per_yr": S.breakeven_stress_days_per_year(
                        res.pv_cost_inr, value.per_stress_day_inr, params.horizon, rate
                    ),
                    "discount_rate": rate,
                }
            )
    return rows


def _breakevens(cfg: dict[str, Any], pcs_kw: float, cycles: float) -> list[dict[str, Any]]:
    """Break-even second-life acquisition ratio per case, with the all-in equivalent."""
    out = []
    sourced_ratio = E.assumption(cfg, "bess_secondlife.secondlife_price_ratio").point
    for case in ("low", "central", "high"):
        ratio = S.breakeven_ratio(cfg, case=case, cycles_per_day=cycles, pcs_kw=pcs_kw)
        new_arm, second_zero = S.build_arms(cfg, case=case, cycles_per_day=cycles, pcs_kw=pcs_kw, ratio=0.0)
        repurposing = second_zero.pack_inr_kwh
        all_in = ratio + repurposing / new_arm.pack_inr_kwh if ratio == ratio else float("nan")
        out.append(
            {
                "case": case,
                "breakeven_acquisition_ratio": ratio,
                "repurposing_inr_kwh": repurposing,
                "all_in_fraction_of_new_dc_block": all_in,
                "sourced_central_ratio": sourced_ratio,
            }
        )
    return out


def _verdict_lines(frame: pd.DataFrame, breakevens: list[dict[str, Any]]) -> list[str]:
    """Plain-language verdict per case, generated from the table (no hand-typed conclusion)."""
    out = []
    for case in ("low", "central", "high"):
        new = frame[(frame.case == case) & (frame.arm == "new_lfp")].iloc[0]
        sl = frame[(frame.case == case) & (frame.arm == "second_life")].iloc[0]
        be = next(b for b in breakevens if b["case"] == case)
        cheaper = sl.pv_cost_inr < new.pv_cost_inr
        verdict = "second-life is cheaper" if cheaper else "second-life is dearer"
        ratio = be["breakeven_acquisition_ratio"]
        if ratio != ratio:
            threshold = "no acquisition price breaks even"
        else:
            threshold = (
                f"second-life breaks even when its all-in price is at or below "
                f"{be['all_in_fraction_of_new_dc_block']:.3f} of the new DC-block price per nameplate kWh "
                f"(acquisition ratio {ratio:.3f}, repurposing {be['repurposing_inr_kwh']:,.0f} INR/kWh)"
            )
        out.append(
            f"- {CASE_LABELS[case]}: {verdict} (PV cost {_fmt(sl.pv_cost_inr - new.pv_cost_inr)} INR "
            f"vs new LFP). {threshold}."
        )
    return ["Verdict at the measured central throughput:", *out, ""]


def _fmt(value: float, digits: int = 0) -> str:
    if value is None or not isinstance(value, (int, float)) or not pd.notna(value):
        return "n/a"
    return f"{value:,.{digits}f}"


def render_markdown(
    frame: pd.DataFrame,
    outage: E.PairedRun,
    value: S.OutageValue,
    breakevens: list[dict[str, Any]],
    meta: dict[str, Any],
) -> str:
    intro = (
        "Compares a new stationary LFP pack with a second-life pack, both delivering the same 30 kWh usable "
        f"over {S.HORIZON_YEARS} years, both on the same system basis (DC block, PCS, isolation, "
        f"installation). "
        "Costs are sourced ranges in `config/assumptions.yaml` (block `bess_secondlife`); evidence, URLs and "
        "tiers are in `docs/research/secondlife-bess.md`. Tier-C inputs (acquisition ratio, repurposing, "
        "fade, "
        "end-of-life floors, O&M) are sensitivity inputs, not headline claims."
    )
    lines = [
        "# Second-life BESS sensitivity: 30 kWh critical-bus battery (#181)",
        "",
        f"> **{S.BANNER}**",
        "",
        intro,
        "",
        "## Headline (central)",
        "",
    ]
    central = frame[frame["case"] == "central"].set_index("arm")
    new, sl = central.loc["new_lfp"], central.loc["second_life"]
    lines += [
        "| Arm | Capex INR | Replacements (10 yr) | PV cost INR | LCOS INR/kWh delivered | NPV of cost INR |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for label, row in (("New LFP", new), ("Second-life", sl)):
        lines.append(
            f"| {label} | {_fmt(row.capex_inr)} | {int(row.n_replacements)} | {_fmt(row.pv_cost_inr)} | "
            f"{_fmt(row.lcos_inr_per_kwh, 2)} | {_fmt(row.npv_cost_inr)} |"
        )
    minus = sl.pv_cost_inr - new.pv_cost_inr
    lcos_gap = sl.lcos_inr_per_kwh - new.lcos_inr_per_kwh
    lines += [
        "",
        f"Second-life minus new: PV cost {_fmt(minus)} INR; LCOS {_fmt(lcos_gap, 2)} INR/kWh. "
        "Positive means second-life costs more at the sourced central inputs.",
        "",
        "### Break-even second-life price (the finding)",
        "",
        "The acquisition ratio is the used-pack price as a fraction of the new DC-block price per kWh. "
        "Repurposing is added on top (central and high); in the low case the ratio is taken as all-in. "
        "The all-in column is the total second-life price per nameplate kWh as a fraction of the new "
        "DC-block price, the one number a supplier can be checked against.",
        "",
        "| Case | Break-even acquisition ratio | Repurposing INR/kWh | All-in fraction of new DC block | "
        "Sourced central ratio |",
        "|---|---:|---:|---:|---:|",
    ]
    for b in breakevens:
        ratio = b["breakeven_acquisition_ratio"]
        if ratio != ratio:
            ratio_txt = "not reached (second-life dearer at zero acquisition price)"
            all_txt = "n/a"
        else:
            ratio_txt = f"{ratio:.3f}"
            all_txt = f"{b['all_in_fraction_of_new_dc_block']:.3f}"
        lines.append(
            f"| {CASE_LABELS[b['case']]} | {ratio_txt} | {_fmt(b['repurposing_inr_kwh'])} | {all_txt} | "
            f"{b['sourced_central_ratio']:.2f} |"
        )
    lines += [
        "",
        *_verdict_lines(frame, breakevens),
        "",
        "## Low / central / high (cost bounds of the cited ranges, measured central throughput)",
        "",
        "| Case | Arm | Nameplate kWh | Replacement every (yr) | Replacements |"
        " PV cost INR | LCOS INR/kWh | NPV of cost INR |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for case in ("low", "central", "high"):
        for arm in ("new_lfp", "second_life"):
            r = frame[(frame.case == case) & (frame.arm == arm)].iloc[0]
            lines.append(
                f"| {CASE_LABELS[case]} | {arm} | {_fmt(r.nameplate_kwh, 1)} | "
                f"{_fmt(r.replacement_interval_yr, 1)} | {int(r.n_replacements)} | {_fmt(r.pv_cost_inr)} | "
                f"{_fmt(r.lcos_inr_per_kwh, 2)} | {_fmt(r.npv_cost_inr)} |"
            )
    lines += [
        "",
        "## Throughput and discount sensitivities (central cost inputs)",
        "",
        "| Case | Arm | PV cost INR | LCOS INR/kWh | NPV of cost INR |",
        "|---|---|---:|---:|---:|",
    ]
    for case in ("central_throughput_normal", "central_throughput_mop", "central_discount_8pct"):
        for arm in ("new_lfp", "second_life"):
            r = frame[(frame.case == case) & (frame.arm == arm)].iloc[0]
            lines.append(
                f"| {CASE_LABELS[case]} | {arm} | {_fmt(r.pv_cost_inr)} | "
                f"{_fmt(r.lcos_inr_per_kwh, 2)} | {_fmt(r.npv_cost_inr)} |"
            )
    lines += [
        "",
        "Throughput is a separate axis, not part of the low/high cost cases. More cycles deliver more kWh "
        "against the same replacement schedule (neither arm's replacement count depends on cycles here), "
        "so LCOS falls as throughput rises; putting throughput into the high case would break the "
        "low <= central <= high ordering.",
        "",
        "## Outage-resilience value and break-even",
        "",
        f"Committed pair `{SCENARIO}` (results/headline.csv, dt_guardian vs no_control, "
        f"{outage.days:g} days): essential EENS avoided {outage.essential_eens_avoided_kwh:.2f} kWh and "
        f"non-essential {outage.nonessential_eens_avoided_kwh:.2f} kWh per run, valued at the register VoLL "
        f"({meta['unmet']:g} INR/kWh essential, {meta['discomfort']:g} INR/kWh non-essential). "
        f"Value {_fmt(value.annual_inr)} INR per year if the 6-hour stress outage repeated every day; "
        f"{_fmt(value.per_stress_day_inr)} INR per stress day.",
        "",
        "This value compares dispatch management with and without the same battery. It is **not** the "
        "value of the battery itself, and it is not a payback. The break-even below is the number of such "
        "stress days per year at which the value's present value equals the present value of cost.",
        "",
        "| Case | Arm | Break-even stress days / yr | NPV with outage value INR |",
        "|---|---|---:|---:|",
    ]
    for case in ("low", "central", "high"):
        for arm in ("new_lfp", "second_life"):
            r = frame[(frame.case == case) & (frame.arm == arm)].iloc[0]
            lines.append(
                f"| {CASE_LABELS[case]} | {arm} | {_fmt(r.breakeven_stress_days_per_yr, 1)} | "
                f"{_fmt(r.npv_with_outage_inr)} |"
            )
    lines += [
        "",
        "## Method and exclusions",
        "",
        "- System basis: both arms carry the same PCS, isolation and installation fraction. The new arm's DC "
        "block (`economics.bess.energy_inr_kwh`, installed, incl. BMS, thermal and fire) is the price basis; "
        "no separate pack-only price enters the model ($70/kWh BNEF is a cross-check in the research note).",
        "- Second-life price, defined once: DC-block price x acquisition ratio + repurposing. Central and "
        "high "
        "add repurposing (USD/kWh x RBI rate) to the acquisition price; low takes the ratio as all-in, so "
        "repurposing is zero there (no double count).",
        "- Replacement interval T = min((SoH start - EoL) / fade, cycle life / cycles per year (new LFP "
        "only), "
        "second-life calendar cap). Replacements in the horizon = ceil(H / T) - 1.",
        "- Which limit binds (central): new LFP, the SoH floor (20 pp / 2.5 pp per yr = 8 yr; the "
        "6,000-cycle "
        "limit is 12.7 yr at 1.29 cycles/day). Second-life, the SoH floor again: 10 pp / 2.5 pp per yr = 4 "
        "yr; "
        "the 12.5-yr second-use calendar cap does not bind. So second-life needs 2 replacements in 10 yr "
        "because its fade, applied as the field LFP fade, uses up the 10 pp of headroom from 75 % to 65 % in "
        "4 yr. That is the model's arithmetic from the sourced fade, not a bug; with fade at or below 1.0 "
        "pp/yr "
        "it would need none. The fade applied to second-life packs has no second-life source (tier C).",
        "- Second-life nameplate = 30 kWh / SoH start, so both arms deliver the same starting usable energy.",
        f"- Throughput: measured central {meta['cycles_central']:.3f} cycles/day from the outage day of a "
        f"one-day synthetic simulation (`results/{THROUGHPUT_NAME}`, scripts/secondlife_throughput.py); "
        f"normal peak-shaving day {meta['cycles_normal']:.3f}; 1.5 cycles/day is the MoP grid-scale "
        f"reference, "
        "kept as a sensitivity only.",
        "- Not modelled: PCS and isolation replacement (assumed to last the horizon), second-life "
        "testing/BMS/"
        "insurance (no source), fire-safety premium (no source), inflation (constant INR), taxes, financing, "
        "and any second-life supplier quote.",
        "- Nominal discount rate: CERC 9.88 % (bid evaluation, Apr 2025). The config had no discount rate "
        "before this block; the Core/Resilience economics (`economics.py`) remain straight-line, "
        "undiscounted.",
        "",
        f"Generated by `scripts/secondlife_report.py` at git {meta['git_sha'][:12]}; config, throughput and "
        "results hashed in `results/secondlife_manifest.json`.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--results-dir", default=str(repo_root() / "results"))
    parser.add_argument("--out", help="output directory (default: the results directory)")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    results_dir = Path(args.results_dir)
    out_dir = Path(args.out) if args.out else results_dir

    cfg = load_assumptions()
    pcs_kw = _pcs_kw()
    outage, headline_sha = _outage_pair(results_dir)
    cycles, throughput_sha = _throughput(results_dir)
    unmet = E.assumption(cfg, "dispatch.weights.unmet").point
    discomfort = E.assumption(cfg, "dispatch.weights.discomfort").point
    value = S.outage_value(
        outage.essential_eens_avoided_kwh,
        outage.nonessential_eens_avoided_kwh,
        outage.days,
        unmet_inr_kwh=unmet,
        discomfort_inr_kwh=discomfort,
    )
    gap = S.check_new_arm_capex(cfg, pcs_kw=pcs_kw)
    if gap > 1e-6:
        raise SystemExit(f"new-arm capex differs from economics.resilience_cost by {gap:.6f} INR")
    frame = pd.DataFrame(
        _case_rows(cfg, outage, pcs_kw, unmet, discomfort, cycles), columns=list(CSV_COLUMNS)
    )
    breakevens = _breakevens(cfg, pcs_kw, cycles["central"])
    csv_text = frame.to_csv(index=False, float_format="%.6f")
    meta = {
        "git_sha": _git("rev-parse", "HEAD"),
        "unmet": unmet,
        "discomfort": discomfort,
        "cycles_central": cycles["central"],
        "cycles_normal": cycles["normal"],
    }
    markdown = render_markdown(frame, outage, value, breakevens, meta)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / MD_NAME).write_text(markdown, encoding="utf-8")
    (out_dir / CSV_NAME).write_text(csv_text, encoding="utf-8")
    config_path = repo_root() / "config" / "assumptions.yaml"
    manifest = {
        "banner": S.BANNER,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_sha": meta["git_sha"],
        "git_dirty": bool(_git("status", "--porcelain", "--", ".", ":!results").strip()),
        "python": platform.python_version(),
        "packages": {"numpy": _version("numpy"), "pandas": _version("pandas"), "PyYAML": _version("PyYAML")},
        "command": "make secondlife",
        "runtime_s": round(time.perf_counter() - started, 3),
        "horizon_years": S.HORIZON_YEARS,
        "usable_kwh": S.USABLE_KWH,
        "pcs_kw": pcs_kw,
        "scenario": SCENARIO,
        "inputs": {
            "config/assumptions.yaml": _sha256(config_path),
            "results/headline.csv": headline_sha,
            f"results/{THROUGHPUT_NAME}": throughput_sha,
        },
        "throughput_cycles_per_day": {
            "central_outage_day": cycles["central"],
            "normal_day": cycles["normal"],
        },
        "breakeven_acquisition_ratio": {b["case"]: b["breakeven_acquisition_ratio"] for b in breakevens},
        "outage_value": {
            "essential_eens_avoided_kwh": outage.essential_eens_avoided_kwh,
            "nonessential_eens_avoided_kwh": outage.nonessential_eens_avoided_kwh,
            "run_days": outage.days,
            "annual_inr": value.annual_inr,
        },
        "outputs": {MD_NAME: _text_sha256(markdown), CSV_NAME: _text_sha256(csv_text)},
    }
    (out_dir / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"wrote {out_dir}/{MD_NAME}, {out_dir}/{CSV_NAME}, {out_dir}/{MANIFEST_NAME} "
        f"({manifest['runtime_s']} s)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
