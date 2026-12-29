"""Conditional costs and transfers for a single DT. All financial inputs are proxies."""

from __future__ import annotations

from itertools import product
from math import isfinite

import pandas as pd
import yaml

from dtg.config import load_assumptions, repo_root, value
from dtg.experiments import economics, secondlife
from dtg.experiments.lean_core import connected_households

SHARES = (0, 0.5, 1)
CASES = ("low", "central", "high")
SCENARIO = "outage_6h_30kwh_busbar"


def annual_gap(cost: float, loss_credit: float, tariff_saving: float, fraction: float) -> float:
    """Positive gap means additional funding required."""
    if not 0 <= fraction <= 1:
        raise ValueError("retained share must be in [0,1]")
    return cost - loss_credit - fraction * tariff_saving


def archived() -> list[dict]:
    """Historical one-day annualisation versus no control, isolated from new comparisons."""
    table = pd.read_csv(repo_root() / "results/lean_core.csv").set_index("tier")
    row = table.loc["lean_core_pumps"]
    rows = []
    for share in SHARES:
        gap = annual_gap(row.core_annual_inr, row.loss_saving_inr_yr, row.tod_saving_inr_yr, share)
        rows.append(
            dict(
                run_days=row.run_days,
                share=share,
                gap_inr_yr=gap,
                inr_per_proxy_kwh=gap / row.verified_flex_kwh_yr,
            )
        )
    return rows


def cost_lines(cfg: dict) -> list[dict]:
    """Expand one bill of materials by arm. Identical items have identical quantities."""
    model = yaml.safe_load((repo_root() / "config/payer.yaml").read_text())
    rows = []
    for item, line in model["lines"].items():
        count = line.get("count", 1)
        life = line.get("life")
        source = line.get("source")
        price = economics.assumption(cfg, "economics." + source) if source else None
        factor = economics.assumption(cfg, "economics." + line["factor"]) if "factor" in line else None
        row = dict(
            item=item,
            payer=model["payer"],
            beneficiary=line["beneficiary"],
            evidence_review=model["review_date"],
            unit=line["unit"],
            count=count,
            life_years=life,
            replacement="at end of life" if life else "recurring or unknown",
            installation="included" if life else "recurring" if price else "unconfirmed",
            status="assumption" if price else "missing",
            source=source,
            factor=line.get("factor"),
        )
        for case, field in zip(CASES, ("low", "point", "high"), strict=True):
            amount = (
                getattr(price, field) * count * (getattr(factor, field) if factor else 1) if price else None
            )
            row["capex_" + case] = amount if life else None
            row["annual_" + case] = amount / (life or 1) if price else None
        rows.extend(dict(row, arm=arm) for arm in line["arms"])
    return rows


def _paired_deltas(pairs: pd.DataFrame, rival: str, candidate: str) -> tuple:
    if rival not in ("B", "C") or candidate not in ("D", "E"):
        raise ValueError("Supply the frozen cheap rival B/C and candidate D/E")
    keys = ["week", "profile", "allowance"]
    numeric = ["misses", "windows", "losses_kwh", "pump_cost_inr"]
    required = set(keys + numeric + ["solar", "controller", "inputs_sha256", "status"])
    if missing := required.difference(pairs.columns):
        raise ValueError(f"missing service data columns {sorted(missing)}")
    data = pairs[pairs.solar.eq("actual") & pairs.controller.isin([rival, candidate])].copy()
    if data.empty or data[keys].isna().any().any() or not data.status.fillna("").eq("ok").all():
        raise ValueError("missing or failed actual-PV cases")
    if not data.inputs_sha256.astype(str).str.fullmatch("[0-9a-f]{64}", na=False).all():
        raise ValueError("invalid input hash")
    for key in numeric:
        data[key] = pd.to_numeric(data[key], errors="coerce")
        if data[key].isna().any() or not data[key].map(isfinite).all() or data[key].lt(0).any():
            raise ValueError(f"invalid {key}")
    if (
        (data.windows <= 0) | (data.misses > data.windows) | (data.windows % 1 != 0) | (data.misses % 1 != 0)
    ).any():
        raise ValueError("invalid window counts")
    expected = pd.MultiIndex.from_product([data[k].unique() for k in keys], names=keys)
    arms = [data[data.controller == arm].set_index(keys).sort_index() for arm in (rival, candidate)]
    if any(not frame.index.is_unique or len(frame) != len(expected) for frame in arms):
        raise ValueError("incomplete paired grid")
    cheap, advanced = arms
    if not cheap[["inputs_sha256", "windows"]].equals(advanced[["inputs_sha256", "windows"]]):
        raise ValueError("mismatched inputs or windows")
    # Profile × allowance combinations are alternative worlds for the same calendar weeks.
    days = 7 * data.week.nunique()
    if days > 365:
        raise ValueError("expected at most one year of weekly data")
    delta = (cheap[numeric] - advanced[numeric]).groupby(level="week").mean().sum()
    return days, delta


