"""Static, offline DISCOM replay dashboard built from one simulator run directory.

``build_dashboard(run_dir, compare_dir=None)`` returns one self-contained HTML page: inline CSS, inline SVG
charts drawn here, and a small vanilla-JS replay cursor. The page makes no network requests and references
no external asset. Every number it shows is read from the run files (``timeseries.csv``, ``events.jsonl``,
``summary.json``, ``manifest.json``, ``curtailment_by_load.csv``); nothing is hard-coded. The output is
deterministic: the same inputs give the same bytes (there is no generation timestamp).

CLI::

    python -m dtg.dashboard.build <run_dir> [--compare <baseline_run_dir>] -o dashboard.html
"""

from __future__ import annotations

import argparse
import html
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from dtg.config import value
from dtg.dashboard.assets import CSS, JS, PAGE
from dtg.experiments.metrics import METRICS, fairness_from_circuits

TZ = "Asia/Kolkata"
STEP = pd.Timedelta("15min")

# Chart geometry (SVG user units; the SVG scales to the panel width).
W, L_PAD, R_PAD, T_PAD, B_PAD = 960, 58, 112, 12, 34

# Display colours (presentation only, never data).
C = {
    "kva": "#1f4e79",
    "base": "#c0504d",
    "bau": "#7f7f7f",
    "cap": "#e07b00",
    "rating": "#222222",
    "band": "#9dc3e6",
    "p50": "#5b9bd5",
    "hot": "#c00000",
    "oil": "#e07b00",
    "amb": "#7f7f7f",
    "limit": "#c00000",
    "curt": "#c0504d",
    "shift": "#8064a2",
    "ev": "#2e8b57",
    "flex": "#1f4e79",
    "bess": "#e07b00",
    "soc": "#4bacc6",
    "served": "#2e8b57",
    "unserved": "#c00000",
    "all_unserved": "#e07b00",
    "pv": "#d99b00",
    "base_hot": "#8b3a62",
    "base_unserved": "#64748b",
}

# summary.json keys shown as KPI cards, in display order: (key, label, fallback unit).
# Units come from dtg.experiments.metrics.METRICS when the key is a registered metric.
SUMMARY_KPIS: tuple[tuple[str, str, str], ...] = (
    ("critical_unserved_kwh", "Essential (critical-bus) energy not served", "kWh"),
    ("total_unserved_kwh", "All energy not served", "kWh"),
    ("peak_kva", "Peak DT loading", "kVA"),
    ("peak_pu", "Peak DT loading per unit of rating", "pu"),
    ("max_hot_spot_c", "Max hot-spot (model estimate)", "°C"),
    ("max_top_oil_c", "Max top-oil (model estimate)", "°C"),
    ("loss_of_life_h", "Loss of life (model estimate)", "h"),
    ("mean_ageing", "Mean relative ageing (model estimate)", "pu"),
    ("curtailed_kwh", "Energy curtailed", "kWh"),
    ("shifted_kwh", "Energy shifted", "kWh"),
    ("ev_completion_pct", "EV sessions completed", "%"),
    ("heat_alert_days", "Heat-alert days", "days"),
)
FAIRNESS_KPIS: tuple[tuple[str, str], ...] = (
    ("fairness_jain_index", "Fairness: Jain index of curtailment minutes"),
    ("fairness_gini_index", "Fairness: Gini of curtailment minutes"),
    ("fairness_spread_min", "Fairness: curtailment spread"),
)
EXTRA_UNITS = {
    "_kwh": "kWh",
    "_kw": "kW",
    "_pct": "%",
    "_h": "h",
    "_c": "°C",
    "_steps": "steps",
    "_n": "count",
}
HOURS_ABOVE = re.compile(r"^hours_above_(\d+(?:\.\d+)?)c$")

# Step readout: (column, label, unit, decimals).
READOUT = (
    ("dt_kva", "DT loading", "kVA", 1),
    ("dt_kva_pu", "DT loading", "pu", 3),
    ("headroom_kva_applied", "Applied cap (headroom)", "kVA", 1),
    ("fc_p10_kva", "Forecast p10", "kVA", 1),
    ("fc_p90_kva", "Forecast p90", "kVA", 1),
    ("bau_kva", "BAU (no flexibility) kVA", "kVA", 1),
    ("hot_spot_c", "Hot-spot (model estimate)", "°C", 1),
    ("top_oil_c", "Top-oil (model estimate)", "°C", 1),
    ("ambient_c", "Ambient", "°C", 1),
    ("curtailed_kw", "Curtailed", "kW", 2),
    ("shifted_kw", "Shifted", "kW", 2),
    ("ev_kw", "EV charging", "kW", 2),
    ("flex_kw", "Controlled loads", "kW", 2),
    ("bess_p_kw", "Battery power (+ discharge)", "kW", 2),
    ("bess_soc", "Battery SoC", "0-1", 3),
    ("critical_served_kw", "Critical served", "kW", 2),
    ("critical_unserved_kw", "Critical unserved", "kW", 2),
    ("unserved_kw", "All unserved", "kW", 2),
    ("pv_kw", "PV", "kW", 1),
    ("tod_price_inr_kwh", "ToD price", "INR/kWh", 2),
)
READOUT_TEXT = (
    ("supply_available", "Upstream supply"),
    ("heat_alert", "Heat alert"),
    ("binding_constraint", "Binding constraint"),
    ("solver_status", "Solver status"),
)
SEVERITY = {
    "ESCALATION": "warn",
    "OPTIMISER_FALLBACK": "warn",
    "METER_FAULT": "warn",
    "OUTAGE_START": "outage",
    "OUTAGE_END": "outage",
    "COMMS_LOSS": "outage",
    "HEAT_ALERT": "heat",
    "ACTION": "action",
}
MAX_EVENTS_PER_STEP = 12
MAX_WHY_PER_GROUP = 8


# ---------------------------------------------------------------------------- inputs


