"""PROPOSED per-DT constraint message (roadmap B8): build it from a finished run directory.

The message shape is ``dt-constraint.schema.json`` (shipped next to this module) and is described in
``docs/interfaces.md``. It is a publish/consume file or REST body: the controller never needs it to make
a decision (offline-first). It is not a protocol adapter, not certified, and no integration with any
Schneider Electric product exists.

Inputs are the files the scenario runner writes (``dtg.simulator.run.ScenarioRun.finish``):
``timeseries.csv``, ``events.jsonl``, ``manifest.json`` and ``summary.json``. Each step carries the values the
controller used at that step's own decision time (``horizon.basis = "rolling_t0"``), because that is what a
run log records; it is not a single look-ahead issued at ``issued_at``.

:func:`build_message` is pure apart from reading the run directory. The CLI adds the exporter's git sha::

    python -m dtg.interface.constraint <run_dir> -o out.json [--start ISO] [--steps N]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "0.1.0"
SCHEMA_PATH = Path(__file__).resolve().with_name("dt-constraint.schema.json")
GENERATOR = "dtg.interface.constraint"
STEP_MINUTES = 15
THERMAL_BASIS = "model estimate, not measured"

# Run event types published in ``events`` and their category. Everything else is counted, not published.
EVENT_CATEGORIES = {
    "ESCALATION": "escalation",
    "HEAT_ALERT": "demand_response",
    "OUTAGE_START": "supply",
    "OUTAGE_END": "supply",
    "COMMS_LOSS": "communications",
    "OPTIMISER_FALLBACK": "controller_fallback",
    "METER_FAULT": "data_quality",
}
# Per-load decisions, forecast and block bookkeeping: not part of the per-DT message.
EXCLUDED_EVENT_TYPES = frozenset({"ACTION", "FORECAST", "BLOCK_START"})

INSUFFICIENT_FLEX_NOTE = (
    "Available flexibility could not hold DT loading at or below the kVA cap at this step. "
    "Repeated occurrences mean the DT needs a reinforcement review by the utility."
)


def _number(text: str | None) -> float | None:
    """CSV cell to a finite float, or None for an empty, NaN or infinite cell."""
    if text is None or text.strip() == "":
        return None
    number = float(text)
    return round(number, 6) if math.isfinite(number) else None


def _boolean(text: str) -> bool:
    lowered = text.strip().lower()
    if lowered in {"true", "1"}:
        return True
    if lowered in {"false", "0"}:
        return False
    raise ValueError(f"not a boolean cell: {text!r}")


def _timestamp(text: str) -> datetime:
    t = datetime.fromisoformat(text.strip())
    if t.tzinfo is None:
        raise ValueError(f"timestamp {text!r} is naive; run outputs are tz-aware")
    return t


def _config_value(cfg: dict, *path: str) -> Any:
    """Read ``cfg[path...]`` and unwrap the ``{"value": ...}`` leaf used by the resolved config."""
    node: Any = cfg
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node.get("value") if isinstance(node, dict) and "value" in node else node


def _read_steps(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _read_events(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _step(row: dict[str, str]) -> dict[str, Any]:
    raw = _number(row.get("headroom_kva"))
    applied = _number(row.get("headroom_kva_applied"))
    return {
        "t": _timestamp(row["timestamp"]).isoformat(),
        "kva_cap": applied if applied is not None else raw,
        "kva_cap_thermal": raw,
        "forecast_kva": {q: _number(row.get(f"fc_{q}_kva")) for q in ("p10", "p50", "p90")},
        "thermal": {
            "hot_spot_c": _number(row.get("hot_spot_c")),
            "top_oil_c": _number(row.get("top_oil_c")),
            "estimated": True,
        },
        "binding_constraint": (row.get("binding_constraint") or "none").strip() or "none",
        "supply_available": _boolean(row["supply_available"]),
        "heat_alert": _boolean(row.get("heat_alert") or "False"),
    }


def _explain(event_type: str, payload: dict[str, Any]) -> tuple[str | None, str, str]:
    """Return (code, action_required, explanation) for one published run event."""
    if event_type == "ESCALATION":
        code = payload.get("code")
        message = str(payload.get("message") or "escalation raised by the controller")
        if code == "INSUFFICIENT_FLEX":
            text = f"{message}. {INSUFFICIENT_FLEX_NOTE}"
            actual, cap = payload.get("actual_kva"), payload.get("headroom_kva")
            if isinstance(actual, int | float) and isinstance(cap, int | float):
                text += f" Realised {actual:.1f} kVA against a cap of {cap:.1f} kVA."
            return code, "reinforcement_review", text
        return code, "operator_review", f"{code or 'ESCALATION'}: {message}."
    if event_type == "HEAT_ALERT":
        factor = payload.get("headroom_factor")
        level = payload.get("level")
        text = f"Heat-alert day (level {level}, source {payload.get('source')})"
        if isinstance(factor, int | float):
            text += f": the kVA cap is the thermal headroom times {factor:g} on alert steps"
        return None, "shed_or_shift_request", text + "."
    if event_type == "OUTAGE_START":
        return None, "operator_review", f"Upstream supply interrupted ({payload.get('duration_min')} min)."
    if event_type == "OUTAGE_END":
        return None, "none", "Upstream supply restored."
    if event_type == "COMMS_LOSS":
        return (
            "COMMS_LOSS",
            "operator_review",
            f"Communications {payload.get('state')} (scope {payload.get('scope')}); "
            "the controller keeps deciding locally.",
        )
    if event_type == "OPTIMISER_FALLBACK":
        reason = payload.get("reason") or ("injected optimiser timeout" if payload.get("injected") else "")
        return "OPTIMISER_FALLBACK", "operator_review", f"Optimiser fallback plan used ({reason})."
    if event_type == "METER_FAULT":
        return None, "operator_review", f"DT meter reading missing; handling: {payload.get('handling')}."
    return None, "none", f"Run event {event_type}."


def _event(record: dict[str, Any]) -> dict[str, Any]:
    event_type = str(record["type"])
    payload = dict(record.get("payload") or {})
    code, action, explanation = _explain(event_type, payload)
    details = {k: v for k, v in payload.items() if k not in {"code", "message"}}
    out = {
        "t": _timestamp(record["t"]).isoformat(),
        "type": event_type,
        "category": EVENT_CATEGORIES.get(event_type, "other"),
        "code": code,
        "action_required": action,
        "explanation": explanation,
    }
    if details:
        out["details"] = details
    return out


def build_message(
    run_dir: str | Path,
    *,
    start: str | datetime | None = None,
    steps: int | None = None,
    generator_git_sha: str | None = None,
) -> dict[str, Any]:
    """Build the PROPOSED DT constraint message from the run output directory ``run_dir``.

    ``start`` (ISO 8601 with offset, or an aware datetime) selects the first step; default the first row.
    ``steps`` limits the number of 15-minute steps; default all remaining rows. ``generator_git_sha`` is
    recorded as given (the CLI fills it from git). Raises ValueError when the window is empty or the run
    does not state whether its loads are synthetic.
    """
    root = Path(run_dir)
    manifest_bytes = (root / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    rows = _read_steps(root / "timeseries.csv")
    events = _read_events(root / "events.jsonl")

    if start is not None:
        start_t = start if isinstance(start, datetime) else _timestamp(start)
        rows = [r for r in rows if _timestamp(r["timestamp"]) >= start_t]
    if steps is not None:
        if steps < 1:
            raise ValueError(f"steps must be at least 1, got {steps}")
        rows = rows[:steps]
    if not rows:
        raise ValueError(f"no timeseries rows in the requested window of {root}")

    synthetic = summary.get("synthetic_loads")
    if synthetic is None:
        synthetic = next(
            (e["payload"].get("synthetic_loads") for e in events if e.get("type") == "BLOCK_START"), None
        )
    if not isinstance(synthetic, bool):
        raise ValueError(f"{root}: run does not record synthetic_loads; refusing to guess")

    step_records = [_step(r) for r in rows]
    window_start = _timestamp(rows[0]["timestamp"])
    window_end = _timestamp(rows[-1]["timestamp"]) + timedelta(minutes=STEP_MINUTES)

    published: list[dict[str, Any]] = []
    excluded: dict[str, int] = {}
    for record in events:
        t = _timestamp(record["t"])
        if not window_start <= t < window_end:
            continue
        if record["type"] in EXCLUDED_EVENT_TYPES:
            excluded[record["type"]] = excluded.get(record["type"], 0) + 1
        else:
            published.append(_event(record))
    published.sort(key=lambda e: _timestamp(e["t"]))

    cfg = manifest.get("resolved_config") or {}
    scenario = manifest.get("scenario") or {}
    forecaster = scenario.get("forecaster") if isinstance(scenario, dict) else None
    rating = _config_value(cfg, "transformer", "rating_kva")
    if rating is None:
        raise ValueError(f"{root}: manifest has no transformer.rating_kva")
    dt = {
        "id": str(_config_value(cfg, "transformer", "id") or scenario.get("variant") or "unknown"),
        "rating_kva": float(rating),
        "hv_kv": _config_value(cfg, "transformer", "hv_kv"),
        "lv_kv": _config_value(cfg, "transformer", "lv_kv"),
        "cooling": _config_value(cfg, "transformer", "cooling"),
        "vector_group": _config_value(cfg, "transformer", "vector_group"),
        "thermal_profile": _config_value(cfg, "transformer", "thermal_profile"),
    }
    provenance = {
        "generator": GENERATOR,
        "generator_git_sha": generator_git_sha,
        "run_git_sha": manifest.get("git_sha"),
        "run_git_dirty": manifest.get("git_dirty"),
        "run_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "config_sha256": manifest.get("config_sha256"),
        "run_id": root.resolve().name,
        "scenario": scenario.get("name") if isinstance(scenario, dict) else None,
        "controller": manifest.get("controller"),
        "forecaster": forecaster.get("name") if isinstance(forecaster, dict) else forecaster,
        "seed": manifest.get("seed"),
        "synthetic_loads": synthetic,
        "base_load_source": summary.get("base_load_source"),
        "load_label": summary.get("load_label"),
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "message_type": "dt_constraint",
        "status": "PROPOSED",
        "dt": dt,
        "issued_at": window_start.isoformat(),
        "horizon": {
            "step_minutes": STEP_MINUTES,
            "n_steps": len(step_records),
            "start": window_start.isoformat(),
            "end": window_end.isoformat(),
            "basis": "rolling_t0",
        },
        "thermal_state_basis": THERMAL_BASIS,
        "steps": step_records,
        "events": published,
        "excluded_event_counts": dict(sorted(excluded.items())),
        "provenance": provenance,
    }


def exporter_git_sha() -> str | None:
    """git HEAD of the checkout this module lives in, or None when git or the repository is unavailable."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    sha = out.stdout.strip()
    return sha or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export the PROPOSED DT constraint message from a run.")
    parser.add_argument("run_dir", type=Path, help="run output directory (timeseries.csv, events.jsonl, ...)")
    parser.add_argument("-o", "--out", type=Path, required=True, help="output JSON path")
    parser.add_argument("--start", help="first step, ISO 8601 with offset (default: first row)")
    parser.add_argument("--steps", type=int, help="number of 15-minute steps (default: all remaining)")
    args = parser.parse_args(argv)
    message = build_message(
        args.run_dir, start=args.start, steps=args.steps, generator_git_sha=exporter_git_sha()
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(message, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    capped = sum(s["kva_cap"] is not None for s in message["steps"])
    print(
        f"wrote {args.out}: {message['horizon']['n_steps']} steps ({capped} with a kVA cap), "
        f"{len(message['events'])} events, synthetic_loads={message['provenance']['synthetic_loads']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
