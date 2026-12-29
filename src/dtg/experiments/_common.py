"""Shared grid, CSV, hashing and package metadata helpers for experiment runners."""

from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import io
import math
from collections.abc import Mapping, Sequence
from typing import Any

from dtg.experiments.version import RESULTS_VERSION

THREAD_ENV = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)


def cell_text(value: Any) -> str:
    """Format one scalar cell deterministically for CSV tables."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return "" if math.isnan(value) else repr(value)
    if value is None:
        return ""
    return str(value)


def csv_text(header: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """Render deterministic LF-terminated CSV text from header and rows."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(list(header))
    writer.writerows([[cell_text(value) for value in row] for row in rows])
    return buffer.getvalue()


def package_version(name: str) -> str:
    """Return installed distribution version or ``'not installed'``."""
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


def text_sha256(text: str) -> str:
    """Return lowercase hex SHA-256 of UTF-8 encoded text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def release_version_from_sources(manifests: Sequence[Mapping[str, Any]]) -> str | None:
    """Return ``RESULTS_VERSION`` only when every anchor source manifest carries that release label."""
    if not manifests:
        return None
    versions = {manifest.get("results_version") for manifest in manifests}
    return RESULTS_VERSION if versions == {RESULTS_VERSION} else None


def count_fallback_events(events: Sequence[Any]) -> int:
    """Count non-ignored optimiser fallback events, deduplicating paired records at the same step."""
    count = 0
    seen_steps: set[Any] = set()
    for event in events:
        etype = getattr(event, "type", None)
        payload = getattr(event, "payload", None)
        if isinstance(payload, Mapping) and payload.get("ignored") is True:
            continue
        is_fallback = etype == "OPTIMISER_FALLBACK" or (
            etype == "ESCALATION"
            and isinstance(payload, Mapping)
            and payload.get("code") == "OPTIMISER_FALLBACK"
        )
        if not is_fallback:
            continue
        step_t = getattr(event, "t", None)
        if step_t is None:
            count += 1
        elif step_t not in seen_steps:
            seen_steps.add(step_t)
            count += 1
    return count
