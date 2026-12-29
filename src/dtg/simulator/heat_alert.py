"""Heat-alert input adapter (#97): manual dates from a scenario YAML or a local CSV file.

The signal is *manual or file only*. There is no network call, no IMD API and no forecast-derived
alert in this module: an operator (or a scenario author) states which local dates are under a heat
alert and why. The controller then sees a boolean per-step signal on
:attr:`dtg.dispatch.types.Signals.heat_alert`.

Alert levels are the three IMD/NDMA colour codes ``yellow``, ``orange`` and ``red``. The Lucknow
City Heat Action Plan 2025 also defines a fourth "extreme red" percentile tier; this adapter folds
that tier into ``red`` and documents the mapping in ``docs/heat-resilience.md``.

Scenario YAML::

    heat_alert:
      dates: ["2024-05-28", "2024-05-29"]
      level: "red"
      source: "manual — Lucknow City Heat Action Plan 2025 May threshold"
    heat_alert_file: scenarios/heat_alert_2024.csv   # optional, date,level rows

Every date is parsed and deduplicated. A repeated date takes the more severe level. ``source`` is
required and must be explicit text; it is copied into the run manifest so a result can always be
traced to the human input that produced it. Relative file paths are resolved against the repository
root (tests pass ``root=`` explicitly).

No generated value in this module is field data. It selects simulated days; it does not assert that
an agency issued an alert for those days.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from dtg.config import repo_root

LEVELS: tuple[str, ...] = ("yellow", "orange", "red")
SEVERITY: dict[str, int] = {"yellow": 1, "orange": 2, "red": 3}
_BLOCK_KEYS = frozenset({"dates", "level", "source"})
_FILE_COLUMNS = ("date", "level")


def _parse_date(text: Any, where: str) -> date:
    if not isinstance(text, str):
        raise ValueError(f"{where}: date must be an ISO string, got {type(text).__name__}")
    value = text.strip()
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{where}: invalid date {text!r}; expected YYYY-MM-DD") from None
    if parsed.isoformat() != value:
        raise ValueError(f"{where}: date must be ISO YYYY-MM-DD, got {text!r}")
    return parsed


def _parse_level(text: Any, where: str) -> str:
    if not isinstance(text, str):
        raise ValueError(f"{where}: level must be text, got {type(text).__name__}")
    value = text.strip().lower()
    if value not in SEVERITY:
        raise ValueError(f"{where}: unknown heat-alert level {text!r}; expected one of {list(LEVELS)}")
    return value


def _merge(levels: dict[date, str], day: date, level: str) -> None:
    """Record one date, keeping the more severe level when a date is repeated."""
    current = levels.get(day)
    if current is None or SEVERITY[level] > SEVERITY[current]:
        levels[day] = level


@dataclass(frozen=True)
class HeatAlert:
    """Validated manual heat-alert dates for one run. See the module docstring.

    ``levels`` maps every alert date to one of :data:`LEVELS`. ``source`` is the explicit operator
    text that selected the dates; ``file`` records the CSV path when the dates came from a file.
    """

    dates: tuple[date, ...]
    levels: dict[date, str] = field(repr=False)
    source: str
    file: str | None = None

    def __post_init__(self) -> None:
        if not self.dates:
            raise ValueError("heat_alert: at least one date is required")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("heat_alert: source must be explicit text")
        if set(self.levels) != set(self.dates):
            raise ValueError("heat_alert: every date needs exactly one level")
        for day, level in self.levels.items():
            if level not in SEVERITY:
                raise ValueError(f"heat_alert: unknown level {level!r} for {day}")

    def level_for(self, day: date) -> str | None:
        """Alert level for one local date, or None when the date is not an alert day."""
        return self.levels.get(day)

    def mask(self, index: pd.DatetimeIndex) -> np.ndarray:
        """Boolean per-step mask aligned with ``index`` (True on every step of an alert day)."""
        days = index.normalize()
        return np.asarray([day.date() in self.levels for day in days], dtype=bool)

    def dates_outside(self, index: pd.DatetimeIndex) -> list[str]:
        """Alert dates that the run index does not cover, as ISO strings (a scenario warning, not silent)."""
        covered = {day.date() for day in index.normalize()}
        return [day.isoformat() for day in self.dates if day not in covered]

    def manifest(self) -> dict[str, Any]:
        """JSON-native description for the run manifest (dates, levels, source, file)."""
        return {
            "configured": True,
            "dates": [day.isoformat() for day in self.dates],
            "levels": {day.isoformat(): self.levels[day] for day in self.dates},
            "source": self.source,
            "file": self.file,
        }


def _read_alert_file(path: Path) -> dict[date, str]:
    if not path.is_file():
        raise ValueError(f"heat_alert_file: file not found: {path}")
    with path.open(encoding="utf-8", newline="") as handle:
        rows = [row for row in csv.reader(handle) if any(cell.strip() for cell in row)]
    if not rows:
        raise ValueError(f"heat_alert_file: {path} is empty")
    header = tuple(cell.strip().lower() for cell in rows[0])
    if header != _FILE_COLUMNS:
        raise ValueError(f"heat_alert_file: {path} header must be 'date,level', got {','.join(rows[0])!r}")
    levels: dict[date, str] = {}
    for number, row in enumerate(rows[1:], start=2):
        if len(row) != len(_FILE_COLUMNS):
            raise ValueError(f"heat_alert_file: {path}:{number}: expected 2 columns, got {len(row)}")
        day = _parse_date(row[0], f"heat_alert_file: {path}:{number}")
        level = _parse_level(row[1], f"heat_alert_file: {path}:{number}")
        _merge(levels, day, level)
    if not levels:
        raise ValueError(f"heat_alert_file: {path} has a header but no alert rows")
    return levels


def parse_heat_alert(spec: Mapping[str, Any], *, root: str | Path | None = None) -> HeatAlert | None:
    """Build a :class:`HeatAlert` from a scenario mapping, or None when no alert is configured.

    ``spec`` is the scenario YAML mapping. ``root`` resolves a relative ``heat_alert_file`` (default:
    the repository root). Missing keys mean "no alert configured", which is the default-off path.
    Unknown keys, malformed dates, unknown levels, an empty date list and a missing ``source`` raise
    ``ValueError`` rather than being ignored.
    """
    block = spec.get("heat_alert")
    file_ref = spec.get("heat_alert_file")
    if block is None and file_ref is None:
        return None
    if block is not None and not isinstance(block, Mapping):
        raise ValueError("heat_alert: expected a mapping with dates/source/level")
    options = dict(block or {})
    unknown = set(options) - _BLOCK_KEYS
    if unknown:
        raise ValueError(f"heat_alert: unknown keys {sorted(unknown)}; allowed {sorted(_BLOCK_KEYS)}")
    source = options.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("heat_alert: source must be explicit text (for example 'manual — IMD red alert')")

    levels: dict[date, str] = {}
    inline_dates = options.get("dates", [])
    if not isinstance(inline_dates, (list, tuple)):
        raise ValueError("heat_alert: dates must be a list of YYYY-MM-DD strings")
    inline_level = options.get("level")
    if inline_dates:
        if inline_level is None:
            raise ValueError("heat_alert: inline dates require an explicit level")
        default_level = _parse_level(inline_level, "heat_alert")
        for item in inline_dates:
            _merge(levels, _parse_date(item, "heat_alert"), default_level)

    file_text: str | None = None
    if file_ref is not None:
        if not isinstance(file_ref, str) or not file_ref.strip():
            raise ValueError("heat_alert_file: expected a non-empty path string")
        base = repo_root() if root is None else Path(root)
        path = Path(file_ref)
        if not path.is_absolute():
            path = base / path
        for day, level in _read_alert_file(path).items():
            _merge(levels, day, level)
        file_text = str(file_ref)

    if not levels:
        raise ValueError("heat_alert: at least one alert date is required")
    ordered = tuple(sorted(levels))
    return HeatAlert(
        dates=ordered,
        levels={day: levels[day] for day in ordered},
        source=source.strip(),
        file=file_text,
    )