@dataclass
class Run:
    path: Path
    ts: pd.DataFrame
    times: pd.DatetimeIndex
    events: list[dict]
    summary: dict
    manifest: dict
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)

    @property
    def cfg(self) -> dict:
        return self.manifest.get("resolved_config") or {}

    def col(self, name: str) -> np.ndarray:
        """Column as float array; a missing or non-numeric column is all NaN."""
        if name not in self.ts.columns:
            return np.full(len(self.ts), np.nan)
        return pd.to_numeric(self.ts[name], errors="coerce").to_numpy(dtype=float)

    def flag(self, name: str) -> np.ndarray:
        """Boolean column as an object array of True / False / None (missing)."""
        if name not in self.ts.columns:
            return np.full(len(self.ts), None, dtype=object)
        return np.array([_to_bool(v) for v in self.ts[name]], dtype=object)

    def text(self, name: str) -> list[str | None]:
        if name not in self.ts.columns:
            return [None] * len(self.ts)
        return [None if _missing(v) else str(v) for v in self.ts[name]]


def _missing(v: Any) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def _to_bool(v: Any) -> bool | None:
    if _missing(v):
        return None
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("true", "1", "1.0"):
        return True
    if s in ("false", "0", "0.0"):
        return False
    return None


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def load_run(run_dir: str | Path) -> Run:
    """Read one run directory. Only ``timeseries.csv`` is required; other files are optional."""
    root = Path(run_dir)
    ts = pd.read_csv(root / "timeseries.csv", index_col=0)
    times = pd.DatetimeIndex(pd.to_datetime(ts.index, utc=True)).tz_convert(TZ)
    events: list[dict] = []
    ev_path = root / "events.jsonl"
    if ev_path.exists():
        for line in ev_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                record = json.loads(line)
                if isinstance(record, dict):
                    events.append(record)
    tables = {}
    for name in ("curtailment_by_load", "loads_meta"):
        p = root / f"{name}.csv"
        if p.exists():
            tables[name] = pd.read_csv(p)
    return Run(
        root, ts, times, events, _read_json(root / "summary.json"), _read_json(root / "manifest.json"), tables
    )


def _cfg_value(cfg: dict, dotted: str) -> Any:
    try:
        return value(cfg, dotted)
    except (KeyError, TypeError):
        return None


# ---------------------------------------------------------------------------- formatting


def esc(x: Any) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def fmt(x: Any, decimals: int | None = None) -> str:
    if x is None:
        return "n/a"
    if isinstance(x, (bool, np.bool_)):
        return "yes" if x else "no"
    if isinstance(x, (int, np.integer)):
        return f"{int(x):,}"
    if isinstance(x, (float, np.floating)):
        f = float(x)
        if not math.isfinite(f):
            return "n/a"
        if decimals is not None:
            return f"{f:,.{decimals}f}"
        a = abs(f)
        if a == 0:
            return "0"
        if a >= 100:
            return f"{f:,.1f}"
        if a >= 1:
            return f"{f:.2f}"
        return f"{f:.3g}"
    return str(x)


def _num(x: Any) -> float | None:
    if isinstance(x, (bool, np.bool_)) or x is None:
        return None
    if isinstance(x, (int, float, np.integer, np.floating)):
        f = float(x)
        return f if math.isfinite(f) else None
    return None


def _r(x: float) -> str:
    return f"{x:.2f}"


def _json_list(a: np.ndarray, decimals: int = 4) -> list[float | None]:
    return [None if not math.isfinite(v) else round(float(v), decimals) for v in a]


# ---------------------------------------------------------------------------- SVG charts


@dataclass
class Line:
    label: str
    values: np.ndarray
    color: str
    dash: str = ""
    width: float = 1.8
    step: bool = False


@dataclass
class HLine:
    y: float
    label: str
    color: str
    short: str = ""  # in-chart label (the legend carries the full label)


@dataclass
class Band:
    label: str
    lo: np.ndarray
    hi: np.ndarray
    color: str


@dataclass
class Shade:
    label: str
    mask: np.ndarray
    color: str


def _nice_ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    span = hi - lo
    if span <= 0:
        return [lo]
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.ceil(lo / step - 1e-9) * step
    ticks, t = [], start
    while t <= hi + 1e-9 * step:
        ticks.append(round(t, 10))
        t += step
    return ticks


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    out, start = [], None
    for i, m in enumerate(mask):
        if m and start is None:
            start = i
        elif not m and start is not None:
            out.append((start, i - 1))
            start = None
    if start is not None:
        out.append((start, len(mask) - 1))
    return out


@dataclass
class Axis:
    n: int
    labels: list[tuple[int, str, str]]  # (step, time, date)
    gaps: list[int]  # first step of each block after the first

    def x(self, i: float) -> float:
        span = W - L_PAD - R_PAD
        return L_PAD + (span * i / (self.n - 1) if self.n > 1 else span / 2)

    @property
    def dx(self) -> float:
        return (W - L_PAD - R_PAD) / max(self.n - 1, 1)


def make_axis(times: pd.DatetimeIndex) -> Axis:
    n = len(times)
    span_min = n * 15
    # Tick spacing in minutes of the day: the finest of these giving at most about 12 ticks.
    every = next((m for m in (15, 30, 60, 120, 180, 360, 720) if span_min / m <= 12), 1440)
    gaps = [i for i in range(1, n) if times[i] - times[i - 1] != STEP]
    gap_set = set(gaps)
    cand = [
        i for i in range(n) if i == 0 or i in gap_set or (times[i].hour * 60 + times[i].minute) % every == 0
    ]
    while len(cand) > 16:
        keep = set(cand[::2]) | ({0} & set(cand)) | (gap_set & set(cand))
        thinned = sorted(keep)
        if len(thinned) >= len(cand):
            break
        cand = thinned
    labels = []
    for i in cand:
        t = times[i]
        date = t.strftime("%d %b") if (i == 0 or i in gap_set or t.hour == 0) else ""
        labels.append((i, t.strftime("%H:%M"), date))
    return Axis(n, labels, gaps)


