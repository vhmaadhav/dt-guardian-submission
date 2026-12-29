"""Matched synthetic pump study. Historical releases and sealed holdouts are never modified."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from math import acos, hypot, tan
from typing import Any

import numpy as np
import pandas as pd

from dtg.config import value
from dtg.dispatch.water_policy import request_order
from dtg.experiments.lean_core import TIERS
from dtg.simulator.renewable import tod_price
from dtg.simulator.run import ScenarioRun
from dtg.simulator.water import WaterState, service_config
from dtg.thermal.headroom import DEFAULT_TOL_KVA, _hold_is_safe, headroom
from dtg.thermal.model import steady_state, step


def smooth_pv(pv: np.ndarray) -> np.ndarray:
    """Equal daily energy, synthetic 06:00-18:00 half-sine. Offline counterfactual only."""
    shape = np.maximum(0.0, np.sin(np.pi * (np.arange(96) + 0.5 - 24) / 48))
    return (np.asarray(pv).reshape(-1, 96).sum(1)[:, None] * shape / shape.sum()).ravel()


def score(df: pd.DataFrame, rival: str, candidate: str) -> dict:
    """Resample whole matched weeks. Keep all capacities, caps and common weather together."""
    keys = ["week", "profile", "allowance", "solar"]

    def arm(label):
        out = df[df.controller == label].set_index(keys).sort_index()
        if (
            not out.index.is_unique
            or out.empty
            or (out.status != "ok").any()
            or (out.windows <= 0).any()
            or out.inputs_sha256.isna().any()
            or (out.misses < 0).any()
            or (out.misses > out.windows).any()
            or out[
                [
                    "windows",
                    "misses",
                    "unmet_h",
                    "worst_lane_misses",
                    "end_deficit_h",
                    "controlled_breach_steps",
                ]
            ]
            .isna()
            .any()
            .any()
        ):
            raise ValueError("missing or invalid cells")
        return out

    a, b = arm(rival), arm(candidate)
    if not a[["inputs_sha256", "windows"]].equals(b[["inputs_sha256", "windows"]]):
        raise ValueError("unmatched worlds")
    totals = pd.DataFrame({"a": a.misses, "b": b.misses, "n": a.windows}).groupby(level=0).sum()
    av, bv, n = map(int, totals.sum())
    weeks = len(totals)
    draws = np.random.default_rng(20261224).integers(0, weeks, size=(10000, weeks))
    x, y, z = totals.to_numpy()[draws].sum(axis=1).T
    ci = np.percentile(100 * (x - y) / z, [2.5, 97.5]).tolist()
    diff = 100 * (av - bv) / n
    rel = 100 * (av - bv) / av if av else None
    fields = [k for k in a if k.startswith("lane_") and k.endswith("_misses")]

    def worst(frame):
        return int(frame[fields].sum().max() if fields else frame.worst_lane_misses.sum())

    checks = {
        "enough_events": av >= 20 and int((totals.a > 0).sum()) >= 6,
        "material": diff >= 2 and rel is not None and rel >= 20,
        "paired_interval": ci[0] > 0,
        "no_controlled_breach": int(b.controlled_breach_steps.sum()) == 0,
        "worst_lane": worst(b) <= worst(a),
        "volume": b.unmet_h.sum() <= a.unmet_h.sum() + 1.0e-8,
        "terminal": bool((b.end_deficit_h <= 1.0e-8).all()),
    }
    leave = [100 * (av - bv - r.a + r.b) / (n - r.n) for r in totals.itertuples() if n > r.n]
    return dict(
        rival=rival,
        candidate=candidate,
        windows=n,
        misses=[av, bv],
        worst_lane=[worst(a), worst(b)],
        terminal_failures=[int((f.end_deficit_h > 1e-8).sum()) for f in (a, b)],
        diff_pp=diff,
        relative_pct=rel,
        ci_pp=ci,
        leave_one_week_out_pp=leave,
        checks={k: bool(v) for k, v in checks.items()},
        passed=all(checks.values()),
    )


@dataclass
class World:
    """Exogenous inputs. No policy can read this object directly."""

    index: pd.DatetimeIndex
    p: np.ndarray
    q: np.ndarray
    pv: np.ndarray
    temp: np.ndarray
    grid: np.ndarray
    price: np.ndarray
    cfg: dict
    params: Any
    criterion: Any
    seed: int


def make_week(year: int, week: int) -> World:
    if year not in (2024, 2025) or not 1 <= week <= 13:
        raise ValueError("expected one of 13 summer weeks")
    start = pd.Timestamp(year, 4, 1) + pd.Timedelta(days=7 * (week - 1))
    config = service_config()
    spec = {
        "name": "water_service",
        "days": {"start": str(start.date()), "end": str((start + pd.Timedelta(days=7)).date())},
        "seed": config["seed"] + (year - 2024) * 100 + week,
        "events": {
            "overrides": {
                "outage_profile": config["outage_profile"],
                "disable": ["comms", "meter", "timeouts"],
            }
        },
        "overrides": dict(TIERS[-1].overrides),
        "bess_kwh": 0,
    }
    run = ScenarioRun(spec, external_control=True, hide_future_outages=True)
    if len(run.pump_ids) != 4 or run.ev_ids or run.circuit_ids or run.plant.bess:
        raise ValueError("study requires pumps only")

    def fixed(frame):
        return frame.drop(columns=run.pump_ids).sum(axis=1).to_numpy()

    return World(
        run.index,
        fixed(run.loads.p_kw),
        fixed(run.loads.q_kvar),
        run.pv.to_numpy(),
        run.ambient.to_numpy(),
        run.supply.to_numpy(),
        tod_price(run.index, run.cfg).to_numpy(),
        run.cfg,
        run.params,
        run.criterion,
        spec["seed"],
    )


def issued_load(world: World, model=None, previous_day=None) -> np.ndarray:
    """Gross kW issued daily, with no observations from the target day or later."""
    previous = world.p.copy()
    previous[~world.grid] = np.nan
    load = np.full(len(previous), world.params.rated_kva * 0.75)
    if previous_day is not None:
        load[:96] = previous_day
    for i in range(96, len(previous), 96):
        prior = previous[i - 96 : i]
        load[i : i + 96] = np.where(np.isfinite(prior), prior, load[i - 96 : i])
    if model is not None:
        for i in range(0, len(load), 96):
            fc = model.predict(world.index[i], 96)
            if np.any(fc.at(0.5)):
                load[i : i + 96] = fc.at(0.5)
    if not np.isfinite(load).all():
        raise ValueError("nonfinite load forecast")
    return load


def digest_world(w: World, pv: np.ndarray, profile: str, limit: float | None, water: dict) -> str:
    h = hashlib.sha256(
        json.dumps([w.cfg, w.seed, water, profile, limit], sort_keys=True, default=str).encode()
    )
    for v in (w.index.asi8, w.p, w.q, pv, w.temp, w.grid, w.price):
        h.update(np.ascontiguousarray(v).tobytes())
    return h.hexdigest()


def forecast_space(
    w: World, pv: np.ndarray, load: np.ndarray, cap: float, pump: float, reactive: float
) -> list[int]:
    """Daily issue. Yesterday's observed solar and reactive load, zero PV on cold start."""
    prev_q = np.full(len(pv), 0.35 * w.params.rated_kva)
    prev_pv = np.zeros(len(pv))
    prev_q[96:] = np.where(w.grid[:-96], w.q[:-96], prev_q[96:])
    prev_pv[96:] = np.where(w.grid[:-96], pv[:-96], 0.0)
    room = np.zeros(len(pv), dtype=int)
    for count in range(1, 5):
        room += np.hypot(load - prev_pv + count * pump, prev_q + count * reactive) <= cap
    return room.tolist()


