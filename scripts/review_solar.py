"""Internal review of synthetic solar cases. See review/solar/PROTOCOL.md."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import platform
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import yaml

from dtg.config import repo_root, value
from dtg.dispatch.reserve import ReserveOnly
from dtg.experiments._common import package_version
from dtg.experiments.metrics import compute
from dtg.forecasting.base import QuantileForecast
from dtg.simulator.loads import net_kva
from dtg.simulator.run import ScenarioRun, git_metadata, resolve

ROOT = repo_root()
REVIEW = ROOT / "review" / "solar"
ORIGINAL = ROOT / "outputs" / "intermittency_review"
FALLBACK = {"hold_last", "fallback_greedy"}
KEYS = """
outage_min essential_eens_kwh total_unserved_kwh peak_kva peak_pu max_hot_spot_c max_top_oil_c
minutes_over_normal_criterion_min minutes_over_hot_spot_min minutes_over_top_oil_min minutes_over_current_min
insufficient_flex_events_n hours_above_1pu_h losses_kwh pv_self_consumption_kwh flex_kwh_solar_window_kwh
pump_shortfall_h tod_energy_cost_inr curtailed_kwh ev_unmet_kwh
""".split()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data, *, compact=False):
    path.write_bytes(
        (
            json.dumps(
                data,
                allow_nan=False,
                indent=None if compact else 2,
                separators=(",", ":") if compact else None,
            )
            + "\n"
        ).encode()
    )


def check_supply(ctx):
    flags = ctx.signals.supply_available
    if bool(flags[0]) != ctx.supply or not all(flags[1:]):
        raise ValueError(f"Incorrect present supply or exposed future outage at {ctx.t}")


class TracedRun(ScenarioRun):
    """Observe completed steps without changing plans, sensor values or metrics."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.start_soc = float(self.plant.bess.soc)
        self.pumps = {key: [] for key in self.pump_ids}
        self.demand = []

    def begin_step(self, i):
        ctx = super().begin_step(i)
        check_supply(ctx)
        return ctx

    def apply(self, ctx, plan):
        record = super().apply(ctx, plan)
        for key in self.pump_ids:
            self.pumps[key].append(float(record.result.p_kw[key]))
        self.demand.append(float(record.result.p_kw.sum()))
        return record

    def snapshot(self, result):
        ts = result.timeseries
        if len(ts) != 96 or not self.hide_future_outages:
            raise ValueError("Expected one complete day with future outages hidden")
        name = "reserve_tariff" if self.controller_label == "tariff_dr" else self.controller_label
        statuses = ts.solver_status.tolist()
        common = {
            "time": [t.isoformat() for t in ts.index],
            "grid": ts.supply_available.tolist(),
            "pv_potential_kw": self.pv.tolist(),
            "rated_kva": float(self.params.rated_kva),
            "pv_kwp": float(value(self.cfg, "pv.aggregate_kwp")),
            "bess_topology": self.plant.bess.topology,
            "initial_soc": self.start_soc,
        }
        trace = {
            "pv_kw": ts.pv_kw.tolist(),
            "demand_kw": self.demand,
            "net_kw": ts.dt_p_kw.tolist(),
            "loading_kva": ts.dt_kva.tolist(),
            "soc": ts.bess_soc.tolist(),
            "bess_kw": ts.bess_p_kw.tolist(),
            "hot_spot_c": ts.hot_spot_c.tolist(),
            "pump_kw": [sum(values) for values in zip(*self.pumps.values(), strict=True)],
            "pumps_kw": self.pumps,
            "fallback": [s in FALLBACK for s in statuses],
            "status": statuses,
            "critical_unserved_kw": ts.critical_unserved_kw.tolist(),
        }
        metrics = compute(result)
        pumps = result.load_tables["pump_run_by_day"]
        summary = {
            "scenario": self.spec["name"],
            "controller": name,
            **{k: float(metrics[k]) if math.isfinite(metrics[k]) else None for k in KEYS},
            **{k: v for k, v in result.summary.items() if k.startswith("ev_")},
            "pv_potential_kwh": float(self.pv.sum() * self.step_h),
            "pv_total_kwh": float(ts.pv_kw.sum() * self.step_h),
            "pump_extra_h": float((pumps.run_h - pumps.target_run_h).clip(lower=0).sum()),
            "final_bess_soc": float(ts.bess_soc.iloc[-1]),
            "status_counts": dict(Counter(statuses)),
            "fallback_n": sum(trace["fallback"]),
            "supply_checks": len(ts),
        }
        return {"summary": summary, "common": common, "trace": trace}