def chart(
    chart_id: str,
    axis: Axis,
    unit: str,
    lines: list[Line],
    *,
    hlines: tuple[HLine, ...] = (),
    bands: tuple[Band, ...] = (),
    shades: tuple[Shade, ...] = (),
    height: int = 230,
    include_zero: bool = True,
    y_max_floor: float | None = None,
) -> str:
    """One inline SVG chart over the step axis, plus an HTML legend."""
    y0, y1 = T_PAD, height - B_PAD
    vals = [ln.values[np.isfinite(ln.values)] for ln in lines]
    vals += [b.lo[np.isfinite(b.lo)] for b in bands] + [b.hi[np.isfinite(b.hi)] for b in bands]
    vals += [np.array([h.y]) for h in hlines if math.isfinite(h.y)]
    finite = np.concatenate(vals) if vals else np.array([])
    has_data = any(len(v) for v in [ln.values[np.isfinite(ln.values)] for ln in lines])
    if finite.size:
        lo, hi = float(finite.min()), float(finite.max())
    else:
        lo, hi = 0.0, 1.0
    if include_zero:
        lo = min(lo, 0.0)
    if y_max_floor is not None:
        hi = max(hi, y_max_floor)
    if hi - lo < 1e-9:
        hi = lo + (abs(lo) * 0.1 or 1.0)
    pad = (hi - lo) * 0.06
    lo = lo - pad if lo != 0.0 else 0.0
    hi = hi + pad

    def y(v: float) -> float:
        return y1 - (v - lo) / (hi - lo) * (y1 - y0)

    out = [
        f'<svg class="chart" id="{esc(chart_id)}" viewBox="0 0 {W} {height}" '
        f'preserveAspectRatio="xMidYMid meet" '
        f'data-l="{L_PAD}" data-r="{W - R_PAD}" data-n="{axis.n}" role="img">'
    ]
    out.append(f'<rect x="{L_PAD}" y="{y0}" width="{W - L_PAD - R_PAD}" height="{y1 - y0}" class="plot"/>')
    for sh in shades:
        for a, b in _runs(np.asarray(sh.mask, dtype=bool)):
            xa = max(L_PAD, axis.x(a) - axis.dx / 2)
            xb = min(W - R_PAD, axis.x(b) + axis.dx / 2)
            out.append(
                f'<rect x="{_r(xa)}" y="{y0}" width="{_r(max(xb - xa, 1))}" height="{y1 - y0}" '
                f'fill="{sh.color}" opacity="0.35"><title>{esc(sh.label)}</title></rect>'
            )
    for t in _nice_ticks(lo, hi):
        yy = y(t)
        out.append(f'<line x1="{L_PAD}" x2="{W - R_PAD}" y1="{_r(yy)}" y2="{_r(yy)}" class="grid"/>')
        out.append(f'<text x="{L_PAD - 6}" y="{_r(yy + 4)}" class="yt">{t:g}</text>')
    out.append(
        f'<text x="12" y="{_r((y0 + y1) / 2)}" class="yl" '
        f'transform="rotate(-90 12 {_r((y0 + y1) / 2)})">{esc(unit)}</text>'
    )
    for i, tlabel, dlabel in axis.labels:
        xx = axis.x(i)
        out.append(f'<line x1="{_r(xx)}" x2="{_r(xx)}" y1="{y1}" y2="{y1 + 4}" class="axis"/>')
        out.append(f'<text x="{_r(xx)}" y="{y1 + 15}" class="xt">{esc(tlabel)}</text>')
        if dlabel:
            out.append(f'<text x="{_r(xx)}" y="{y1 + 28}" class="xt">{esc(dlabel)}</text>')
    for g in axis.gaps:
        xx = axis.x(g - 0.5)
        out.append(
            f'<line x1="{_r(xx)}" x2="{_r(xx)}" y1="{y0}" y2="{y1}" class="gap">'
            "<title>time gap: disjoint simulated days</title></line>"
        )
    for b in bands:
        ok = np.isfinite(b.lo) & np.isfinite(b.hi)
        for a, e in _runs(ok):
            idx = range(a, e + 1)
            top = [f"{_r(axis.x(i))},{_r(y(b.hi[i]))}" for i in idx]
            bot = [f"{_r(axis.x(i))},{_r(y(b.lo[i]))}" for i in reversed(idx)]
            out.append(f'<polygon points="{" ".join(top + bot)}" fill="{b.color}" opacity="0.45"/>')
    for h in hlines:
        if not math.isfinite(h.y):
            continue
        yy = y(h.y)
        out.append(
            f'<line x1="{L_PAD}" x2="{W - R_PAD}" y1="{_r(yy)}" y2="{_r(yy)}" stroke="{h.color}" '
            'stroke-dasharray="6 4" stroke-width="1.4"/>'
        )
        label = esc(h.short or h.label)
        out.append(f'<text x="{W - R_PAD + 4}" y="{_r(yy + 4)}" class="hl" fill="{h.color}">{label}</text>')
    for ln in lines:
        ok = np.isfinite(ln.values)
        parts = []
        for a, e in _runs(ok):
            pts = []
            for i in range(a, e + 1):
                xx, yy = axis.x(i), y(ln.values[i])
                if ln.step and pts:
                    pts.append(f"L{_r(xx)},{_r(y(ln.values[i - 1]))}")
                pts.append(f"{'M' if not pts else 'L'}{_r(xx)},{_r(yy)}")
            if a == e:
                pts.append("l0.01,0")
            parts.append("".join(pts))
        if parts:
            dash = f' stroke-dasharray="{ln.dash}"' if ln.dash else ""
            out.append(
                f'<path d="{" ".join(parts)}" fill="none" stroke="{ln.color}" stroke-width="{ln.width}"'
                f'{dash} stroke-linecap="round" stroke-linejoin="round"><title>{esc(ln.label)}</title></path>'
            )
    if not has_data:
        out.append(
            f'<text x="{_r((L_PAD + W - R_PAD) / 2)}" y="{_r((y0 + y1) / 2)}" class="nodata">'
            "no data in this run</text>"
        )
    out.append(f'<line class="cursor" x1="{L_PAD}" x2="{L_PAD}" y1="{y0}" y2="{y1}"/>')
    out.append("</svg>")
    legend = []
    for b in bands:
        legend.append(f'<span><i class="sw band" style="background:{b.color}"></i>{esc(b.label)}</span>')
    for ln in lines:
        empty = "" if np.isfinite(ln.values).any() else " (empty in this run)"
        style = "dashed" if ln.dash else "solid"
        legend.append(
            f'<span><i class="sw {style}" style="border-color:{ln.color}"></i>{esc(ln.label + empty)}</span>'
        )
    for h in hlines:
        if math.isfinite(h.y):
            legend.append(
                f'<span><i class="sw dashed" style="border-color:{h.color}"></i>{esc(h.label)}</span>'
            )
    for sh in shades:
        if np.asarray(sh.mask, dtype=bool).any():
            legend.append(
                f'<span><i class="sw band" style="background:{sh.color}"></i>{esc(sh.label)}</span>'
            )
    return "".join(out) + f'<div class="legend">{"".join(legend)}</div>'


