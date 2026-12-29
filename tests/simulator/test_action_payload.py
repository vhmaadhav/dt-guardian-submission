"""The ACTION payload is a structured contract: metrics (#53) and why-cards read fields, not prose."""

import json

import pandas as pd

from dtg.dispatch.assets import Tier
from dtg.dispatch.types import Action, ActionKind, WhyRecord
from dtg.schema import TZ
from dtg.simulator.events import ACTION, Event
from dtg.simulator.run import action_payload

T = pd.Timestamp("2025-05-15 21:00", tz=TZ)


def make_action(kind: ActionKind = ActionKind.CURTAIL, tier: Tier = Tier.T2) -> Action:
    why = WhyRecord(
        load_id="HH-001-AC",
        tier=tier,
        reason="thermal headroom / ageing budget; full opt-in circuit",
        kva_impact=-1.2,
        requirement=None,
        burden_min_today=0.0,
        tier_median_min=0.0,
        deadline_met=None,
    )
    return Action(T, "HH-001-AC", kind, 1.5, why)


def test_action_payload_has_structured_tier_and_realised_kw():
    payload = action_payload(make_action(), 1.2)
    assert payload["load_id"] == "HH-001-AC"
    assert payload["kind"] == "curtail"
    assert payload["tier"] == "T2"
    assert isinstance(payload["tier"], str)
    assert payload["realised_kw"] == 1.2
    assert "T2" in payload["why"]  # the existing prose field is kept unchanged


def test_action_payload_survives_jsonl_round_trip():
    payload = action_payload(make_action(), 1.2)
    encoded = Event(T, ACTION, payload).to_json()
    assert json.loads(encoded)["payload"]["tier"] == "T2"
    assert Event.from_json(encoded).payload == payload