def replay(
    w: World,
    week: int,
    profile: str,
    ratio: float | None,
    solar: str,
    arm: str,
    water: dict,
    load_fc: np.ndarray,
    *,
    trace=None,
    veto: frozenset[tuple[int, int]] = frozenset(),
) -> dict:
    """Fast no-battery specialisation. Only fixed loads + four identical binary pump starters."""
    from dtg.simulator.import_limit import energy_flows, select_pumps

    if solar not in ("actual", "zero", "smooth"):
        raise ValueError("unknown PV intervention")
    pv = w.pv if solar == "actual" else np.zeros_like(w.pv) if solar == "zero" else smooth_pv(w.pv)
    tank = WaterState(water["profiles"][profile], water)
    rating = w.params.rated_kva
    limit = rating * ratio if ratio is not None else float("inf")
    pump = float(value(w.cfg, "pumps.rating_kw"))
    reactive = pump * tan(acos(float(value(w.cfg, "pumps.pf"))))
    copper = float(value(w.cfg, f"thermal_profiles.{w.params.profile}.p_ll_rated_w")) / 1000
    hold = int(value(w.cfg, "dispatch.headroom_hold_steps"))
    target = min(limit, 0.9 * rating)
    future = forecast_space(w, pv, load_fc, target, pump, reactive) if arm.startswith("E") else []
    fingerprint = digest_world(w, pv, profile, ratio, water)
    if veto:
        fingerprint = hashlib.sha256((fingerprint + repr(sorted(veto))).encode()).hexdigest()
    thermal = steady_state(hypot(w.p[0] - pv[0], w.q[0]) if w.grid[0] else 0, w.temp[0], w.params)
    peak = loss = hot = cost = pump_cost = aligned = curtail = 0.0
    infeasible = violations = overload = blocked = 0
    flows = {}
    for t in range(len(w.index)):
        s = t % 96
        grid = bool(w.grid[t])
        temp = float(w.temp[t])
        active = float(w.p[t]) if grid else 0.0
        q = float(w.q[t]) if grid else 0.0
        production = float(pv[t]) if grid else 0.0
        curtail += 0.25 * (float(pv[t]) - production)
        base = active - production
        spare = sum(hypot(base + j * pump, q + j * reactive) <= target for j in range(1, 5))
        order = request_order(arm, s, tank, spare, future[t + 1 : t + 88 - s]) if grid else []
        requests = [(i, pump, reactive) for i in sorted(order) if (t, i) not in veto]
        # A feasible upper bound for every subset. When even this worst case is safe,
        # no bisection is needed. Otherwise use the simulator's exact hold check.
        highest = max(hypot(base, q), hypot(base + len(requests) * pump, q + len(requests) * reactive))
        safe = w.criterion.current_max_pu * rating
        if grid:
            ambient = np.array([temp])
            if not _hold_is_safe(
                thermal, min(highest + DEFAULT_TOL_KVA, safe), ambient, 0, hold, 15, w.params, w.criterion
            ):
                safe = float(
                    headroom(
                        thermal, ambient, w.params, w.criterion, 1, np.array([highest]), hold_steps=hold
                    )[0]
                )
        on, bad = select_pumps(base, q, requests, limit, safe)
        infeasible += int(bad)
        blocked += len(order) - len(on)
        start = tank.stock.copy() if trace is not None else None
        hours = [0.25 if i in on else 0.0 for i in range(4)]
        misses = tank.advance(s, hours)
        pumping = len(on) * pump
        net = base + pumping
        kva = hypot(net, q + len(on) * reactive)
        thermal = step(thermal, kva, temp, 15.0, w.params, 3.0)
        if on and (
            kva > safe + 1.0e-8
            or (net >= 0 and kva > limit + 1.0e-8)
            or thermal.hot_spot_c > w.criterion.hot_spot_max_c + 1.0e-8
            or thermal.top_oil_c > w.criterion.top_oil_max_c + 1.0e-8
        ):
            violations += 1
        peak = max(peak, kva)
        hot = max(hot, thermal.hot_spot_c)
        overload += int(kva > rating)
        loss += 0.25 * copper * (kva / rating) ** 2
        power = energy_flows(production, active + pumping)
        for k, v in power.items():
            flows[k + "h"] = flows.get(k + "h", 0.0) + 0.25 * v
        cost += 0.25 * power["import_kw"] * w.price[t]
        pump_cost += 0.25 * pumping * w.price[t]
        if 36 <= s < 64:
            aligned += 0.25 * pumping
        if trace is not None:
            trace.append(
                dict(
                    timestamp=w.index[t].isoformat(),
                    controller=arm,
                    week=week,
                    profile=profile,
                    allowance=ratio if ratio is not None else "unlimited",
                    solar=solar,
                    inputs_sha256=fingerprint,
                    grid=grid,
                    requested=order,
                    on=sorted(on),
                    vetoed=[i for i in order if (t, i) in veto],
                    fixed_infeasible=bad,
                    kva=kva,
                    hot_spot_c=thermal.hot_spot_c,
                    pv_kw=production,
                    base_kw=base,
                    stock_start=start,
                    stock_end=list(tank.stock),
                    short_h=misses,
                    due=[i for i in range(4) if s in tank.times[i]],
                )
            )
    summary = tank.summary()
    if (
        abs(
            4 * tank.initial
            + tank.pumped
            - tank.windows * tank.size
            + summary["unmet_h"]
            - tank.spill
            - sum(tank.stock)
        )
        > 1.0e-7
    ):
        raise ValueError("water balance failed")
    return dict(
        week=week,
        profile=profile,
        allowance=ratio if ratio is not None else "unlimited",
        solar=solar,
        controller=arm,
        inputs_sha256=fingerprint,
        status="ok",
        seed=w.seed,
        **summary,
        peak_kva=peak,
        max_hot_spot_c=hot,
        minutes_above_rating=15 * overload,
        fixed_infeasible_steps=infeasible,
        controlled_breach_steps=violations,
        blocked_requests=blocked,
        losses_kwh=loss,
        pump_cost_inr=float(pump_cost),
        tod_energy_cost_inr=float(cost),
        pump_clock_window_kwh=aligned,
        offline_pv_kwh=curtail,
        outage_min=int((~w.grid).sum()) * 15,
        **flows,
    )