# ---------------------------------------------------------------------------- metadata


def run_meta(run: Run) -> dict[str, Any]:
    m, cfg, sc = run.manifest, run.cfg, run.manifest.get("scenario") or {}
    mode = str(sc.get("criterion_mode", "normal"))
    hot_key = f"thermal_criterion.{mode}_hot_spot_max_c"
    oil_key = f"thermal_criterion.{mode}_top_oil_max_c"
    rating = _num(_cfg_value(cfg, "transformer.rating_kva"))
    rating_src = "config transformer.rating_kva"
    if rating is None:
        kva, pu = run.col("dt_kva"), run.col("dt_kva_pu")
        ok = np.isfinite(kva) & np.isfinite(pu) & (np.abs(pu) > 1e-9)
        if ok.any():
            rating = float(np.median(kva[ok] / pu[ok]))
            rating_src = "derived from dt_kva / dt_kva_pu"
    days = sc.get("days") or {}
    if isinstance(days, dict) and "synthetic" in days:
        weather = "synthetic design-day weather"
        open_meteo = False
    elif days:
        weather = "real Open-Meteo weather (ERA5 reanalysis)"
        open_meteo = True
    else:
        weather = "weather source not recorded"
        open_meteo = False
    synthetic = run.summary.get("synthetic_loads")
    if synthetic is None:
        synthetic = next(
            (
                e.get("payload", {}).get("synthetic_loads")
                for e in run.events
                if e.get("type") == "BLOCK_START" and "synthetic_loads" in (e.get("payload") or {})
            ),
            None,
        )
    if synthetic is True:
        loads = "synthetic loads"
        if run.summary.get("base_load_source"):
            loads += f" (base: {run.summary.get('load_label') or run.summary['base_load_source']})"
    elif synthetic is False:
        loads = "loads flagged non-synthetic by the run"
    else:
        loads = "load-synthetic flag missing from the run"
    banner = f"SIMULATED — {loads}; {weather}; not field data"
    fc = sc.get("forecaster") or {}
    git = m.get("git_sha")
    return {
        "dt_id": _cfg_value(cfg, "transformer.id") or sc.get("variant"),
        "profile": _cfg_value(cfg, "transformer.thermal_profile"),
        "rating": rating,
        "rating_src": rating_src,
        "scenario": sc.get("name"),
        "description": sc.get("description"),
        "controller": m.get("controller_label")
        or m.get("controller")
        or (sc.get("controller") or {}).get("name"),
        "forecaster": fc.get("name") if isinstance(fc, dict) else fc,
        "run_id": run.path.name,
        "seed": m.get("seed"),
        "git": None if not git else f"{str(git)[:12]}{' (dirty)' if m.get('git_dirty') else ''}",
        "config_sha": None if not m.get("config_sha256") else str(m["config_sha256"])[:12],
        "mode": mode,
        "hot_limit": _num(_cfg_value(cfg, hot_key)),
        "hot_key": hot_key,
        "oil_limit": _num(_cfg_value(cfg, oil_key)),
        "oil_key": oil_key,
        "headroom_q": m.get("headroom_quantile"),
        "banner": banner,
        "synthetic": synthetic,
        "open_meteo": open_meteo,
        "summary_label": run.summary.get("label"),
    }


# ---------------------------------------------------------------------------- KPIs


def _unit(key: str, fallback: str = "") -> str:
    if key in METRICS:
        return METRICS[key].unit
    if fallback:
        return fallback
    if HOURS_ABOVE.match(key):
        return "h"
    for suffix, unit in EXTRA_UNITS.items():
        if key.endswith(suffix):
            return unit
    return ""


def kpis(run: Run) -> list[dict[str, Any]]:
    """KPI rows (key, label, unit, value, note) from summary.json plus fairness from curtailment_by_load."""
    s = run.summary
    rows: list[dict[str, Any]] = []
    shown = {"label", "synthetic_loads", "load_label", "base_load_source"}
    for key, label, unit in SUMMARY_KPIS:
        if key in s:
            note = "null in summary.json (undefined for this run)" if s[key] is None else ""
            rows.append({"key": key, "label": label, "unit": _unit(key, unit), "value": s[key], "note": note})
            shown.add(key)
    for key in s:
        m = HOURS_ABOVE.match(key)
        if m:
            rows.append(
                {
                    "key": key,
                    "label": f"Hours with hot-spot above {m.group(1)} °C (model estimate)",
                    "unit": "h",
                    "value": s[key],
                    "note": "",
                }
            )
            shown.add(key)
    fair = fairness(run)
    if fair is not None:
        reason = fair.get("fairness_reason", "")
        for key, label in FAIRNESS_KPIS:
            note = "" if reason == "available" else str(reason)
            rows.append(
                {"key": key, "label": label, "unit": _unit(key), "value": fair.get(key), "note": note}
            )
    extra = [
        {"key": k, "label": k, "unit": _unit(k), "value": v, "note": ""}
        for k, v in s.items()
        if k not in shown and (isinstance(v, (int, float, bool)) or v is None)
    ]
    for r in extra:
        r["extra"] = True
    return rows + extra


def fairness(run: Run) -> dict[str, Any] | None:
    circuits = run.tables.get("curtailment_by_load")
    threshold = _num(_cfg_value(run.cfg, "dispatch.fairness_min_curtailment_kwh"))
    if circuits is None or threshold is None:
        return None
    if not {"curtailed_kwh", "curtailed_min"} <= set(circuits.columns):
        return None
    return fairness_from_circuits(circuits, threshold)


LOWER_BETTER = {
    "critical_unserved_kwh",
    "total_unserved_kwh",
    "peak_kva",
    "peak_pu",
    "max_hot_spot_c",
    "max_top_oil_c",
    "loss_of_life_h",
    "mean_ageing",
    "curtailed_kwh",
}
HIGHER_BETTER = {"ev_completion_pct"}