def original(out):
    """Use the original CLI for both scenarios, retaining an additional trace per cell."""
    import eval_intermittency as evaluation

    cells = []
    script_sha = sha(Path(__file__))

    class Capture(TracedRun):
        def finish(self, *args, **kwargs):
            result = super().finish(*args, **kwargs)
            cells.append(self.snapshot(result))
            return result

    old_args = sys.argv
    runner = evaluation.ScenarioRun
    try:
        evaluation.ScenarioRun = Capture
        sys.argv = [evaluation.__file__, "--out", str(out)]
        evaluation.main()
    finally:
        evaluation.ScenarioRun = runner
        sys.argv = old_args
    save(out / "captured.json", {"script_sha256": script_sha, "cells": cells}, compact=True)


PAIR = ("reserve_tariff", "reserve_flex")
GRIDS = ("outage", "grid_on")
PROFILES = ("variable", "smooth")
CLOUD = ROOT / "scenarios" / "re_cloud_ramp.yaml"


def smooth_pv(pv: pd.Series, cap: float) -> pd.Series:
    """Smooth one simulated day of AC potential and conserve its energy exactly up to float error."""
    if len(pv) != 96 or not np.isfinite(cap) or cap <= 0 or not pv.between(0, cap).all():
        raise ValueError("Expected 96 finite non-negative values bounded by the PV rating")
    target = float(pv.sum())
    if not target:
        return pv.copy()
    kernel = np.ones(17) / 17
    base = np.where(pv > 0, np.convolve(pv, kernel, mode="same"), 0.0)
    scaled = np.zeros_like(base)
    free = base > 0
    while free.any():
        scaled[free] = base[free] * ((target - scaled[~free].sum()) / base[free].sum())
        clipped = scaled > cap
        if not clipped.any():
            break
        scaled[clipped] = cap
        free[clipped] = False
    if abs(scaled.sum() - target) > 1e-8 or scaled.min() < 0 or scaled.max() > cap:
        raise ValueError("Infeasible PV allocation")
    return pd.Series(scaled, index=pv.index, name=pv.name)


def current_only(run, ctx, charge):
    """Mask all future observations, including the optional references on the rule instances."""
    state = run.plant.device_states(ctx.t)
    state["ev"] = {k: s for k, s in state["ev"].items() if s["present"]}
    present = {k: f for k, f in ctx.present.items() if f.load_class != "ev_charger" or k in state["ev"]}
    # A currently connected request includes its declared parking terms, including any midday window.
    online = {k: ctx.obs.endpoint_online[k] for k in present}
    obs = replace(ctx.obs, endpoint_online=online)
    count = len(ctx.forecast.index)

    def flat(x):
        return np.full(count, x, dtype=float)

    forecast = QuantileForecast(ctx.forecast.index, {q: flat(obs.dt_kva) for q in (0.1, 0.5, 0.9)})
    signals = replace(ctx.signals, pv_fc_kw=flat(ctx.pv_kw if ctx.supply else 0.0))
    plant = SimpleNamespace(bess=run.plant.bess, device_states=lambda _: state)
    run.controller.plant = plant
    if charge is not None:
        charge.plant = plant
        run.controller.loadset = SimpleNamespace(p_kw=run.loads.p_kw.loc[[ctx.t], run.pump_ids])
        run.controller.all_flex = present
    return replace(
        ctx, obs=obs, present=present, forecast=forecast, signals=signals, ambient_fc_c=flat(obs.ambient_c)
    )


def fingerprint(run):
    """Bind every uncontrolled load, request, equipment setting and ambient value before policy action."""
    h = hashlib.sha256()
    for frame in (run.loads.p_kw, run.loads.q_kvar, run.loads.ev_requests, run.loads.meta, run.ambient):
        h.update(frame.to_csv(lineterminator="\n").encode())
    h.update(json.dumps([run.cfg, run.seed, run.start_soc, run.import_limit_kva], sort_keys=True).encode())
    return h.hexdigest()


