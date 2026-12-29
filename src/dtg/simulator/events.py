"""Event log: typed events stored as JSON lines, one event per line.

Event types and (de)serialisation are defined in #11, and the scenario runner (#25) writes the
log. Timestamps are written as ISO 8601 with their UTC offset and read back in the project
timezone (``dtg.schema.TZ``). Payloads must already be JSON-native (str, int, float, bool, list,
dict, None).
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from dtg.schema import TZ

ACTION = "ACTION"
ESCALATION = "ESCALATION"
OUTAGE_START = "OUTAGE_START"
OUTAGE_END = "OUTAGE_END"
COMMS_LOSS = "COMMS_LOSS"
FORECAST = "FORECAST"


@dataclass(frozen=True)
class Event:
    t: pd.Timestamp
    type: str
    payload: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        """Serialise to one JSON object string. Raises ValueError for a naive timestamp."""
        if self.t.tzinfo is None:
            raise ValueError("event timestamp must be tz-aware")
        record = {"t": self.t.isoformat(), "type": self.type, "payload": self.payload}
        return json.dumps(record, sort_keys=True)

    @classmethod
    def from_json(cls, line: str) -> "Event":
        """Parse one JSON object string produced by :meth:`to_json`."""
        record = json.loads(line)
        return cls(
            t=pd.Timestamp(record["t"]).tz_convert(TZ),
            type=record["type"],
            payload=record["payload"],
        )


def write_jsonl(events: Iterable[Event], path: str | Path) -> None:
    """Write events to ``path``, one JSON object per line."""
    with Path(path).open("w", encoding="utf-8") as handle:
        for event in events:
            handle.write(event.to_json() + "\n")


def read_jsonl(path: str | Path) -> list[Event]:
    """Read events written by :func:`write_jsonl`, skipping blank lines."""
    with Path(path).open(encoding="utf-8") as handle:
        return [Event.from_json(line) for line in handle if line.strip()]
