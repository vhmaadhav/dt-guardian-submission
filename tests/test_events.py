import pandas as pd
import pytest

from dtg.schema import TZ
from dtg.simulator.events import ACTION, FORECAST, OUTAGE_START, Event, read_jsonl, write_jsonl


def test_json_round_trip_preserves_tz():
    t = pd.Timestamp("2026-10-21 19:15", tz=TZ)
    event = Event(t=t, type=ACTION, payload={"load_id": "ev-01", "kw": -1.25})
    back = Event.from_json(event.to_json())
    assert back.t == t
    assert str(back.t.tz) == TZ
    assert back.type == ACTION
    assert back.payload == {"load_id": "ev-01", "kw": -1.25}


def test_to_json_writes_iso_with_offset():
    t = pd.Timestamp("2026-10-21 19:15", tz=TZ)
    assert "2026-10-21T19:15:00+05:30" in Event(t=t, type=FORECAST).to_json()


def test_naive_timestamp_rejected():
    with pytest.raises(ValueError, match="tz-aware"):
        Event(t=pd.Timestamp("2026-10-21 19:15"), type=FORECAST).to_json()


def test_jsonl_round_trip_keeps_order_and_tz(tmp_path):
    events = [
        Event(t=pd.Timestamp("2026-10-21 18:00", tz=TZ), type=OUTAGE_START, payload={"feeder": "F3"}),
        Event(t=pd.Timestamp("2026-10-21 18:15", tz=TZ), type=ACTION, payload={"kw": 1.0, "ok": True}),
        Event(t=pd.Timestamp("2026-10-21 18:30", tz=TZ), type=FORECAST, payload={}),
    ]
    path = tmp_path / "events.jsonl"
    write_jsonl(events, path)
    back = read_jsonl(path)
    assert back == events
    assert all(str(e.t.tz) == TZ for e in back)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 3