def paired_cell(grid_case, pv_case, controller):
    spec = yaml.safe_load(CLOUD.read_text())
    if grid_case == "grid_on":
        spec["events"]["overrides"]["outages_local"] = []
    tariff = controller == "reserve_tariff"
    spec["controller"]["name"] = "tariff_dr" if tariff else controller
    run = TracedRun(spec, hide_future_outages=True)
    digest = fingerprint(run)
    if run.needs_headroom or run.enforce_pump_limits or run.pv.iloc[0] != 0:
        raise ValueError("Unexpected horizon, interlock or midnight PV")
    if pv_case == "smooth":
        run.pv = smooth_pv(run.pv, float(value(run.cfg, "pv.aggregate_kwp")))
        run.bau = net_kva(run.loads, run.pv)
    charge = ReserveOnly(run.cfg, run.plant, run.loads, run.params, run.criterion, None) if tariff else None
    for i in range(run.n_steps):
        ctx = current_only(run, run.begin_step(i), charge)
        plan = run.plan_with(run.controller, ctx)
        if charge is not None:
            reserve = run.plan_with(charge, ctx)
            plan = replace(plan, actions=plan.actions + reserve.actions)
        record = run.apply(ctx, plan)
        b = run.plant.bess
        if (
            not b.soc_min - 1e-8 <= b.soc <= b.soc_max + 1e-8
            or abs(record.result.bess_p_kw) > b.p_max_kw + 1e-8
        ):
            raise ValueError("Battery limit exceeded")
        for k in run.pump_ids:
            if not 0 <= run.pumps[k][-1] <= run.flex[k].p_max_kw + 1e-8:
                raise ValueError("Pump power limit exceeded")
    cell = run.snapshot(run.finish(write=False))
    cell["summary"].update(
        grid_case=grid_case,
        pv_case=pv_case,
        fixed_inputs_sha256=digest,
        max_pv_ramp_kw_15min=float(run.pv.diff().abs().max()),
    )
    return cell


def effect(rows):
    raw = {(r["grid_case"], r["pv_case"], r["controller"]): r["pump_shortfall_h"] for r in rows}
    if len(rows) != 8 or len(raw) != 8:
        raise ValueError("Incomplete or duplicate comparison")

    def gap(g, p):
        return raw[g, p, PAIR[0]] - raw[g, p, PAIR[1]]

    return {g: gap(g, "variable") - gap(g, "smooth") for g in GRIDS}


def aligned(cells):
    output = {"step_min": 15, "scenarios": {}}
    for cell in cells:
        row = cell["summary"]
        name = row["scenario"]
        if row.get("pv_case") == "smooth":
            name += "_smooth"
        if row.get("grid_case") == "grid_on":
            name += "_grid_on"
        case = output["scenarios"].setdefault(name, {**cell["common"], "policies": {}})
        if any(case[k] != v for k, v in cell["common"].items()):
            raise ValueError(f"Unmatched timestamps, grid, equipment or PV for {name}")
        if row["controller"] in case["policies"]:
            raise ValueError("Duplicate policy")
        case["policies"][row["controller"]] = cell["trace"]
    return output


def paired():
    cells = []
    for grid in GRIDS:
        for profile in PROFILES:
            for policy in PAIR:
                print(grid, profile, policy, flush=True)
                cells.append(paired_cell(grid, profile, policy))
    rows = [cell["summary"] for cell in cells]
    if len({r["fixed_inputs_sha256"] for r in rows}) != 1:
        raise ValueError("Fixed inputs changed across arms")
    traces = aligned(cells)
    for r in rows:
        if r["outage_min"] != (240 if r["grid_case"] == "outage" else 0):
            raise ValueError("Incorrect outage window")
    if np.ptp([r["pv_potential_kwh"] for r in rows]) > 1e-8:
        raise ValueError("Potential PV energy mismatch")
    summary = {"paired": rows, "effect_h": effect(rows)}
    raw = {
        "summary": summary,
        "traces": traces,
        "metadata": {
            **git_metadata(),
            "script_sha256": sha(Path(__file__)),
            "python": platform.python_version(),
            "platform": platform.system(),
            "packages": {p: package_version(p) for p in ("numpy", "pandas", "pyyaml", "matplotlib")},
            "seed": 20261207,
            "n_runs": len(rows),
            "fixed_inputs_sha256": rows[0]["fixed_inputs_sha256"],
            "protocol_sha256": sha(REVIEW / "PROTOCOL.md"),
        },
    }
    RAW.mkdir(exist_ok=True)
    save(RAW / "paired.json", raw, compact=True)
    print(summary["effect_h"])


