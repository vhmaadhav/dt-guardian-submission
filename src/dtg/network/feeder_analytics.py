"""DISCOM-facing feeder-stress analytics proxy (lumped radial, NOT OpenDSS).

Provides per-DT and feeder-aggregate analytics tailored to Challenge 03 Goal 4 and Idea #5:
- Loading-band segmentation aligned to ``results/economics.md`` (``<0.80`` below watchlist,
  ``0.80–0.90`` approaching, ``>0.90`` bridge — press-reported CEA bands, scenario labels only).
- Technical-loss accounting reusing :func:`dtg.experiments.metrics.losses` verbatim for DT copper
  load loss, plus an explicitly labelled **lumped radial proxy** for LV feeder line loss using
  :class:`dtg.simulator.network.VoltageModel`.
- Voltage-violation minutes using :class:`dtg.simulator.network.VoltageModel` limits (configurable
  IS/CEA-style band, default ``0.94–1.06 pu`` from config).
- Static vs managed hosting headroom at a conservative ``0.90 pu`` watchlist proxy — explicitly
  labelled **planning proxy, not OpenDSS hosting capacity**.
- Typed Event Frames validated against :data:`dtg.data_quality.EVENT_FRAME_TAXONOMY`.
- Hardware-vs-analytics deployment tier recommendations.
- Honest ``co2_avoided_kg``: ``None`` unless a sourced grid emission-factor leaf exists in
  ``config/assumptions.yaml`` (no hardcoded unsourced factor).

All calculations are pure, offline, deterministic, and depend only on stdlib + numpy/pandas +
existing ``dtg`` modules. Never silently alter simulator physics.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from dtg.config import value
from dtg.data_quality import EVENT_FRAME_TAXONOMY
from dtg.experiments.metrics import STEP_H, STEP_MIN
from dtg.experiments.metrics import losses as dt_copper_losses
from dtg.simulator.network import FEEDERS, VoltageModel
from dtg.simulator.run import RunResult
from dtg.thermal.model import ThermalCriterion

EPS = 1e-9
WATCHLIST_LOW_PU = 0.80
WATCHLIST_HIGH_PU = 0.90

SEGMENT_BELOW = "below_watchlist"
SEGMENT_APPROACHING = "approaching"
SEGMENT_BRIDGE = "bridge"

TIER_0_LABEL = "Tier 0 — analytics only (do not deploy hardware)"
TIER_1_LABEL = "Tier 1 — Lean Core (pumps + SMS DR)"
TIER_12_LABEL = "Tier 1/2 — Bridge + plan augmentation"

LV_LOSS_METHOD = "lumped_radial_proxy_balanced_3feeder (not OpenDSS)"
HOSTING_METHOD = "planning_proxy_0p90pu_watchlist (not OpenDSS)"
CO2_MISSING_REASON = (
    "no sourced grid CO2 emission-factor leaf in config/assumptions.yaml; left None rather than hardcoded"
)

_SEGMENT_RANK = {
    SEGMENT_BELOW: 0,
    SEGMENT_APPROACHING: 1,
    SEGMENT_BRIDGE: 2,
}

_REQUIRED_EVENT_FRAME_CODES = (
    "OVER_TEMP_RISK",
    "VOLTAGE_VIOLATION",
    "REVERSE_FLOW",
    "INSUFFICIENT_FLEX",
)
for _code in _REQUIRED_EVENT_FRAME_CODES:
    if _code not in EVENT_FRAME_TAXONOMY:
        raise RuntimeError(f"missing expected Event Frame code {_code!r} in EVENT_FRAME_TAXONOMY")


@dataclass(frozen=True)
class EventFrameRecord:
    """One typed Event Frame emitted for a DT run, validated against ``EVENT_FRAME_TAXONOMY``."""

    code: str
    template: str
    severity: str
    count: int
    detail: str


@dataclass(frozen=True)
class DTFeederRow:
    """Per-DT feeder-stress analytics row for one completed run or synthetic trace."""

    dt_id: str
    scenario: str
    controller: str
    segment: str
    recommended_tier: str
    rating_kva: float
    peak_kva: float
    peak_pu: float
    max_hot_spot_c: float
    dt_copper_loss_kwh: float
    dt_copper_loss_reason: str
    lv_line_loss_proxy_kwh: float
    total_loss_proxy_kwh: float
    lv_loss_method: str
    voltage_violation_min: float
    v_min_pu: float
    v_max_pu: float
    v_band_min_pu: float
    v_band_max_pu: float
    reverse_flow_steps: int
    insufficient_flex_count: int
    static_hosting_headroom_kw: float
    managed_hosting_headroom_kw: float
    hosting_headroom_uplift_kw: float
    hosting_method: str
    event_frames: tuple[EventFrameRecord, ...]
    event_frame_codes: tuple[str, ...]
    co2_avoided_kg: float | None
    co2_reason: str
    n_steps: int
    duration_h: float
    synthetic: bool = True


@dataclass(frozen=True)
class FeederSummary:
    """Aggregate feeder-level metrics across multiple DTs and ranked reinforcement triage."""

    n_dts: int
    segment_counts: dict[str, int]
    total_dt_copper_loss_kwh: float
    total_lv_line_loss_proxy_kwh: float
    total_loss_proxy_kwh: float
    total_voltage_violation_min: float
    total_static_hosting_headroom_kw: float
    total_managed_hosting_headroom_kw: float
    hosting_headroom_uplift_kw: float
    dt_copper_loss_saving_kwh: float | None
    lv_line_loss_proxy_saving_kwh: float | None
    total_loss_saving_kwh: float | None
    voltage_violation_delta_min: float | None
    voltage_violation_reduction_min: float | None
    triage_order: tuple[str, ...]
    co2_avoided_kg: float | None
    co2_reason: str
    lv_loss_method: str = LV_LOSS_METHOD
    hosting_method: str = HOSTING_METHOD


def classify_segment(peak_pu: float) -> str:
    """Classify DT loading segment consistent with ``results/economics.md``.

    Boundaries are inclusive on the ``approaching`` band because the reported rule is ``> 90 %``:
    - ``peak_pu < 0.80`` -> ``"below_watchlist"``
    - ``0.80 <= peak_pu <= 0.90`` -> ``"approaching"``
    - ``peak_pu > 0.90`` -> ``"bridge"``
    """
    if not math.isfinite(peak_pu):
        raise ValueError(f"peak_pu must be finite, got {peak_pu!r}")
    if peak_pu < WATCHLIST_LOW_PU - 0.0:
        return SEGMENT_BELOW
    if peak_pu <= WATCHLIST_HIGH_PU + 0.0:
        return SEGMENT_APPROACHING
    return SEGMENT_BRIDGE


def recommend_tier(segment: str) -> str:
    """Map loading segment to the recommended hardware/analytics deployment tier."""
    if segment == SEGMENT_BELOW:
        return TIER_0_LABEL
    if segment == SEGMENT_APPROACHING:
        return TIER_1_LABEL
    if segment == SEGMENT_BRIDGE:
        return TIER_12_LABEL
    raise ValueError(f"unknown segment {segment!r}")


def lookup_grid_co2_factor(cfg: dict[str, Any]) -> tuple[float | None, str]:
    """Return a sourced grid emission factor (kg CO2/kWh) from ``cfg``, or ``(None, reason)``.

    Only reads explicit config leaves if present; never fabricates or hardcodes a factor.
    """
    candidate_paths = (
        "emissions.grid_ef_kg_per_kwh",
        "grid.co2_kg_per_kwh",
        "environment.grid_ef_kg_per_kwh",
    )
    for path in candidate_paths:
        node: Any = cfg
        found = True
        for part in path.split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                found = False
                break
        if found:
            if isinstance(node, dict) and "value" in node:
                tier = str(node.get("tier", "none"))
                src = str(node.get("source", ""))
                val = node["value"]
                if val is not None and tier != "none" and src:
                    return float(val), f"sourced from {path} (tier {tier})"
                return None, f"{path} is present but unsourced (tier={tier!r}); refusing to compute CO2"
    return None, CO2_MISSING_REASON


def _as_1d_float(values: Sequence[float] | np.ndarray | pd.Series, name: str) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    if arr.ndim != 1:
        raise ValueError(f"{name} must be 1-D, got shape {arr.shape}")
    return arr


def _hosting_headroom_kw(rating_kva: float, peak_kva: float, pf: float) -> float:
    """Conservative 0.90 pu watchlist planning proxy (NOT OpenDSS hosting capacity)."""
    return float(max(0.0, rating_kva * WATCHLIST_HIGH_PU - peak_kva) * pf)


def lv_line_loss_proxy_kw(
    p_kw: np.ndarray,
    q_kvar: np.ndarray,
    vmodel: VoltageModel,
    *,
    feeders: Sequence[str] = FEEDERS,
) -> np.ndarray:
    """Balanced lumped radial LV line loss proxy (kW) reusing ``VoltageModel`` impedances.

    Formula for total three-phase power ``(P, Q)`` in kW/kvar shared evenly across ``N`` feeders
    with lumped resistances ``R_f = r_ohm_per_km * feeder_length_km_f`` (ohm) and line-to-line
    voltage ``V_ll`` (V):

        P_loss_kW = sum_{f}( R_f * ((P/N)^2 + (Q/N)^2) / kappa ),   kappa = V_ll^2 / 1000.

    Units check: ``ohm * kVA^2 / (V^2 / 1000) = ohm * (1e6 VA^2) / V^2 / 1e3 = kW``.
    This is a **lumped radial proxy**, not a power-flow / OpenDSS loss calculation.
    """
    n = len(feeders)
    if n == 0:
        raise ValueError("feeders must be non-empty")
    r_eff = sum(float(vmodel.r_ohm[f]) for f in feeders) / float(n * n)
    s2 = np.square(p_kw) + np.square(q_kvar)
    return (r_eff / float(vmodel.kappa)) * s2


def _build_event_frame(code: str, count: int, detail: str) -> EventFrameRecord:
    spec = EVENT_FRAME_TAXONOMY[code]
    return EventFrameRecord(
        code=code,
        template=str(spec["template"]),
        severity=str(spec["severity"]),
        count=int(count),
        detail=detail,
    )


def compute_dt_row_from_arrays(
    *,
    dt_id: str,
    p_kw: Sequence[float] | np.ndarray | pd.Series,
    q_kvar: Sequence[float] | np.ndarray | pd.Series,
    kva_pu: Sequence[float] | np.ndarray | pd.Series,
    ambient_c: Sequence[float] | np.ndarray | pd.Series,
    hot_spot_c: Sequence[float] | np.ndarray | pd.Series,
    cfg: dict[str, Any],
    scenario: str = "custom",
    controller: str = "unknown",
    step_h: float = STEP_H,
    step_min: float = STEP_MIN,
    v_min_limit: float | None = None,
    v_max_limit: float | None = None,
    v_proxy_min_pu: Sequence[float] | np.ndarray | pd.Series | None = None,
    v_proxy_max_pu: Sequence[float] | np.ndarray | pd.Series | None = None,
    pf: float | None = None,
    baseline_peak_kva: float | None = None,
    insufficient_flex_count: int = 0,
    over_temp_c: float | None = None,
    dt_copper_loss_kwh: float | None = None,
    dt_copper_loss_reason: str | None = None,
    synthetic: bool = True,
) -> DTFeederRow:
    """Compute a :class:`DTFeederRow` from 1-D arrays and resolved config ``cfg``.

    Reuses :meth:`VoltageModel.from_config` verbatim and matches :func:`dtg.experiments.metrics.losses`
    for DT copper loss when ``dt_copper_loss_kwh`` is not already supplied by the caller.
    """
    p = _as_1d_float(p_kw, "p_kw")
    q = _as_1d_float(q_kvar, "q_kvar")
    k_pu = _as_1d_float(kva_pu, "kva_pu")
    amb = _as_1d_float(ambient_c, "ambient_c")
    hs = _as_1d_float(hot_spot_c, "hot_spot_c")

    n = len(p)
    if not (len(q) == n and len(k_pu) == n and len(amb) == n and len(hs) == n):
        raise ValueError(
            f"array lengths must match: p_kw={n}, q_kvar={len(q)}, kva_pu={len(k_pu)}, "
            f"ambient_c={len(amb)}, hot_spot_c={len(hs)}"
        )
    if n == 0:
        raise ValueError("cannot compute feeder analytics on empty arrays")

    rating_kva = float(value(cfg, "transformer.rating_kva"))
    pf_val = float(value(cfg, "dispatch.pf_default")) if pf is None else float(pf)
    vmodel = VoltageModel.from_config(cfg)
    vmin_lim = float(vmodel.v_min if v_min_limit is None else v_min_limit)
    vmax_lim = float(vmodel.v_max if v_max_limit is None else v_max_limit)
    if vmin_lim >= vmax_lim:
        raise ValueError(f"v_min_limit ({vmin_lim}) must be < v_max_limit ({vmax_lim})")

    crit = ThermalCriterion.from_config(cfg, "normal")
    hs_limit = float(crit.hot_spot_max_c if over_temp_c is None else over_temp_c)

    # Peak loading & segment
    finite_k = k_pu[np.isfinite(k_pu)]
    if finite_k.size == 0:
        raise ValueError("kva_pu contains no finite values")
    peak_pu = float(np.max(finite_k))
    peak_kva = peak_pu * rating_kva
    max_hot_spot_c = float(np.nanmax(hs)) if np.isfinite(hs).any() else float("nan")
    segment = classify_segment(peak_pu)
    tier = recommend_tier(segment)

    # DT copper loss (matches metrics.losses() verbatim when not passed in)
    if dt_copper_loss_kwh is not None:
        copper_kwh = float(dt_copper_loss_kwh)
        copper_reason = dt_copper_loss_reason or "supplied_from_metrics_losses"
    else:
        profile = str(value(cfg, "transformer.thermal_profile"))
        leaves = cfg.get("thermal_profiles", {}).get(profile, {})
        if "p_ll_rated_w" not in leaves:
            copper_kwh = float("nan")
            copper_reason = f"thermal profile {profile!r} has no p_ll_rated_w"
        elif not np.isfinite(k_pu).all():
            copper_kwh = float("nan")
            copper_reason = "dt_kva_pu contains non-finite values"
        else:
            p_ll_kw = float(value(cfg, f"thermal_profiles.{profile}.p_ll_rated_w")) / 1000.0
            copper_kwh = float(p_ll_kw * np.sum(k_pu * k_pu) * step_h)
            copper_reason = "available"

    # LV feeder line loss proxy (lumped radial, NOT OpenDSS)
    p_clean = np.where(np.isfinite(p), p, 0.0)
    q_clean = np.where(np.isfinite(q), q, 0.0)
    lv_loss_kw = lv_line_loss_proxy_kw(p_clean, q_clean, vmodel)
    lv_loss_kwh = float(np.sum(lv_loss_kw) * step_h)
    total_loss_kwh = float(copper_kwh + lv_loss_kwh) if math.isfinite(copper_kwh) else float(lv_loss_kwh)

    # Voltage proxy min/max & violation minutes
    if v_proxy_min_pu is not None and v_proxy_max_pu is not None:
        v_lo = _as_1d_float(v_proxy_min_pu, "v_proxy_min_pu")
        v_hi = _as_1d_float(v_proxy_max_pu, "v_proxy_max_pu")
        if len(v_lo) != n or len(v_hi) != n:
            raise ValueError("v_proxy_min_pu / v_proxy_max_pu lengths must match p_kw")
    else:
        n_feeders = float(len(FEEDERS))
        p_f = p / n_feeders
        q_f = q / n_feeders
        per_feeder = np.vstack(
            [
                np.array(
                    [vmodel.voltage_pu(f, float(pi), float(qi)) for pi, qi in zip(p_f, q_f, strict=True)]
                )
                for f in FEEDERS
            ]
        )
        v_lo = np.nanmin(per_feeder, axis=0)
        v_hi = np.nanmax(per_feeder, axis=0)

    low_viol = np.isfinite(v_lo) & (v_lo < vmin_lim - EPS)
    high_viol = np.isfinite(v_hi) & (v_hi > vmax_lim + EPS)
    viol_mask = low_viol | high_viol
    voltage_violation_min = float(np.sum(viol_mask) * step_min)
    v_min_pu = float(np.nanmin(v_lo)) if np.isfinite(v_lo).any() else float("nan")
    v_max_pu = float(np.nanmax(v_hi)) if np.isfinite(v_hi).any() else float("nan")

    # Hosting headroom planning proxy (conservative 0.90 pu watchlist, NOT OpenDSS)
    managed_headroom_kw = _hosting_headroom_kw(rating_kva, peak_kva, pf_val)
    static_ref_kva = peak_kva if baseline_peak_kva is None else float(baseline_peak_kva)
    static_headroom_kw = _hosting_headroom_kw(rating_kva, static_ref_kva, pf_val)
    hosting_uplift_kw = managed_headroom_kw - static_headroom_kw

    # Typed Event Frames (from src/dtg/data_quality.py EVENT_FRAME_TAXONOMY)
    frames: list[EventFrameRecord] = []
    over_temp_steps = int(np.sum(np.isfinite(hs) & (hs > hs_limit + EPS)))
    if over_temp_steps > 0:
        frames.append(
            _build_event_frame(
                "OVER_TEMP_RISK",
                over_temp_steps,
                f"max_hot_spot_c={max_hot_spot_c:.1f} C > {hs_limit:.1f} C ({over_temp_steps} steps)",
            )
        )
    viol_steps = int(np.sum(viol_mask))
    if viol_steps > 0:
        frames.append(
            _build_event_frame(
                "VOLTAGE_VIOLATION",
                viol_steps,
                f"v_pu outside [{vmin_lim:.2f}, {vmax_lim:.2f}] for {voltage_violation_min:.0f} min "
                f"(min={v_min_pu:.4f}, max={v_max_pu:.4f})",
            )
        )
    reverse_steps = int(np.sum(np.isfinite(p) & (p < -EPS)))
    if reverse_steps > 0:
        min_p = float(np.nanmin(p))
        frames.append(
            _build_event_frame(
                "REVERSE_FLOW",
                reverse_steps,
                f"net export on {reverse_steps} steps (most negative={min_p:.2f} kW)",
            )
        )
    if insufficient_flex_count > 0:
        frames.append(
            _build_event_frame(
                "INSUFFICIENT_FLEX",
                insufficient_flex_count,
                f"{insufficient_flex_count} INSUFFICIENT_FLEX escalation event(s)",
            )
        )

    # CO2 honesty gate: only compute when config carries a sourced emission factor leaf.
    co2_factor, co2_reason = lookup_grid_co2_factor(cfg)
    co2_avoided_kg: float | None = None
    if co2_factor is not None:
        # Leave None per-row without a paired baseline energy delta; caller sets delta-based CO2.
        co2_reason = f"{co2_reason}; compute avoided CO2 from paired loss delta in aggregate_feeder"

    return DTFeederRow(
        dt_id=dt_id,
        scenario=scenario,
        controller=controller,
        segment=segment,
        recommended_tier=tier,
        rating_kva=rating_kva,
        peak_kva=peak_kva,
        peak_pu=peak_pu,
        max_hot_spot_c=max_hot_spot_c,
        dt_copper_loss_kwh=copper_kwh,
        dt_copper_loss_reason=copper_reason,
        lv_line_loss_proxy_kwh=lv_loss_kwh,
        total_loss_proxy_kwh=total_loss_kwh,
        lv_loss_method=LV_LOSS_METHOD,
        voltage_violation_min=voltage_violation_min,
        v_min_pu=v_min_pu,
        v_max_pu=v_max_pu,
        v_band_min_pu=vmin_lim,
        v_band_max_pu=vmax_lim,
        reverse_flow_steps=reverse_steps,
        insufficient_flex_count=int(insufficient_flex_count),
        static_hosting_headroom_kw=static_headroom_kw,
        managed_hosting_headroom_kw=managed_headroom_kw,
        hosting_headroom_uplift_kw=hosting_uplift_kw,
        hosting_method=HOSTING_METHOD,
        event_frames=tuple(frames),
        event_frame_codes=tuple(f.code for f in frames),
        co2_avoided_kg=co2_avoided_kg,
        co2_reason=co2_reason,
        n_steps=n,
        duration_h=float(n * step_h),
        synthetic=synthetic,
    )


def compute_dt_row_from_run(
    run: RunResult,
    *,
    dt_id: str | None = None,
    scenario: str | None = None,
    controller: str | None = None,
    baseline_peak_kva: float | None = None,
    v_min_limit: float | None = None,
    v_max_limit: float | None = None,
    pf: float | None = None,
    over_temp_c: float | None = None,
) -> DTFeederRow:
    """Build a :class:`DTFeederRow` from a completed :class:`dtg.simulator.run.RunResult`.

    Calls :func:`dtg.experiments.metrics.losses` verbatim so DT copper loss matches repo metrics.
    """
    ts = run.timeseries
    cfg = run.manifest["resolved_config"]
    loss_info = dt_copper_losses(run)
    insufficient_flex = sum(
        1 for e in run.events if e.type == "ESCALATION" and e.payload.get("code") == "INSUFFICIENT_FLEX"
    )
    use_proxy_cols = (
        "v_proxy_min_pu" in ts.columns
        and "v_proxy_max_pu" in ts.columns
        and ts["v_proxy_min_pu"].notna().any()
        and ts["v_proxy_max_pu"].notna().any()
    )
    scen_name = scenario or str(run.manifest.get("scenario", "unknown"))
    ctrl_name = controller or str(run.manifest.get("controller", "unknown"))
    resolved_dt_id = dt_id or str(value(cfg, "transformer.id"))

    return compute_dt_row_from_arrays(
        dt_id=resolved_dt_id,
        scenario=scen_name,
        controller=ctrl_name,
        p_kw=ts["dt_p_kw"].to_numpy(dtype=float),
        q_kvar=ts["dt_q_kvar"].to_numpy(dtype=float),
        kva_pu=ts["dt_kva_pu"].to_numpy(dtype=float),
        ambient_c=ts["ambient_c"].to_numpy(dtype=float),
        hot_spot_c=ts["hot_spot_c"].to_numpy(dtype=float),
        cfg=cfg,
        v_min_limit=v_min_limit,
        v_max_limit=v_max_limit,
        v_proxy_min_pu=ts["v_proxy_min_pu"].to_numpy(dtype=float) if use_proxy_cols else None,
        v_proxy_max_pu=ts["v_proxy_max_pu"].to_numpy(dtype=float) if use_proxy_cols else None,
        pf=pf,
        baseline_peak_kva=baseline_peak_kva,
        insufficient_flex_count=insufficient_flex,
        over_temp_c=over_temp_c,
        dt_copper_loss_kwh=float(loss_info["losses_kwh"]),
        dt_copper_loss_reason=str(loss_info["losses_reason"]),
        synthetic=True,
    )


def _triage_sort_key(row: DTFeederRow) -> tuple[int, float, float, float, int, str]:
    """Worst-DT-first reinforcement-triage ordering.

    Priority:
    1. Segment severity (``bridge`` > ``approaching`` > ``below_watchlist``)
    2. Voltage-violation minutes (descending)
    3. Peak loading ``peak_pu`` (descending)
    4. Peak hot-spot temperature ``max_hot_spot_c`` (descending)
    5. ``INSUFFICIENT_FLEX`` count (descending)
    6. ``dt_id`` (ascending tie-breaker for determinism)
    """
    hs = row.max_hot_spot_c if math.isfinite(row.max_hot_spot_c) else -1e9
    return (
        -_SEGMENT_RANK[row.segment],
        -row.voltage_violation_min,
        -row.peak_pu,
        -hs,
        -row.insufficient_flex_count,
        row.dt_id,
    )


def _finite_sum(values: Sequence[float]) -> float:
    finite = [v for v in values if math.isfinite(v)]
    return float(sum(finite)) if finite else float("nan")


def aggregate_feeder(
    rows: list[DTFeederRow],
    *,
    baseline_rows: list[DTFeederRow] | None = None,
    co2_factor_kg_per_kwh: float | None = None,
) -> FeederSummary:
    """Aggregate per-DT rows into feeder-wide losses, violations, hosting uplift, and triage order.

    When ``baseline_rows`` is supplied (paired by ``dt_id`` or matching count), loss savings and
    violation-minute deltas are computed as ``baseline - managed`` (positive = saving/reduction)
    and ``violation_delta = managed - baseline`` (negative = fewer violation minutes).
    Without ``baseline_rows``, loss/violation deltas stay ``None`` to avoid inventing baselines.
    """
    if not rows:
        raise ValueError("rows must be non-empty")

    segment_counts = {
        SEGMENT_BELOW: sum(1 for r in rows if r.segment == SEGMENT_BELOW),
        SEGMENT_APPROACHING: sum(1 for r in rows if r.segment == SEGMENT_APPROACHING),
        SEGMENT_BRIDGE: sum(1 for r in rows if r.segment == SEGMENT_BRIDGE),
    }

    total_copper = _finite_sum([r.dt_copper_loss_kwh for r in rows])
    total_lv = _finite_sum([r.lv_line_loss_proxy_kwh for r in rows])
    total_loss = _finite_sum([r.total_loss_proxy_kwh for r in rows])
    total_viol = float(sum(r.voltage_violation_min for r in rows))
    total_static_hc = float(sum(r.static_hosting_headroom_kw for r in rows))
    total_managed_hc = float(sum(r.managed_hosting_headroom_kw for r in rows))
    hc_uplift = total_managed_hc - total_static_hc

    copper_saving: float | None = None
    lv_saving: float | None = None
    total_saving: float | None = None
    viol_delta: float | None = None
    viol_reduction: float | None = None
    if baseline_rows is not None:
        if len(baseline_rows) != len(rows):
            raise ValueError(f"baseline_rows length ({len(baseline_rows)}) must match rows ({len(rows)})")
        base_copper = _finite_sum([r.dt_copper_loss_kwh for r in baseline_rows])
        base_lv = _finite_sum([r.lv_line_loss_proxy_kwh for r in baseline_rows])
        base_loss = _finite_sum([r.total_loss_proxy_kwh for r in baseline_rows])
        base_viol = float(sum(r.voltage_violation_min for r in baseline_rows))
        if math.isfinite(base_copper) and math.isfinite(total_copper):
            copper_saving = base_copper - total_copper
        lv_saving = base_lv - total_lv
        total_saving = base_loss - total_loss
        viol_delta = total_viol - base_viol
        viol_reduction = base_viol - total_viol

    triage_order = tuple(r.dt_id for r in sorted(rows, key=_triage_sort_key))

    co2_avoided: float | None = None
    if co2_factor_kg_per_kwh is not None and total_saving is not None:
        co2_avoided = float(total_saving * co2_factor_kg_per_kwh)
        co2_reason = "computed from supplied sourced grid emission factor and total_loss_saving_kwh"
    else:
        co2_reason = CO2_MISSING_REASON

    return FeederSummary(
        n_dts=len(rows),
        segment_counts=segment_counts,
        total_dt_copper_loss_kwh=total_copper,
        total_lv_line_loss_proxy_kwh=total_lv,
        total_loss_proxy_kwh=total_loss,
        total_voltage_violation_min=total_viol,
        total_static_hosting_headroom_kw=total_static_hc,
        total_managed_hosting_headroom_kw=total_managed_hc,
        hosting_headroom_uplift_kw=hc_uplift,
        dt_copper_loss_saving_kwh=copper_saving,
        lv_line_loss_proxy_saving_kwh=lv_saving,
        total_loss_saving_kwh=total_saving,
        voltage_violation_delta_min=viol_delta,
        voltage_violation_reduction_min=viol_reduction,
        triage_order=triage_order,
        co2_avoided_kg=co2_avoided,
        co2_reason=co2_reason,
    )
