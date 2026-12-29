"""Rebuild the affordability checks from source registers, independently of the pricing code."""

import argparse
import csv
import io
import json
import math
from itertools import product
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/economics"
HORIZON = 10
SLOTS = 6 * 7 * 96


def records(path):
    with (ROOT / "results" / path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def check(actual, expected, label):
    if not math.isclose(float(actual), float(expected), abs_tol=1e-5, rel_tol=0):
        raise ValueError(f"{label} mismatch: {actual} vs {expected}")


def meter_gate(ages, same_supply_state=None):
    """Proposed read-only comparison rule. Missing, future and late observations are ineligible."""
    if len(ages) != SLOTS:
        raise ValueError("Expected six weeks of quarter-hours, including gaps")
    # In synthetic lag-only tests supply is constant. A cut or restoration resets eligibility.
    if same_supply_state is None:
        same_supply_state = [True] * SLOTS
    if len(same_supply_state) != SLOTS:
        raise ValueError("Expected a supply-state check for every interval")
    valid = sum(
        state is True and a is not None and 0 <= a <= 15
        for a, state in zip(ages, same_supply_state, strict=True)
    )
    return dict(
        eligible=valid,
        withheld=SLOTS - valid,
        coverage_pct=100 * valid / SLOTS,
        coverage_pass=valid >= math.ceil(0.95 * SLOTS),
        writes_allowed=False,
    )


def access_cases():
    return [
        dict(synthetic_input=name, **meter_gate(ages))
        for name, ages in [
            ("one_interval_lag", [15] * SLOTS),
            ("no_access", [None] * SLOTS),
            ("two_interval_lag", [30] * SLOTS),
            ("one_week_missing", [None] * 672 + [15] * (SLOTS - 672)),
        ]
    ] + [dict(synthetic_input="six_restorations", **meter_gate([15] * SLOTS, [False, *([True] * 671)] * 6))]


def service_deltas(rows, tariff):
    """Average the eight alternative sites each week before summing the 13 weeks."""
    by_key = {}
    for row in rows:
        if row["solar"] != "actual" or row["controller"] not in {"C", "D"}:
            continue
        key = (int(row["week"]), row["profile"], row["allowance"], row["controller"])
        if key in by_key or row["status"] != "ok" or int(row["windows"]) != 56:
            raise ValueError("Duplicate or failed service case")
        by_key[key] = row
    grid = list(product(range(1, 14), ("short", "buffered"), ("0.8", "0.9", "1.0", "unlimited")))
    if set(by_key) != {(*k, c) for k in grid for c in ("C", "D")}:
        raise ValueError("Incomplete service comparison")
    pairs = [(by_key[*k, "C"], by_key[*k, "D"]) for k in grid]
    if any(not c["inputs_sha256"] or c["inputs_sha256"] != d["inputs_sha256"] for c, d in pairs):
        raise ValueError("Unmatched service inputs")

    def delta(field):
        return math.fsum(float(c[field]) - float(d[field]) for c, d in pairs) / 8

    return delta("pump_cost_inr"), delta("losses_kwh") * tariff


def stress_deltas(tariff):
    rows = [r for r in records("lean_core_runs.csv") if r["tier"] == "lean_core_pumps"]
    if len(rows) != 2 or any(r["days"] != "1" or r["base_scenario"] != "hot_evening" for r in rows):
        raise ValueError("Expected the one-day pump stress pair")
    runs = {r["controller"]: r for r in rows}

    def annual(field):
        return (float(runs["no_control"][field]) - float(runs["dt_guardian"][field])) * 365

    return annual("tod_energy_cost_inr"), annual("losses_kwh") * tariff


def hardware():
    specs = json.loads((ROOT / "results/reserve/worlds.json").read_text())
    clustered = [s for s in specs if s["family"] == "clustered"]
    if len(clustered) != 12 or any(
        s["variant"] != "DT-REF"
        or s["bess_topology"] != "lv_busbar"
        or set(s["overrides"]) != {"bess.p_max_kw", "bess.soc_init", "loads.mc_load_multiplier"}
        for s in clustered
    ):
        raise ValueError("Recheck mixed-load hardware")
    [(energy, power)] = {(s["bess_kwh"], s["overrides"]["bess.p_max_kw"]) for s in clustered}
    return energy, power


def compute():
    cfg = yaml.safe_load((ROOT / "config/assumptions.yaml").read_text())
    lines = yaml.safe_load((ROOT / "config/payer.yaml").read_text())["lines"]
    cap, op, bat = (cfg["economics"][k] for k in ["capex", "opex", "bess"])
    life = cfg["bess_secondlife"]
    households = sum(
        cfg["neighbourhood"][k + "_count"]["value"] for k in ["low_income", "middle_income", "higher_use"]
    )
    pumps, vehicles = cfg["pumps"]["count"]["value"], cfg["ev_yard"]["vehicles"]["value"]
    check(pumps, lines["starters"]["count"], "starters")
    check(HORIZON, lines["starters"]["life"], "life")
    tariff = cfg["tariff"]["grid_base_inr_kwh"]["value"]
    bill, loss = stress_deltas(tariff)
    service_bill, service_loss = service_deltas(records("service_v1/pairs.csv"), tariff)
    tiers = {r["tier"]: r for r in records("lean_core.csv")}
    baseline = tiers["lean_core_pumps"]
    check(bill, baseline["tod_saving_inr_yr"], "stress bill")
    check(loss, baseline["loss_saving_inr_yr"], "stress losses")
    cells = {r["case"]: r for r in records("service_v1/payer/storage_costs.csv")}
    budgets = {
        r["case"]: r
        for r in records("service_v1/payer/service.csv")
        if (r["rival"], r["candidate"]) == ("C", "D") and float(r["share"]) == float(r["offseason"]) == 0
    }
    kwh, kw = hardware()
    bess = cfg["bess"]
    ac = kwh * (bess["soc_max"]["value"] - bess["soc_min"]["value"]) * bess["eta_discharge"]["value"]
    costs, gaps = [], []
    for case, suffix in [("low", "_low"), ("central", ""), ("high", "_high")]:

        def price(leaf, *, inverse=False, case=case):
            if case == "central" or leaf["range"] is None:
                return leaf["value"]
            return leaf["range"][int((case == "high") != inverse)]

        gateway = price(cap["edge_gateway_inr"])
        starters = pumps * price(cap["smart_relay_inr"])
        yard = vehicles * price(cap["evse_controller_inr"])
        sim = 12 * price(op["sim_inr_month"])
        staff = 12 * price(op["operator_inr_month"]) * price(op["operator_fte_per_dt"])
        upkeep = 12 * price(op["maintenance_inr_month_per_dt"])
        local = starters / HORIZON + staff + upkeep
        annual = local + gateway / HORIZON + sim
        mixed = annual + yard / HORIZON
        for tier, cost, total in [
            ("lean_core_pumps", starters + gateway, annual),
            ("lean_core_yard", starters + gateway + yard, mixed),
        ]:
            row = tiers[tier]
            check(cost, row["core_capex_inr" + suffix], tier)
            check(total, row["core_annual_inr" + suffix], tier)
            check(total / households / 12, row["core_inr_per_household_month" + suffix], tier)

        block, inverter = kwh * price(bat["energy_inr_kwh"]), kw * price(bat["pcs_inr_kw"])
        isolation = price(cap["bess_isolation_inr"])
        install = price(bat["installation_frac"])
        storage = (block + inverter) * (1 + install) + isolation
        fade_years = 100 * (1 - price(life["eol_soh_new"])) / price(life["capacity_fade_pp_per_yr"])
        cycle_years = price(life["cycle_life_new"], inverse=True) / (365 * life["cycles_per_day"]["value"])
        interval = min(fade_years, cycle_years)
        changes = [t * interval for t in range(1, HORIZON + 1) if round(t * interval, 9) < HORIZON]
        rate = life["discount_rate"]["value"]
        replacements = sum(block * (1 + install) / (1 + rate) ** t for t in changes)
        om = storage * price(life["om_frac_per_yr"])
        pv = storage + replacements + sum(om / (1 + rate) ** y for y in range(1, HORIZON + 1))
        for key, value in dict(
            capex_inr=storage,
            replacements=len(changes),
            pv_cost_inr=pv,
            deliverable_kwh=ac,
            pv_replacement_inr=replacements,
        ).items():
            check(value, cells[case][key], key)
        costs.append(
            dict(
                case=case,
                households=households,
                pump_starters_inr=starters,
                gateway_inr=gateway,
                yard_inr=yard,
                sim_inr_yr=sim,
                operator_fte=price(op["operator_fte_per_dt"]),
                operator_inr_yr=staff,
                maintenance_inr_yr=upkeep,
                local_inr_yr=local,
                pumps_inr=starters + gateway,
                pumps_inr_yr=annual,
                pumps_inr_hh_month=annual / households / 12,
                mixed_controls_inr=starters + gateway + yard,
                mixed_controls_inr_yr=mixed,
                dc_block_inr=block,
                inverter_inr=inverter,
                isolation_inr=isolation,
                installation_inr=(block + inverter) * install,
                storage_inr=storage,
                storage_om_inr_yr=om,
                replacements=len(changes),
                first_change_year=changes[0] if changes else "",
                replacement_present_inr=replacements,
                storage_present_10yr_inr=pv,
                max_ac_kwh=ac,
                mixed_with_storage_inr=starters + gateway + yard + storage,
            )
        )
        pooled = annual - bill - loss
        # The archive labels net bounds in benefit order, the reverse of cost order.
        check(
            -pooled,
            baseline["core_net_inr_yr" + {"low": "_high", "central": "", "high": "_low"}[case]],
            "net",
        )
        extra = annual - local
        for field, value in dict(
            days=91,
            rival_cost_inr=local,
            candidate_cost_inr=annual,
            pump_retained_inr=service_bill,
            loss_credit_inr=service_loss,
            funder_gap_inr=extra - service_loss,
        ).items():
            check(value, budgets[case][field], field)
        gaps.append(
            dict(
                case=case,
                stress_365_bill_proxy_inr=bill,
                stress_365_loss_proxy_inr=loss,
                stress_no_transfer_gap_inr=annual - loss,
                stress_pooled_gap_inr=pooled,
                separate_service_increment_inr_yr=extra,
                service_91d_pump_retained_inr=service_bill,
                service_91d_loss_proxy_inr=service_loss,
                service_no_transfer_gap_inr_yr=extra - service_loss,
            )
        )
    return {"affordability.csv": costs, "funding.csv": gaps, "access.csv": access_cases()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Refresh only the derived CSV files")
    args = parser.parse_args()
    for filename, rows in compute().items():
        f = io.StringIO()
        writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(v, 6) if isinstance(v, float) else v for k, v in row.items()})
        path = OUT / filename
        if args.write:
            path.write_text(f.getvalue(), encoding="utf-8")
        elif path.read_text(encoding="utf-8") != f.getvalue():
            raise ValueError(f"Stale output: {filename}")
    print("Verified three cost cases, separate funding comparisons and five read-only data scenarios.")


if __name__ == "__main__":
    main()