MONSOON = ROOT / "scenarios" / "re_monsoon_low_solar.yaml"
POLICIES = ("no_control", "battery_only", "reserve_only", *PAIR, "dt_guardian")
SOURCES = (
    Path(__file__).resolve(),
    ROOT / "scripts/eval_intermittency.py",
    ROOT / "config/assumptions.yaml",
    ROOT / "data/weather/lucknow_summer.csv",
    CLOUD,
    MONSOON,
    REVIEW / "PROTOCOL.md",
)


def read(path):
    return json.loads(path.read_bytes())


def equal(a, b, name):
    if not np.allclose(a, b, atol=1e-7, rtol=0):
        raise ValueError(f"Trace or control mismatch in {name}")


def energy_check(case, trace, row, cfg):
    """Reconcile results against raw 15-minute measurements without rerunning a policy."""
    if len(case["grid"]) != 96 or row["supply_checks"] != 96:
        raise ValueError("Missing steps")
    grid = np.array(case["grid"], dtype=bool)
    pv = np.array(trace["pv_kw"])
    potential = np.array(case["pv_potential_kw"])
    net = np.array(trace["net_kw"])
    bess = np.array(trace["bess_kw"])
    soc = np.array(trace["soc"])
    load = np.array(trace["loading_kva"])
    pumps = np.array(list(trace["pumps_kw"].values()))
    if not np.all((potential >= 0) & (potential <= case["pv_kwp"])):
        raise ValueError("PV outside inverter limit")
    equal(grid * potential, pv, "PV disconnect")
    equal(net[~grid], 0, "grid flow in outage")
    equal(pumps[:, ~grid], 0, "pump draw in outage")
    equal(np.array(trace["demand_kw"]) - pv - bess, net, "AC balance")
    equal(sum(trace["fallback"]), row["fallback_n"], "fallback count")
    equal([s in FALLBACK for s in trace["status"]], trace["fallback"], "fallback markers")
    if Counter(trace["status"]) != row["status_counts"]:
        raise ValueError("Status totals differ")
    equal(net.size, 96, "step count")
    equal(potential.sum() / 4, row["pv_potential_kwh"], "PV potential")
    equal(pv.sum() / 4, row["pv_total_kwh"], "connected PV")
    equal(np.maximum(0, pv + np.minimum(net, 0)).sum() / 4, row["pv_self_consumption_kwh"], "local PV")
    equal(load.max(), row["peak_kva"], "peak")
    equal(max(trace["hot_spot_c"]), row["max_hot_spot_c"], "temperature")
    equal(sum(trace["critical_unserved_kw"]) / 4, row["essential_eens_kwh"], "critical deficit")
    equal((~grid).sum() * 15, row["outage_min"], "outage duration")
    profile = value(cfg, "transformer.thermal_profile")
    copper = value(cfg, f"thermal_profiles.{profile}.p_ll_rated_w") / 1000
    equal(np.sum((load / case["rated_kva"]) ** 2) / 4 * copper, row["losses_kwh"], "copper losses")
    rated = value(cfg, "pumps.rating_kw")
    if pumps.shape != (value(cfg, "pumps.count"), 96) or np.any((pumps < 0) | (pumps > rated + 1e-7)):
        raise ValueError("Pump shape or power")
    delta = pumps.sum(axis=1) / (4 * rated) - value(cfg, "pumps.daily_run_h")
    equal(np.maximum(-delta, 0).sum(), row["pump_shortfall_h"], "pump shortfall")
    equal(np.maximum(delta, 0).sum(), row["pump_extra_h"], "pump overrun")
    equal(pumps.sum(axis=0), trace["pump_kw"], "pump total")
    equal(case["initial_soc"], value(cfg, "bess.soc_init"), "initial battery")
    equal(soc[-1], row["final_bess_soc"], "final battery")
    charge = np.maximum(-bess, 0) * value(cfg, "bess.eta_charge")
    discharge = np.maximum(bess, 0) / value(cfg, "bess.eta_discharge")
    stored = np.diff(soc, prepend=case["initial_soc"]) * value(cfg, "bess.energy_kwh")
    equal(stored, (charge - discharge) / 4, "battery balance")