def service_rows(pairs: pd.DataFrame, rival: str, candidate: str) -> list[dict]:
    """Price a frozen comparison. No reselection or extrapolation across alternatives."""
    days, delta = _paired_deltas(pairs, rival, candidate)
    cfg = load_assumptions()
    households = connected_households(cfg)
    costs = cost_lines(cfg)
    missing = {
        arm: {r["item"] for r in costs if r["arm"] == arm and r["status"] == "missing"}
        for arm in (rival, candidate)
    }
    unpriced = sorted(missing[candidate] ^ missing[rival])
    rows = []
    for case, offseason, share in product(CASES, SHARES, SHARES):
        base, advanced = [
            sum(r["annual_" + case] for r in costs if r["arm"] == arm and r["status"] != "missing")
            for arm in (rival, candidate)
        ]
        increment = advanced - base
        multiplier = 1 + (365 - days) * offseason / days
        gain = delta.misses * multiplier
        saving = delta.pump_cost_inr * multiplier
        loss = delta.losses_kwh * value(cfg, "tariff.grid_base_inr_kwh") * multiplier
        gap = annual_gap(increment, loss, saving, share)
        rows.append(
            dict(
                rival=rival,
                candidate=candidate,
                days=days,
                case=case,
                offseason=offseason,
                share=share,
                rival_cost_inr=base,
                candidate_cost_inr=advanced,
                incremental_cost_inr=increment,
                loss_credit_inr=loss,
                transferred_inr=share * saving,
                pump_retained_inr=(1 - share) * saving,
                pump_gap_inr=-(1 - share) * saving,
                funder_gap_inr=gap,
                subsidy_inr_per_hh_month=max(0, gap) / (households * 12),
                additional_windows=gain,
                partial_cost_inr_per_gain=increment / gain if gain > 0 else None,
                pump_gap_inr_per_gain=-(1 - share) * saving / gain if gain > 0 else None,
                partial_gap_inr_per_gain=gap / gain if gain > 0 else None,
                unpriced_increment=",".join(unpriced),
                full_gap_inr=None if unpriced else gap,
            )
        )
    return rows


def storage_costs(cfg: dict) -> list[dict]:
    """The secondlife argument usable_kwh sets new-pack nameplate before SoC restrictions."""
    spec = yaml.safe_load((repo_root() / f"scenarios/{SCENARIO}.yaml").read_text())
    energy = spec["bess_kwh"]
    power = spec["overrides"]["bess.p_max_kw"]
    basis = dict(usable_kwh=energy, pcs_kw=power)
    if secondlife.check_new_arm_capex(cfg, **basis) > 1e-6:
        raise ValueError("inconsistent new LFP capex")
    deliverable = (
        energy * (value(cfg, "bess.soc_max") - value(cfg, "bess.soc_min")) * value(cfg, "bess.eta_discharge")
    )
    rows = []
    for case in CASES:
        new, _ = secondlife.build_arms(cfg, case=case, **basis)
        result = secondlife.arm_results(new)
        rows.append(
            dict(
                case=case,
                nameplate_kwh=energy,
                deliverable_kwh=deliverable,
                pcs_kw=power,
                dc_block_inr=energy * new.pack_inr_kwh,
                pcs_inr=power * new.pcs_inr_kw,
                isolation_inr=new.isolation_inr,
                installation_frac=new.installation_frac,
                capex_inr=result.capex_inr,
                cycles_per_year=new.cycles_per_yr,
                discount_rate=new.discount_rate,
                horizon_years=new.horizon,
                replacements=result.n_replacements,
                pv_replacement_inr=result.pv_replacement_inr,
                pv_om_inr=result.pv_om_inr,
                pv_cost_inr=result.pv_cost_inr,
            )
        )
    return rows