def study_cells(
    w: World,
    week: int,
    water: dict,
    primary: tuple[str, str] | None,
    model_fc: np.ndarray | None,
    previous_day=None,
):
    """All actual-solar arms, then diagnostic counterfactuals for the locked pair."""
    from dtg.dispatch.registry import WATER_POLICIES

    lag = issued_load(w, previous_day=previous_day)
    for solar in ("actual", "zero", "smooth") if primary else ("actual",):
        for profile in water["profiles"]:
            for limit in water["allowances"]:
                for arm in WATER_POLICIES if solar == "actual" else primary:
                    if arm == "E_model" and model_fc is None:
                        continue
                    prediction = model_fc if arm == "E_model" else lag
                    yield replay(w, week, profile, limit, solar, arm, water, prediction)


def pick_arms(df: pd.DataFrame) -> tuple[str, str]:
    """Development grid only. Ascending service misses, pump bill and ID."""
    totals = df[df.solar == "actual"].groupby("controller")[["misses", "pump_cost_inr"]].sum()

    def pick(a, b):
        return min((a, b), key=lambda k: (*totals.loc[k].values, k))

    return pick("B", "C"), pick("D", "E")


def fit_ablation(training: list[World], observed: list[World]):
    """Train on development weeks only. Predictions slice history strictly before each origin."""
    from dtg.forecasting.neighbourhood_adapter import NeighbourhoodForecasterAdapter

    def frame(seq):
        return pd.concat([pd.DataFrame({"kw": np.where(w.grid, w.p, np.nan)}, index=w.index) for w in seq])

    learner = NeighbourhoodForecasterAdapter(value_col="kw", use_aci=False, threads=1)
    learner.fit(frame(training))
    if learner._model is None:
        raise ValueError("insufficient development history for model ablation")
    adapter = NeighbourhoodForecasterAdapter(value_col="kw", model=learner._model, use_aci=False)
    adapter.fit(frame(observed))
    return adapter