def validated_original(out):
    meta = read(out / "manifest.json")
    for file in ("intermittency.csv", "intermittency.md"):
        if sha(out / file) != meta["sha256"][file]:
            raise ValueError(f"Original checksum mismatch for {file}")
    capture = read(out / "captured.json")
    with (out / "intermittency.csv").open(encoding="utf-8", newline="") as handle:
        csv_rows = list(csv.DictReader(handle))
    if not meta["hide_future_outages"] or meta["n_runs"] != 12 or len(csv_rows) != 12:
        raise ValueError("Expected twelve original runs with outage masking")
    for cell, raw in zip(capture["cells"], csv_rows, strict=True):
        row = cell["summary"]
        if raw["hide_future_outages"] != "True" or row["status_counts"] != json.loads(
            raw["solver_status_counts"]
        ):
            raise ValueError("Outage flag or solver status mismatch")
        for key in raw.keys() & row.keys():
            if key in ("scenario", "controller"):
                if row[key] != raw[key]:
                    raise ValueError(f"Unexpected {key}")
            elif row[key] is None:
                if raw[key] != "":
                    raise ValueError(f"Expected missing {key}")
            else:
                equal(row[key], float(raw[key]), key)
    return capture, meta


def check_bundle(summary, traces):
    if effect(summary["paired"]) != summary["effect_h"]:
        raise ValueError("Incorrect difference of differences")
    if len({r["fixed_inputs_sha256"] for r in summary["paired"]}) != 1:
        raise ValueError("Unmatched inputs in the controlled comparison")
    scenarios = traces["scenarios"]
    if traces["step_min"] != 15 or len(summary["original"]) != 12:
        raise ValueError("Invalid number of runs or sample cadence")
    configs = {path.stem: resolve(path)[1] for path in (CLOUD, MONSOON)}
    original = {(r["scenario"], r["controller"]): r for r in summary["original"]}
    for name in configs:
        case = scenarios[name]
        day = "2024-05-07" if name == CLOUD.stem else "2024-06-29"
        times = pd.date_range(day, periods=96, freq="15min", tz="Asia/Kolkata")
        windows = [(70, 86)] if name == CLOUD.stem else [(74, 82), (86, 94)]
        grid = [not any(start <= i < end for start, end in windows) for i in range(96)]
        if [t.isoformat() for t in times] != case["time"] or grid != case["grid"]:
            raise ValueError(f"Unmatched event schedule in {name}")
        if set(scenarios[name]["policies"]) != set(POLICIES):
            raise ValueError(f"Expected six controllers for {name}")
        for policy, trace in scenarios[name]["policies"].items():
            energy_check(scenarios[name], trace, original[name, policy], configs[name])
    default = scenarios[CLOUD.stem]
    smooth = smooth_pv(pd.Series(default["pv_potential_kw"]), default["pv_kwp"])
    if smooth.diff().abs().max() >= np.max(np.abs(np.diff(default["pv_potential_kw"]))):
        raise ValueError("Experimental profile did not reduce the maximum PV ramp")
    for r in summary["paired"]:
        name = CLOUD.stem + ("_smooth" if r["pv_case"] == "smooth" else "")
        on = r["grid_case"] == "grid_on"
        case = scenarios[name + ("_grid_on" if on else "")]
        if case["time"] != default["time"] or case["grid"] != ([True] * 96 if on else default["grid"]):
            raise ValueError("Grid schedule or timestamps changed")
        equal(
            case["pv_potential_kw"], smooth if r["pv_case"] == "smooth" else default["pv_potential_kw"], name
        )
        energy_check(case, case["policies"][r["controller"]], r, configs[CLOUD.stem])


def merge(traces, capture):
    """Keep a single copy of matched variable-PV traces, after checking the restricted replay."""
    source = aligned(capture["cells"])["scenarios"]
    cases = traces["scenarios"]
    a, b = cases[CLOUD.stem], source[CLOUD.stem]
    if a["time"] != b["time"] or a["grid"] != b["grid"]:
        raise ValueError("Different outage schedule in the original case")
    for policy in PAIR:
        x, y = a["policies"][policy], b["policies"][policy]
        for key in ("loading_kva", "net_kw", "demand_kw", "pv_kw", "bess_kw", "pump_kw", "hot_spot_c", "soc"):
            equal(x[key], y[key], key)
        for key in x["pumps_kw"]:
            equal(x["pumps_kw"][key], y["pumps_kw"][key], key)
    cases.update(source)