def _delta_badge(key: str, rn: float | None, bn: float | None, unit: str) -> str:
    if rn is None or bn is None:
        return ""
    diff = rn - bn
    if abs(diff) < 1e-9:
        return '<span class="delta d-flat">0</span>'
    if key in LOWER_BETTER or HOURS_ABOVE.match(key):
        cls = "d-good" if diff < 0 else "d-bad"
    elif key in HIGHER_BETTER:
        cls = "d-good" if diff > 0 else "d-bad"
    else:
        cls = "d-flat"
    sign = "+" if diff > 0 else ""
    if abs(bn) > 1e-9 and unit not in ("%", "°C", "pu"):
        pct = 100.0 * diff / abs(bn)
        txt = f"{sign}{pct:.1f}%"
    else:
        txt = f"{sign}{fmt(diff)}{(' ' + unit) if unit else ''}"
    return f'<span class="delta {cls}">{esc(txt)}</span>'


def kpi_cards(rows: list[dict[str, Any]], base_rows: list[dict[str, Any]] | None = None) -> str:
    base_by = {r["key"]: _num(r.get("value")) for r in base_rows} if base_rows is not None else {}
    cards, extra = [], []
    for r in rows:
        val = fmt(r["value"])
        unit = r["unit"] if val != "n/a" else ""
        if r.get("extra"):
            extra.append(
                f"<tr><td><code>{esc(r['key'])}</code></td><td class='num'>{esc(val)}</td>"
                f"<td>{esc(unit)}</td></tr>"
            )
            continue
        note = f'<div class="note">{esc(r["note"])}</div>' if r["note"] else ""
        badge = _delta_badge(r["key"], _num(r["value"]), base_by.get(r["key"]), unit) if base_rows else ""
        cards.append(
            f'<div class="card" title="summary key: {esc(r["key"])}"><div class="kl">{esc(r["label"])}</div>'
            f'<div class="kv"><span>{esc(val)} <span class="ku">{esc(unit)}</span></span>{badge}</div>'
            f'<div class="kk">{esc(r["key"])}</div>{note}</div>'
        )
    body = f'<div class="cards">{"".join(cards)}</div>'
    if extra:
        body += (
            "<details><summary>Other summary.json values</summary><table class='tbl'>"
            f"<tr><th>key</th><th>value</th><th>unit</th></tr>{''.join(extra)}</table></details>"
        )
    return body


def compare_table(run_rows: list[dict], base_rows: list[dict], run_label: str, base_label: str) -> str:
    base = {r["key"]: r for r in base_rows}
    keys = [r["key"] for r in run_rows] + [
        r["key"] for r in base_rows if r["key"] not in {x["key"] for x in run_rows}
    ]
    rows_by = {r["key"]: r for r in run_rows}
    out = [
        "<table class='tbl cmp'><tr><th>KPI</th><th>unit</th>"
        f"<th>{esc(run_label)}</th><th>{esc(base_label)} (baseline)</th>"
        "<th>run − baseline</th><th>% Δ</th></tr>"
    ]
    for k in keys:
        r, b = rows_by.get(k), base.get(k)
        ref = r or b
        assert ref is not None
        rv, bv = (r or {}).get("value"), (b or {}).get("value")
        rn, bn = _num(rv), _num(bv)
        delta = fmt(rn - bn) if rn is not None and bn is not None else "n/a"
        if rn is not None and bn is not None and abs(bn) > 1e-9:
            pct = f"{100.0 * (rn - bn) / abs(bn):+.1f}%"
        else:
            pct = "n/a"
        out.append(
            f"<tr><td>{esc(ref['label'])}</td><td>{esc(ref['unit'])}</td><td class='num'>{esc(fmt(rv))}</td>"
            f"<td class='num'>{esc(fmt(bv))}</td><td class='num'>{esc(delta)}</td>"
            f"<td class='num'>{esc(pct)}</td></tr>"
        )
    out.append("</table>")
    return "".join(out)


# ---------------------------------------------------------------------------- events


def event_text(etype: str, p: dict) -> str:
    def g(k: str) -> Any:
        return p.get(k)

    if etype == "ACTION":
        tier = f" [{g('tier')}]" if g("tier") else ""
        kw = fmt(_num(g("kw")))
        realised = _num(g("realised_kw"))
        rtxt = f", realised {fmt(realised)} kW" if realised is not None else ""
        why = f" — why: {g('why')}" if g("why") else ""
        return f"{g('kind') or 'action'} {g('load_id') or ''}{tier}: {kw} kW{rtxt}{why}"
    if etype == "ESCALATION":
        extra = ""
        if _num(g("actual_kva")) is not None and _num(g("headroom_kva")) is not None:
            extra = (
                f" (actual {fmt(_num(g('actual_kva')))} kVA vs headroom {fmt(_num(g('headroom_kva')))} kVA)"
            )
        return f"{g('code') or 'ESCALATION'}: {g('message') or ''}{extra}"
    if etype == "FORECAST":
        return f"forecaster {g('name')}; p90 peak over horizon {fmt(_num(g('p90_peak_kva')))} kVA"
    if etype == "OUTAGE_START":
        return f"upstream supply lost; scheduled duration {fmt(_num(g('duration_min')))} min"
    if etype == "OUTAGE_END":
        return "upstream supply restored"
    parts = [f"{k}={v}" for k, v in p.items() if isinstance(v, (str, int, float, bool)) or v is None]
    return "; ".join(parts)


def process_events(run: Run) -> tuple[list[dict], dict[int, list[list[str]]], dict[str, int]]:
    """Timeline items (actions grouped per step), per-step event lists for the cursor, counts by type."""
    times = run.times
    n = len(times)
    counts: dict[str, int] = {}
    per_step: dict[int, list[list[str]]] = {}
    items: list[dict] = []
    groups: dict[int, dict] = {}
    for e in run.events:
        etype = str(e.get("type", "?"))
        payload = e.get("payload") if isinstance(e.get("payload"), dict) else {}
        counts[etype] = counts.get(etype, 0) + 1
        try:
            t = pd.Timestamp(e.get("t"))
            t = t.tz_localize(TZ) if t.tzinfo is None else t.tz_convert(TZ)
            step = int(np.clip(times.searchsorted(t, side="right") - 1, 0, max(n - 1, 0)))
            tlabel = t.strftime("%d %b %H:%M")
        except (ValueError, TypeError):
            step, tlabel = 0, str(e.get("t"))
        text = event_text(etype, payload)
        lst = per_step.setdefault(step, [])
        if len(lst) < MAX_EVENTS_PER_STEP:
            lst.append([etype, text])
        elif len(lst) == MAX_EVENTS_PER_STEP:
            lst.append(["…", "more events at this step (see timeline)"])
        if etype == "ACTION":
            grp = groups.get(step)
            if grp is None:
                grp = {"step": step, "t": tlabel, "type": "ACTION", "kinds": {}, "why": [], "n": 0}
                groups[step] = grp
                items.append(grp)
            grp["n"] += 1
            kind = str(payload.get("kind", "action"))
            grp["kinds"][kind] = grp["kinds"].get(kind, 0) + 1
            if len(grp["why"]) < MAX_WHY_PER_GROUP:
                grp["why"].append(text)
        else:
            items.append({"step": step, "t": tlabel, "type": etype, "text": text})
    return items, per_step, counts