def summary_md(df: pd.DataFrame, reports: dict, split: str, arms: tuple[str, str]) -> str:
    r, c = arms
    lines = [
        "# Water delivery at collection deadlines",
        "",
        f"**{split}** · synthetic loads, tanks, interruptions and limits on Lucknow reanalysis. "
        f"{len(df)} policy-weeks. Primary comparison {c} versus {r}. No battery or EV yard.",
        "",
        "## Actual solar input",
        "",
        "| Arm | Misses / windows | Unmet flow h | End debt h | Mean peak kVA | Mean copper loss kWh |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, g in df[df.solar == "actual"].groupby("controller"):
        lines.append(
            f"| {name} | {g.misses.sum()} / {g.windows.sum()} | {g.unmet_h.sum():.2f} | "
            f"{g.end_deficit_h.sum():.2f} | {g.peak_kva.mean():.2f} | {g.losses_kwh.mean():.2f} |"
        )
    lines += [
        "",
        "A = incumbent, B = timer, C = local tank rule, D = meter, E = persistence, "
        "E_model = evaluation-only load-model ablation (causal fallback at cold start).",
        "",
        "## Matched comparison",
        "",
        "Positive differences favour the candidate. "
        "95% percentile intervals resample weeks, retaining both profiles and all caps.",
        "",
    ]
    for key, s in reports.items():
        lo, hi = s["ci_pp"]
        fail = ", ".join(k for k, v in s["checks"].items() if not v)
        lines.append(
            f"- {key} · {s['candidate']} versus {s['rival']} · {s['diff_pp']:+.3f} pp "
            f"[{lo:+.3f}, {hi:+.3f}] · " + (f"failed {fail}" if fail else "all service checks passed")
        )
    lines += [
        "",
        "## Interpretation",
        "",
        "Each case has 56 lane deadlines over seven days. Volumes use equivalent pump-hours. "
        "End debt is measured against two hours per tank. Peaks include infeasible fixed loads. "
        "No controller is permitted to shed a home. Full details are in pairs.csv and scores.json.",
        "",
        "The same weather weeks recur across arms and stress settings. These are internal "
        "simulations, not independent field trials. A service pass alone does not establish a "
        "renewable mechanism or an economic return. See docs/benchmarks/water-service-v1.md.",
        "",
    ]
    return "\n".join(lines)


def solar_contrast(df: pd.DataFrame, rival: str, candidate: str) -> dict:
    """Matched difference of advantages, in percentage points. Pair across PV regimes by design."""
    d = df[df.controller.isin([rival, candidate]) & df.solar.isin(["actual", "smooth"])]
    by = ["week", "profile", "allowance"]
    m = d.pivot(index=by, columns=["solar", "controller"], values="misses")
    counts = d.groupby(by).windows
    if m.shape[1] != 4 or m.isna().any().any() or (counts.nunique() != 1).any():
        raise ValueError("unmatched solar contrast")
    change = m["actual", rival] - m["actual", candidate] - m["smooth", rival] + m["smooth", candidate]
    groups = pd.DataFrame({"change": change, "windows": counts.first()}).groupby(level=0).sum()
    draws = np.random.default_rng(20261224).integers(0, len(groups), size=(10000, len(groups)))
    deltas, windows = groups.to_numpy()[draws].sum(axis=1).T
    ci = np.percentile(100 * deltas / windows, [2.5, 97.5]).tolist()
    return dict(
        actual_minus_smooth_pp=float(100 * groups.change.sum() / groups.windows.sum()),
        ci_pp=ci,
        interval_above_zero=bool(ci[0] > 0),
    )