LABELS = {
    "no_control": "No control",
    "battery_only": "Battery only",
    "reserve_only": "Recharge",
    "reserve_tariff": "Tariff timing",
    "reserve_flex": "Local schedule",
    "dt_guardian": "Optimiser",
}
INK = "#17334C"
TEAL = "#007963"
SHADE = "#FFE4CF"
PURPLE = "#75589A"


def plot(case, file, *, smooth=None):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    paired_plot = smooth is not None
    cols = 1 if paired_plot else 6
    width = 12 if paired_plot else 18
    fig = Figure(figsize=(width, 9), dpi=125)
    FigureCanvasAgg(fig)
    panels = fig.subplots(5, cols, sharex=True, sharey="row", squeeze=False)
    left = 0.19 if paired_plot else 0.13
    fig.subplots_adjust(top=0.765, bottom=0.14, left=left, right=0.97, wspace=0.12, hspace=0.22)
    day = pd.Timestamp(case["time"][0])
    local = "reserve_flex"
    powers = case["policies"]
    keys = ("pv_kw", "net_kw", "loading_kva", "soc", "pump_kw")
    names = (
        "Connected PV\nkW",
        "Net grid draw\nkW",
        "Transformer\nkVA",
        "Battery charge\n%",
        "Pump power\nkW",
    )
    title = (
        "Equal daily solar potential, different timing"
        if paired_plot
        else f"{'Afternoon cloud' if day.month == 5 else 'Low solar'}  /  Six schedules on the same day"
    )
    description = (
        "Local schedule   •   Experimental smoothing conserves daily potential. The outage disconnects PV."
        if paired_plot
        else f"{case['pv_kwp']:g} kWp solar   •   30 kWh battery on the "
        + ("LV busbar" if case["bess_topology"] == "lv_busbar" else "critical bus")
        + "   •   200 kVA transformer"
    )
    header = f"SYNTHETIC SIMULATION   /   LUCKNOW   /   {day:%d %B %Y}".upper()
    fig.text(0.043, 0.945, header, color=TEAL, weight="bold", fontsize=11)
    fig.text(0.043, 0.89, title, color=INK, weight="bold", fontsize=23)
    fig.text(0.044, 0.853, description, color=INK, fontsize=12)
    styles = [(TEAL, "Variable PV" if paired_plot else "Local schedule", "-")]
    styles += [(PURPLE if paired_plot else INK, "Smoothed input" if paired_plot else "Other policies", "--")]
    legends = [Line2D([], [], color=c, label=s, ls=ls, lw=2) for c, s, ls in styles] + [
        Patch(color=SHADE, label="Imposed outage"),
        Line2D([], [], color="#BA5414", ls=":", label="200 kVA rating"),
    ]
    fig.legend(handles=legends, loc="upper right", bbox_to_anchor=(0.98, 0.84), frameon=False, ncol=4)
    edges = np.arange(97) / 4
    outage = np.flatnonzero(np.diff([False, *[not g for g in case["grid"]], False]))
    for col, policy in enumerate([local] if paired_plot else POLICIES):
        for i, key in enumerate(keys):
            ax = panels[i, col]
            for a, b in outage.reshape((-1, 2)):
                ax.axvspan(edges[a], edges[b], facecolor=SHADE)
            if key == "loading_kva":
                ax.axhline(case["rated_kva"], color="#BA5414", linestyle=":", linewidth=1.3)
            if key == "net_kw":
                ax.axhline(0, color="#9CAFB6", linewidth=0.85)
            scale = 100 if key == "soc" else 1
            if paired_plot:
                ax.stairs(
                    np.array(smooth["policies"][local][key]) * scale,
                    edges,
                    baseline=None,
                    color=PURPLE,
                    ls="--",
                    lw=2.5,
                )
            ax.stairs(
                np.array(powers[policy][key]) * scale,
                edges,
                baseline=None,
                color=TEAL if policy == local else INK,
                lw=1.7,
                ls="-" if policy == local else "--",
            )
            ax.set_xlim(0, 24)
            ax.set_axisbelow(True)
            ax.grid(color="#E3E9EB", lw=0.65)
            ax.spines[:].set_visible(False)
            ax.tick_params(labelsize=10, length=0, colors=INK, pad=6)
            ax.set_xticks(np.arange(0, 25, 3 if paired_plot else 6))
            if key == "soc":
                ax.set_ylim(-3, 103)
            if col == 0:
                ax.set_ylabel(names[i], rotation=0, ha="left", va="center", weight="bold", color=INK)
                ax.yaxis.set_label_coords(-0.19 if paired_plot else -0.69, 0.5)
            if i == 0 and not paired_plot:
                ax.set_title(LABELS[policy], weight="bold", color=TEAL if policy == local else INK)
    fig.text(0.5, 0.076, "Local hour (IST)   /   15-minute intervals", ha="center", fontsize=11, color=INK)
    note = "Simulated loads and grid cuts. A drop in PV does not establish the cause of an outage."
    source = "Open-Meteo ERA5 weather (CC BY 4.0) • DT Guardian simulation • review/solar/traces.json"
    fig.text(0.043, 0.043, note, fontsize=10, color=INK)
    fig.text(0.043, 0.018, source, fontsize=9, color=INK)
    fig.savefig(file, metadata={"Software": "DT Guardian review"})


