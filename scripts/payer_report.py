"""Build a separate payer bundle for the synthetic study. Never mutate its inputs."""

import argparse
import hashlib
import json
import platform
from pathlib import Path

import pandas as pd

from dtg.config import load_assumptions, repo_root
from dtg.experiments import payer
from dtg.experiments._common import package_version
from dtg.simulator.run import git_metadata


def summary(tables: dict) -> str:
    lines = [
        "# Payer checks for one transformer",
        "",
        "Synthetic sensitivities in INR. No contracted payer, subsidy, price quote or payback estimate.",
        "The model assumes a DISCOM pays for equipment and support. A pump account retains any",
        "bill change except the assumed share transferred to the funder. A positive gap needs funding.",
        "",
        "## Pump controls",
        "",
        "Installed programmable starters, maintenance and staffing are common. D and E add an",
        "integrated gateway and SIM. See costs.csv for the unpriced equipment and labour.",
        "Unpriced items common to both arms cancel only under an equal-cost assumption.",
        "",
        "| Arm | Annual priced subtotal, low | Central | High |",
        "|---|---:|---:|---:|",
    ]
    for arm in "BCDE":
        costs = [r for r in tables["costs"] if r["arm"] == arm and r["status"] != "missing"]
        amounts = [sum(r["annual_" + case] for r in costs) for case in payer.CASES]
        lines.append(f"| {arm} | " + " | ".join(f"{x:,.0f}" for x in amounts) + " |")
    if "service" in tables:
        days = tables["service"][0]["days"]
        lines.extend(
            [
                "",
                f"Actual-PV replay over {days} calendar days. Each week averages alternative site profiles",
                "and allowances. A star marks the supplied frozen rival. These figures use central",
                "costs and zero persistence beyond the replay. Each gap covers a full year of priced",
                "costs, with only the observed period's estimated credits. Gap per gain uses the",
                "funder gap. A tie or reversal has no ratio. Complete incremental prices remain unknown.",
                "",
                "| Change | Extra fills | Share | Pump keeps | Funder gap | Gap per gain | Gap/hh/month¹ |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for r in tables["service"]:
            if r["case"] != "central" or r["offseason"] != 0:
                continue
            ratio = r["partial_gap_inr_per_gain"]
            ratio_text = "n/a" if ratio is None else f"{ratio:,.2f}"
            label = f"{r['rival']} → {r['candidate']}" + (" ★" if r["primary"] else "")
            lines.append(
                f"| {label} | {r['additional_windows']:.3f} | {r['share']:.0%} | "
                f"{r['pump_retained_inr']:,.2f} | {r['funder_gap_inr']:,.2f} | {ratio_text} | "
                f"{r['subsidy_inr_per_hh_month']:.2f} |"
            )
        lines.extend(
            [
                "",
                "¹ Positive shortfall spread across connected households for scale only.",
                "No resident fee is proposed. The pump tariff uses realised pump energy. Changes",
                "may include different delivered quantities. Loss credits use the grid tariff proxy.",
                "See service.csv for all three price cases and 0%, 50%, 100% persistence of daily",
                "energy and service differences outside the observed period. No service gate or",
                "funding decision follows from this table alone.",
            ]
        )
    else:
        lines.extend(["", "No service pairs supplied. Incremental service value is unknown."])
    lines.extend(
        [
            "",
            "## Archived check against no control",
            "",
            "Repeating one hot day 365 times gives the following historical funding gaps.",
            "The proxy energy denominator does not measure additional water service.",
            "",
        ]
    )
    for r in tables["archived"]:
        lines.append(
            f"- At {r['share']:.0%} transfer, INR {r['gap_inr_yr']:,.2f}/year "
            f"or INR {r['inr_per_proxy_kwh']:.2f}/proxy kWh."
        )
    storage = tables["storage_costs"][1]
    lines.extend(
        [
            "",
            "## Separate clinic and telecom storage sensitivity",
            "",
            f"New LFP at {storage['nameplate_kwh']} kWh nameplate and {storage['pcs_kw']} kW inverter",
            f"delivers up to {storage['deliverable_kwh']:.3f} kWh AC before recharge from maximum charge.",
            f"Central installed cost is INR {storage['capex_inr']:,.0f}. See storage_costs.csv for",
            "the ten-year sensitivity including replacements and maintenance. Throughput comes",
            "from the assumptions register. Site wiring, design, insurance and inspection are unpriced.",
        ]
    )
    if "storage_replay" in tables:
        lines.extend(
            [
                "",
                "Three synthetic days at 28–40 °C with unannounced 00:00–06:00 outages.",
                "All storage arms begin at maximum charge. Compare none with reserve_only for equipment",
                "with basic recharge. Compare reserve_only with reserve_flex for incremental control.",
                "The passive arm cannot recharge. Withhold paired gains if final charge falls short.",
                "",
                "| Policy | Critical shortfall kWh | End kWh DC | Grid kWh to restore | Peak kVA |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for r in tables["storage_replay"]:
            lines.append(
                f"| {r['policy']} | {r['essential_eens_kwh']:.2f} | {r['final_kwh']:.2f} | "
                f"{r['restore_grid_kwh']:.2f} | {r['peak_kva']:.2f} |"
            )
        indexed = {r["policy"]: r for r in tables["storage_replay"]}
        procurement = indexed["reserve_only"]["avoided_vs_no_bess_kwh"]
        software = indexed["reserve_flex"]["avoided_vs_max_recharge_kwh"]
        if procurement is not None and software is not None:
            lines.extend(
                [
                    "",
                    f"Storage with basic recharge avoided {procurement:.3f} kWh of critical shortfall.",
                    f"Adaptive control avoided a further {software:.3f} kWh relative to that recharge rule.",
                    "These figures cover this stress case only. No payment for avoided shortfall is assumed.",
                ]
            )
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=Path)
    parser.add_argument("--rival", choices=("B", "C"))
    parser.add_argument("--candidate", choices=("D", "E"))
    parser.add_argument("--storage", action="store_true", help="also run the six synthetic storage arms")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("use a new output directory")
    if args.pairs and not (args.rival and args.candidate):
        parser.error("--pairs requires the frozen --rival and --candidate")
    cfg = load_assumptions()
    tables = dict(
        costs=payer.cost_lines(cfg), archived=payer.archived(), storage_costs=payer.storage_costs(cfg)
    )
    root = repo_root()
    sources = {
        p: root / p
        for p in (
            "config/assumptions.yaml",
            "config/payer.yaml",
            "results/lean_core.csv",
            f"scenarios/{payer.SCENARIO}.yaml",
            "src/dtg/experiments/payer.py",
            "scripts/payer_report.py",
        )
    }
    if args.pairs:
        sources["pairs.csv"] = args.pairs
        pairs = pd.read_csv(args.pairs, dtype={"inputs_sha256": str, "allowance": str})
        rivals = [args.rival]
        other = "B" if args.rival == "C" else "C"
        if other in set(pairs[pairs.solar.eq("actual")].controller):
            rivals.append(other)
        tables["service"] = [
            dict(r, primary=arm == args.rival)
            for arm in rivals
            for r in payer.service_rows(pairs, arm, args.candidate)
        ]
    if args.storage:
        sources["data/weather/lucknow_summer.csv"] = root / "data/weather/lucknow_summer.csv"
        tables["storage_replay"] = payer.storage_replay()
    manifest = dict(
        **git_metadata(),
        python=platform.python_version(),
        evidence="synthetic",
        versions={p: package_version(p) for p in ("numpy", "pandas", "pyyaml")},
        inputs_sha256={k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in sources.items()},
        rival=args.rival,
        candidate=args.candidate,
        storage_replay=args.storage,
    )
    report = summary(tables)
    args.out.mkdir(parents=True)
    for name, rows in tables.items():
        pd.DataFrame(rows).to_csv(args.out / f"{name}.csv", index=False)
    (args.out / "summary.md").write_text(report, encoding="utf-8")
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