def timeline_html(
    items: list[dict], counts: dict[str, int], axis: Axis, binding: list[str | None] | None = None
) -> str:
    if not items and not (binding and any(b and b != "none" for b in binding)):
        return "<p class='muted'>events.jsonl has no events for this run.</p>"
    summary = ", ".join(f"{esc(k)} × {v}" for k, v in sorted(counts.items())) if counts else "none"
    # Marker strip on the shared step axis.
    has_binding = bool(binding and any(b and b != "none" for b in binding))
    rows = (
        ("action", "warn", "outage", "heat", "bind", "info")
        if has_binding
        else (
            "action",
            "warn",
            "outage",
            "heat",
            "info",
        )
    )
    h = 22 * len(rows) + 10
    strip = [
        f'<svg class="chart strip" viewBox="0 0 {W} {h}" preserveAspectRatio="xMidYMid meet" '
        f'data-l="{L_PAD}" data-r="{W - R_PAD}" data-n="{axis.n}">'
    ]
    for k, row in enumerate(rows):
        yy = 10 + 22 * k + 11
        strip.append(f'<text x="{L_PAD - 6}" y="{yy + 4}" class="yt">{row}</text>')
        strip.append(f'<line x1="{L_PAD}" x2="{W - R_PAD}" y1="{yy}" y2="{yy}" class="grid"/>')
    if has_binding and binding is not None:
        yy_b = 10 + 22 * rows.index("bind") + 11
        for step_idx, bval in enumerate(binding):
            if bval and bval != "none":
                strip.append(
                    f'<rect x="{_r(axis.x(step_idx) - 2)}" y="{yy_b - 6}" width="4" height="12" '
                    f'class="ev-bind"><title>step {step_idx + 1}: binding={esc(bval)}</title></rect>'
                )
    for it in items:
        row = SEVERITY.get(it["type"], "info")
        yy = 10 + 22 * rows.index(row) + 11
        strip.append(
            f'<rect x="{_r(axis.x(it["step"]) - 2)}" y="{yy - 7}" width="4" height="14" class="ev-{row}">'
            f"<title>{esc(it['t'])} {esc(it['type'])}</title></rect>"
        )
    strip.append(f'<line class="cursor" x1="{L_PAD}" x2="{L_PAD}" y1="4" y2="{h - 4}"/></svg>')
    lis = []
    for it in items:
        sev = SEVERITY.get(it["type"], "info")
        if it["type"] == "ACTION":
            kinds = ", ".join(f"{esc(k)} {v}" for k, v in sorted(it["kinds"].items()))
            whys = "".join(f"<li>{esc(w)}</li>" for w in it["why"])
            more = (
                f"<li class='muted'>… {it['n'] - len(it['why'])} more</li>"
                if it["n"] > len(it["why"])
                else ""
            )
            body = (
                f"<details{' open' if it['n'] <= 3 else ''}><summary>{it['n']} action(s): {kinds}</summary>"
                f"<ul class='why'>{whys}{more}</ul></details>"
            )
        else:
            body = esc(it["text"])
        lis.append(
            f'<li class="ev" data-step="{it["step"]}"><span class="ts">{esc(it["t"])}</span>'
            f'<span class="badge b-{sev}">{esc(it["type"])}</span><span class="et">{body}</span></li>'
        )
    return (
        f"<p class='muted'>Events by type: {summary}. Click an event to move the replay cursor.</p>"
        f"{''.join(strip)}<ul class='evlist'>{''.join(lis)}</ul>"
    )


# ---------------------------------------------------------------------------- page


def _align(base: Run, run: Run, col_name: str = "dt_kva") -> tuple[np.ndarray, str]:
    """Baseline column on the run's steps, by timestamp; by position if timestamps do not overlap."""
    s = pd.Series(base.col(col_name), index=base.times)
    s = s[~s.index.duplicated()]
    aligned = s.reindex(run.times).to_numpy(dtype=float)
    if np.isfinite(aligned).any():
        return aligned, "aligned by timestamp"
    if len(base.times) == len(run.times):
        return base.col(col_name), "timestamps differ; aligned by step position"
    return np.full(len(run.times), np.nan), "timestamps do not overlap; baseline overlay omitted"


def _narrative_chapters(
    run: Run, items: list[dict], outage: np.ndarray, kva: np.ndarray
) -> list[dict[str, Any]]:
    chapters: list[dict[str, Any]] = []
    pv = run.col("pv_kw")
    if np.isfinite(pv).any() and float(np.nanmax(pv)) > 0.1:
        chapters.append({"label": "Solar Peak", "step": int(np.nanargmax(pv))})
    if np.isfinite(kva).any():
        chapters.append({"label": "Peak Demand", "step": int(np.nanargmax(kva))})
    first_act = next((it["step"] for it in items if it.get("type") == "ACTION"), None)
    if first_act is not None:
        chapters.append({"label": "First Action", "step": int(first_act)})
    if outage.any():
        chapters.append({"label": "Outage Start", "step": int(np.argmax(outage))})
    hot = run.col("hot_spot_c")
    if np.isfinite(hot).any():
        chapters.append({"label": "Peak Hot-Spot", "step": int(np.nanargmax(hot))})
    return chapters