def charts(traces):
    cases = traces["scenarios"]
    for name in (CLOUD.stem, MONSOON.stem):
        plot(cases[name], REVIEW / f"{name}.png")
    plot(cases[CLOUD.stem], REVIEW / "smoothing.png", smooth=cases[CLOUD.stem + "_smooth"])


RAW = REVIEW / "raw"
CAPTURE_V1 = "1db6fed0746fd5189a6ee5a3350d2ba5cafbcacc52096d6f9a4088db198f43ad"
CROSSWALK = {
    "temporary_windows_git_sha": "ddc757384c6f742aa8f5d1c6dadbaf25e2c5cc57",
    "source_archive": "1a3e314318314340ccc0f1ada46f28f367654251",
    "lf_only_eval_intermittency_from": "b243785e100ee3ce030410e0061bdbd8d81b9499",
    "scripts/review_solar.py": "review/solar/raw/capture-v1.py.txt",
    "wrapper_sha256": CAPTURE_V1,
}
INPUTS = (
    *SOURCES,
    *[
        ROOT / f"src/dtg/{module}.py"
        for module in (
            "simulator/run",
            "simulator/plant",
            "simulator/renewable",
            "experiments/metrics",
            "dispatch/reserve",
            "dispatch/baselines",
            "simulator/loads",
            "simulator/outages",
        )
    ],
)