def storage_replay() -> list[dict]:
    """One synthetic stress test. Leave a recovery period after each 6 h interruption."""
    from dataclasses import replace
    from hashlib import sha256

    import numpy as np

    from dtg.dispatch.reserve import ReserveOnly
    from dtg.experiments.metrics import compute
    from dtg.experiments.reserve_study import hide_future
    from dtg.experiments.trace_audit import audit_trace
    from dtg.simulator.run import ScenarioRun

    spec = yaml.safe_load((repo_root() / f"scenarios/{SCENARIO}.yaml").read_text())
    spec["name"] = "procurement_synthetic"
    spec["days"] = {"synthetic": {"tmax": 40, "tmin": 28, "n": 3}}
    spec["events"]["overrides"]["outages_local"] = [["00:00", "06:00"]]
    spec["overrides"]["bess.soc_init"] = value(load_assumptions(), "bess.soc_max")
    rows = {}
    for policy in ("none", "passive", "battery_only", "reserve_only", "reserve_tariff", "reserve_flex"):
        name = {"none": "no_control", "passive": "no_control", "reserve_tariff": "tariff_dr"}.get(
            policy, policy
        )
        energy = 0 if policy == "none" else spec["bess_kwh"]
        run = ScenarioRun({**spec, "controller": {"name": name}, "bess_kwh": energy})
        bess = run.plant.bess
        initial = energy * bess.soc if bess else 0
        # Omit hardware and policy from the world fingerprint, retain exogenous traces.
        world = sha256(repr((list(run.index), run.loads.flex_loads, run.schedule.comms_loss)).encode())
        for trace in (run.loads.p_kw, run.loads.q_kvar, run.supply, run.ambient, run.pv, run.meter_factor):
            world.update(np.ascontiguousarray(trace, dtype="<f8").tobytes())
        reserve = ReserveOnly(run.cfg, run.plant, run.loads, run.params, run.criterion, None)
        for i in range(run.n_steps):
            ctx = run.begin_step(i)
            visible = hide_future(ctx)
            plan = run.plan_with(run.controller, visible)
            if policy == "reserve_tariff":
                recharge = run.plan_with(reserve, visible)
                plan = replace(plan, actions=plan.actions + recharge.actions)
            run.apply(ctx, plan)
        result = run.finish(write=False)
        audit_trace(run)
        metrics = compute(result)
        final = energy * bess.soc if bess else 0
        rows[policy] = dict(
            policy=policy,
            seed=run.seed,
            world_sha256=world.hexdigest(),
            nameplate_kwh=energy,
            initial_kwh=initial,
            final_kwh=final,
            restore_grid_kwh=max(0, initial - final) / bess.eta_charge if bess else 0,
            **{
                k: float(metrics[k])
                for k in ("outage_min", "essential_eens_kwh", "peak_kva", "tod_energy_cost_inr")
            },
        )
    if len({row["world_sha256"] for row in rows.values()}) != 1:
        raise ValueError("storage arms differ in exogenous inputs")
    for row in rows.values():
        for key, base in [("no_bess", "none"), ("max_recharge", "reserve_only")]:
            valid = row["restore_grid_kwh"] <= 1e-6 and rows[base]["restore_grid_kwh"] <= 1e-6
            row[f"avoided_vs_{key}_kwh"] = (
                rows[base]["essential_eens_kwh"] - row["essential_eens_kwh"] if valid else None
            )
    return list(rows.values())