def build_dashboard(run_dir: str | Path, compare_dir: str | Path | None = None) -> str:
    """Return the dashboard HTML for ``run_dir`` (optionally compared with the baseline ``compare_dir``)."""
    run = load_run(run_dir)
    base = load_run(compare_dir) if compare_dir is not None else None
    meta = run_meta(run)
    n = len(run.times)
    if n == 0:
        raise ValueError(f"{run.path / 'timeseries.csv'} has no rows")
    axis = make_axis(run.times)
    supply = run.flag("supply_available")
    outage = np.array([v is False for v in supply])
    heat = np.array([v is True for v in run.flag("heat_alert")])
    out_shade = Shade("upstream supply unavailable (outage)", outage, "#bfbfbf")
    heat_shade = Shade("heat-alert step", heat, "#f8cbad")
    rating = meta["rating"]

    # (1) loading + solar PV
    lines1 = [
        Line("DT loading kVA (net of PV)", run.col("dt_kva"), C["kva"], width=2.2),
        Line(
            "BAU kVA (no-flexibility reference, simulated)",
            run.col("bau_kva"),
            C["bau"],
            dash="2 3",
            width=1.2,
        ),
        Line("solar PV kW", run.col("pv_kw"), C["pv"], dash="5 2", width=1.3),
        Line("forecast p50 kVA", run.col("fc_p50_kva"), C["p50"], dash="4 3", width=1.0),
        Line(
            "applied cap (thermal headroom) kVA",
            run.col("headroom_kva_applied"),
            C["cap"],
            width=1.6,
            step=True,
        ),
    ]
    base_note = ""
    base_meta: dict[str, Any] | None = None
    if base is not None:
        aligned, how = _align(base, run, "dt_kva")
        base_meta = run_meta(base)
        lines1.append(
            Line(f"baseline kVA ({base_meta['controller']})", aligned, C["base"], dash="6 3", width=1.6)
        )
        base_note = f"Baseline run {base_meta['run_id']}: {how}."
    hl1 = (
        (HLine(rating, f"rating {fmt(rating)} kVA", C["rating"], f"rating {fmt(rating, 0)}"),)
        if rating
        else ()
    )
    band = Band("forecast p10–p90 band", run.col("fc_p10_kva"), run.col("fc_p90_kva"), C["band"])
    p1 = chart("chart-loading", axis, "kVA / kW", lines1, hlines=hl1, bands=(band,), shades=(out_shade,))

    # (2) thermal
    hl2 = []
    if meta["hot_limit"] is not None:
        hot = fmt(meta["hot_limit"], 0)
        hl2.append(
            HLine(meta["hot_limit"], f"hot-spot limit {hot} °C ({meta['mode']})", C["limit"], f"HS {hot} °C")
        )
    if meta["oil_limit"] is not None:
        oil = fmt(meta["oil_limit"], 0)
        hl2.append(
            HLine(meta["oil_limit"], f"top-oil limit {oil} °C ({meta['mode']})", C["oil"], f"TO {oil} °C")
        )
    lines2 = [
        Line("hot-spot °C (model estimate)", run.col("hot_spot_c"), C["hot"], width=2.2),
        Line("top-oil °C (model estimate)", run.col("top_oil_c"), C["oil"], width=1.8),
        Line("ambient °C", run.col("ambient_c"), C["amb"], dash="3 3", width=1.2),
    ]
    if base is not None and base_meta is not None:
        base_hot, _ = _align(base, run, "hot_spot_c")
        if np.isfinite(base_hot).any():
            lines2.append(
                Line(
                    f"baseline hot-spot °C ({base_meta['controller']})",
                    base_hot,
                    C["base_hot"],
                    dash="6 3",
                    width=1.5,
                )
            )
    p2 = chart(
        "chart-thermal",
        axis,
        "°C",
        lines2,
        hlines=tuple(hl2),
        shades=(out_shade, heat_shade),
        include_zero=False,
    )
    if meta["hot_limit"] is not None:
        limit_note = (
            f"Limit lines from the run config <code>{esc(meta['hot_key'])}</code> and "
            f"<code>{esc(meta['oil_key'])}</code> (criterion mode “{esc(meta['mode'])}”, asset profile "
            f"{esc(meta['profile'])})."
        )
    else:
        limit_note = "No hot-spot limit found in the run manifest; limit line omitted."

    # (3) flexibility
    lines3 = [
        Line("curtailed kW", run.col("curtailed_kw"), C["curt"]),
        Line("shifted kW", run.col("shifted_kw"), C["shift"]),
        Line("EV charging kW", run.col("ev_kw"), C["ev"]),
        Line("all controlled loads kW", run.col("flex_kw"), C["flex"], dash="4 3", width=1.2),
        Line("battery kW (+ discharge)", run.col("bess_p_kw"), C["bess"], width=1.2),
    ]
    p3 = chart("chart-flex", axis, "kW", lines3, shades=(out_shade,))
    soc = run.col("bess_soc")
    if np.isfinite(soc).any():
        p3 += chart(
            "chart-soc",
            axis,
            "SoC (0-1)",
            [Line("battery state of charge", soc, C["soc"])],
            height=150,
            y_max_floor=1.0,
            shades=(out_shade,),
        )
    else:
        p3 += "<p class='muted'>Battery SoC: column empty in this run (no battery modelled).</p>"

    # (4) critical load and supply
    lines4 = [
        Line("critical-bus served kW", run.col("critical_served_kw"), C["served"], width=2.0),
        Line("critical-bus unserved kW", run.col("critical_unserved_kw"), C["unserved"], width=2.0),
        Line("all unserved kW", run.col("unserved_kw"), C["all_unserved"], dash="4 3", width=1.2),
    ]
    if base is not None and base_meta is not None:
        base_crit, _ = _align(base, run, "critical_unserved_kw")
        if np.isfinite(base_crit).any():
            lines4.append(
                Line(
                    f"baseline critical unserved kW ({base_meta['controller']})",
                    base_crit,
                    C["base_unserved"],
                    dash="6 3",
                    width=1.5,
                )
            )
    p4 = chart("chart-critical", axis, "kW", lines4, shades=(out_shade,))
    outage_steps = int(outage.sum())
    p4 += (
        f"<p class='muted'>Supply unavailable in {outage_steps} of {n} steps (grey shading)."
        f"{' supply_available is empty in this run.' if all(v is None for v in supply) else ''}</p>"
    )

    # (5) KPIs, (7) compare
    run_kpis = kpis(run)
    base_kpis = kpis(base) if base is not None else None
    p5 = kpi_cards(run_kpis, base_kpis)
    p7 = ""
    if base is not None and base_meta is not None and base_kpis is not None:
        p7 = compare_table(
            run_kpis,
            base_kpis,
            f"{meta['controller']} ({meta['run_id']})",
            f"{base_meta['controller']} ({base_meta['run_id']})",
        )
        p7 += f"<p class='muted'>{esc(base_note)} Baseline banner: {esc(base_meta['banner'])}.</p>"

    # (6) events + binding constraints
    items, per_step, counts = process_events(run)
    p6 = timeline_html(items, counts, axis, binding=run.text("binding_constraint"))

    # Data for the replay cursor.
    kva = run.col("dt_kva")
    start = int(np.nanargmax(kva)) if np.isfinite(kva).any() else 0
    data: dict[str, Any] = {
        "t": [t.strftime("%Y-%m-%d %H:%M %z") for t in run.times],
        "num": [],
        "txt": [],
        "ev": {str(k): v for k, v in sorted(per_step.items())},
        "chapters": _narrative_chapters(run, items, outage, kva),
        "start": start,
    }
    for col, label, unit, dec in READOUT:
        arr = run.col(col)
        if np.isfinite(arr).any():
            data["num"].append({"label": label, "unit": unit, "dec": dec, "v": _json_list(arr)})
    if base is not None:
        aligned, _ = _align(base, run)
        data["num"].insert(
            1, {"label": "Baseline DT loading", "unit": "kVA", "dec": 1, "v": _json_list(aligned)}
        )
    for col, label in READOUT_TEXT:
        if col in ("supply_available", "heat_alert"):
            vals = run.flag(col)
            txt = [None if v is None else ("available" if v else "unavailable") for v in vals]
            if col == "heat_alert":
                txt = [None if v is None else ("yes" if v else "no") for v in vals]
        else:
            txt = run.text(col)
        if any(v is not None for v in txt):
            data["txt"].append({"label": label, "v": txt})
    data_json = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    data_json = data_json.replace("</", "<\\/").replace("<!--", "<\\!--")

    def show(key: str) -> str:
        return "n/a" if meta[key] is None else str(meta[key])

    head_rows = [
        (
            "DT",
            f"{show('dt_id')} · {fmt(rating)} kVA ({meta['rating_src']}) · thermal profile {show('profile')}",
        ),
        (
            "Scenario",
            f"{show('scenario')} — {meta['description']}" if meta["description"] else show("scenario"),
        ),
        (
            "Controller",
            f"{show('controller')} · forecaster {show('forecaster')} · "
            f"headroom quantile {fmt(meta['headroom_q'])}",
        ),
        ("Run", f"{show('run_id')} · seed {show('seed')} · git {show('git')} · config {show('config_sha')}"),
        (
            "Period",
            f"{run.times[0].strftime('%Y-%m-%d %H:%M')} to {run.times[-1].strftime('%Y-%m-%d %H:%M')} "
            f"IST · {n} steps of 15 min · {len(axis.gaps) + 1} block(s)",
        ),
    ]
    head_html = "".join(f"<tr><th>{esc(k)}</th><td>{esc(v)}</td></tr>" for k, v in head_rows)
    attribution = " Weather data by Open-Meteo.com (CC BY 4.0)." if meta["open_meteo"] else ""

    def panel(pid: str, title: str, body: str, note: str = "") -> str:
        note_html = f"<p class='muted'>{note}</p>" if note else ""
        return f'<section class="panel" id="{pid}"><h2>{title}</h2>{body}{note_html}</section>'

    label = f" ({esc(meta['summary_label'])})" if meta["summary_label"] else ""
    panels = [
        panel(
            "panel-kpis",
            "1 · Impact KPIs",
            p5,
            f"From summary.json{label}; fairness from curtailment_by_load.csv via dtg.experiments.metrics. "
            "Thermal values are model estimates.",
        ),
    ]
    if base is not None:
        panels.append(panel("panel-compare", "1b · Run vs baseline KPIs", p7))
    panels += [
        panel(
            "panel-loading",
            "2 · DT loading, solar output and applied cap",
            p1,
            "Forecast band is the controller's p10–p90 for the current step. Applied cap is empty for "
            "controllers that do not compute headroom.",
        ),
        panel("panel-thermal", "3 · Hot-spot and top-oil temperature (model estimate)", p2, limit_note),
        panel("panel-flex", "4 · Flexibility dispatched and battery", p3),
        panel("panel-critical", "5 · Critical load and supply availability", p4),
        panel("panel-events", "6 · Binding constraints, events and why-cards", p6),
    ]
    readout = (
        '<section class="panel" id="panel-replay"><h2>Replay cursor</h2>'
        '<div class="ctl"><button id="play" type="button">▶ play</button>'
        '<button id="speed" type="button" title="Playback speed">1x</button>'
        f'<input id="cursor" type="range" min="0" max="{n - 1}" step="1" value="{start}" aria-label="step"/>'
        '</div><div id="chapters" class="chapters" aria-label="Narrative chapters"></div>'
        '<div id="stamp" class="stamp"></div><table class="tbl ro" id="readout"></table>'
        '<h3>Events at this step</h3><ul id="whycards" class="why"></ul></section>'
    )
    return PAGE.format(
        title=esc(f"DT Guardian replay — {meta['dt_id']} — {meta['scenario']} — {meta['controller']}"),
        banner=esc(meta["banner"]),
        h1=esc(f"DT Guardian · DISCOM replay · {meta['dt_id']}"),
        head=head_html,
        main="".join(panels),
        side=readout,
        foot=esc(
            "Replay of one simulated run of one distribution transformer; not live data and not field data. "
            "Every value is read from the run directory (timeseries.csv, events.jsonl, summary.json, "
            "manifest.json, curtailment_by_load.csv). Temperatures and loss of life are thermal-model "
            "estimates." + attribution
        ),
        css=CSS,
        js=JS,
        data=data_json,
    )


def build_water_dashboard(study: str | Path) -> str:
    """Build the separate paired water-service replay from a study directory."""
    from dtg.dashboard.water import render_study

    return render_study(Path(study))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the offline DISCOM replay dashboard for one run.")
    parser.add_argument("run_dir")
    parser.add_argument("--compare", help="baseline run directory (for example a no_control run)")
    parser.add_argument("-o", "--output", default="dashboard.html")
    args = parser.parse_args(argv)
    page = build_dashboard(args.run_dir, args.compare)
    out = Path(args.output)
    out.write_text(page, encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