def report(summary):
    """Render the compact results table from unrounded cells, keeping clock-window kWh distinct."""
    parts = [
        "# Solar stress test • internal review",
        "",
        "One synthetic day per scenario. Compare within each table only. "
        "See the [protocol](PROTOCOL.md), [reading guide](README.md) and [source rows](summary.json).",
        "",
        "## Controlled comparison on 7 May",
        "",
        "The primary outcome is the difference in pump-hours recovered by local scheduling over tariff "
        "timing under variable PV, minus the same difference under smoothed PV.",
        "",
    ]
    for grid, label in zip(GRIDS, ("Imposed interruption", "Grid on throughout"), strict=True):
        rows = [r for r in summary["paired"] if r["grid_case"] == grid]
        variable, smooth = rows[0], rows[2]
        parts.append(
            f"- **{label}** gave **{summary['effect_h'][grid]:+.2f} pump-hours**. "
            f"Both inputs have {variable['pv_potential_kwh']:.2f} kWh potential. "
            f"Connected generation was {variable['pv_total_kwh']:.2f} kWh under variable PV and "
            f"{smooth['pv_total_kwh']:.2f} kWh under smooth PV."
        )
    if all(r["pump_shortfall_h"] == 0 for r in summary["paired"]):
        parts += [
            "",
            "**Neither rule missed pump runtime in any arm.** No additional pump benefit from solar "
            "variability was detectable on this day. Both rules already met the target.",
        ]
    parts += ["", "[Compare the local rule under both solar profiles](smoothing.png)", ""]
    groups = [("Controlled runs", summary["paired"])]
    for path in (CLOUD, MONSOON):
        groups.append((path.stem, [r for r in summary["original"] if r["scenario"] == path.stem]))
    for title, rows in groups:
        parts += [f"## {title}", ""]
        if title != "Controlled runs":
            parts += [f"[Aligned 15-minute traces for all six policies]({title}.png)", ""]
        parts += [
            "| Run | Missing pump h | Critical kWh missed | Peak kVA | Hot spot °C | Over limits min | "
            "End charge % | Local PV kWh | 09–16 flex kWh | Copper kWh | Cost proxy ₹ | Fallbacks |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for r in rows:
            prefix = f"{r['grid_case']} / {r['pv_case']} / " if "grid_case" in r else ""
            parts.append(
                f"| {prefix}{LABELS[r['controller']]} | {r['pump_shortfall_h']:.2f} | "
                f"{r['essential_eens_kwh']:.2f} | {r['peak_kva']:.2f} | {r['max_hot_spot_c']:.2f} | "
                f"{r['minutes_over_normal_criterion_min']:.0f} | {100 * r['final_bess_soc']:.2f} | "
                f"{r['pv_self_consumption_kwh']:.2f} | {r['flex_kwh_solar_window_kwh']:.2f} | "
                f"{r['losses_kwh']:.2f} | {r['tod_energy_cost_inr']:.2f} | {r['fallback_n']} |"
            )
        parts.append("")
    return "\n".join(parts)


def assemble(out):
    capture, meta = validated_original(out)
    controlled = read(RAW / "paired.json")
    summary, traces = controlled["summary"], controlled["traces"]
    merge(traces, capture)
    summary["original"] = [cell["summary"] for cell in capture["cells"]]
    check_bundle(summary, traces)
    RAW.mkdir(exist_ok=True)
    for name in ("intermittency.csv", "intermittency.md", "manifest.json", "captured.json"):
        (RAW / name).write_bytes((out / name).read_bytes())
    save(REVIEW / "summary.json", summary)
    save(REVIEW / "traces.json", traces, compact=True)
    (REVIEW / "results.md").write_bytes(report(summary).encode())
    charts(traces)
    crosswalk = None
    if meta["git_sha"] == CROSSWALK["temporary_windows_git_sha"]:
        if capture["script_sha256"] != CAPTURE_V1 or sha(RAW / "capture-v1.py.txt") != CAPTURE_V1:
            raise ValueError("Capture wrapper changed")
        crosswalk = CROSSWALK
    files = [
        f
        for f in REVIEW.rglob("*")
        if f.is_file() and f != REVIEW / "manifest.json" and not f.name.startswith(".")
    ]
    manifest = {
        "status": "Internal simulation only. Scientific and organiser review pending.",
        "original": meta,
        "source_crosswalk": crosswalk,
        "paired": controlled["metadata"],
        "checks": {
            stage: {k: sum(r[k] for r in summary[stage]) for k in ("supply_checks", "fallback_n")}
            for stage in ("paired", "original")
        },
        "sha256": {f.relative_to(ROOT).as_posix(): sha(f) for f in sorted(set(files) | set(INPUTS))},
    }
    save(REVIEW / "manifest.json", manifest)
    verify()


def verify():
    manifest = read(REVIEW / "manifest.json")
    for name, digest in manifest["sha256"].items():
        if sha(ROOT / name) != digest:
            raise ValueError(f"Checksum mismatch for {name}")
    summary, traces = read(REVIEW / "summary.json"), read(REVIEW / "traces.json")
    capture, meta = validated_original(RAW)
    controlled = read(RAW / "paired.json")
    if controlled["metadata"] != manifest["paired"] or summary["paired"] != controlled["summary"]["paired"]:
        raise ValueError("Raw controlled runs and review disagree")
    merge(controlled["traces"], capture)
    if controlled["traces"] != traces:
        raise ValueError("Controlled values differ from the full traces")
    if meta != manifest["original"] or summary["original"] != [c["summary"] for c in capture["cells"]]:
        raise ValueError("Raw source and review disagree")
    for name, case in aligned(capture["cells"])["scenarios"].items():
        if traces["scenarios"][name] != case:
            raise ValueError("Captured values differ from the full traces")
    check_bundle(summary, traces)
    if (REVIEW / "results.md").read_text(encoding="utf-8") != report(summary):
        raise ValueError("Results table is stale")
    print("Verified 12 original and 8 controlled runs", manifest["checks"])


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    for action in ("original", "paired", "assemble", "verify"):
        group.add_argument(f"--{action}", action="store_true")
    parser.add_argument("--out", type=Path, default=ORIGINAL)
    args = parser.parse_args()
    if args.original:
        original(args.out)
    elif args.paired:
        paired()
    elif args.assemble:
        assemble(args.out)
    else:
        verify()
