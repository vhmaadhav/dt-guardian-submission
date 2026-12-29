import pandas as pd
import pytest

from dtg.dispatch.assets import ControlLevel, FlexLoad, Tier
from dtg.dispatch.types import Action, ActionKind, WhyRecord, check_actions
from dtg.schema import TZ

T = pd.Timestamp("2026-10-21 13:00", tz=TZ)


def _load(load_id: str, tier: Tier, control: ControlLevel, consent: bool) -> FlexLoad:
    return FlexLoad(
        id=load_id,
        load_class="test",
        feeder="F2",
        phase="ABC",
        tier=tier,
        control=control,
        consent=consent,
        p_max_kw=1.0,
        pf=0.9,
    )


LOADS = {
    "ev": _load("ev", Tier.T3, ControlLevel.DIRECT, True),
    "cooler": _load("cooler", Tier.T2, ControlLevel.OPT_IN, True),
    "ev_no_consent": _load("ev_no_consent", Tier.T3, ControlLevel.DIRECT, False),
    "household": _load("household", Tier.T2, ControlLevel.BEHAVIOURAL, True),
    "clinic": _load("clinic", Tier.T0, ControlLevel.DIRECT, True),
}


def _why(load_id: str, tier: Tier = Tier.T3) -> WhyRecord:
    return WhyRecord(
        load_id=load_id,
        tier=tier,
        reason="moved 21:15 to 13:00",
        kva_impact=-2.7,
        requirement="needs 8.4 kWh by 07:00",
        burden_min_today=0.0,
        tier_median_min=0.0,
        deadline_met=True,
    )


def _action(load_id: str, kind: ActionKind, tier: Tier = Tier.T3) -> Action:
    return Action(t=T, load_id=load_id, kind=kind, kw=-1.0, why=_why(load_id, tier))


def test_accepts_control_on_consenting_direct_load():
    check_actions([_action("ev", ActionKind.SHIFT), _action("cooler", ActionKind.CURTAIL)], LOADS)


def test_rejects_control_on_behavioural_load():
    with pytest.raises(ValueError, match="household"):
        check_actions([_action("household", ActionKind.CURTAIL, Tier.T2)], LOADS)


def test_rejects_control_on_load_without_consent():
    with pytest.raises(ValueError, match="ev_no_consent"):
        check_actions([_action("ev_no_consent", ActionKind.SHIFT)], LOADS)


def test_rejects_any_action_on_t0():
    with pytest.raises(ValueError, match="T0"):
        check_actions([_action("clinic", ActionKind.CURTAIL, Tier.T0)], LOADS)


def test_rejects_dr_request_on_t0():
    with pytest.raises(ValueError, match="T0"):
        check_actions([_action("clinic", ActionKind.DR_REQUEST, Tier.T0)], LOADS)


def test_accepts_dr_request_on_behavioural_load():
    check_actions([_action("household", ActionKind.DR_REQUEST, Tier.T2)], LOADS)


def test_accepts_dr_request_on_load_without_consent():
    check_actions([_action("ev_no_consent", ActionKind.DR_REQUEST)], LOADS)


def test_rejects_unknown_load():
    with pytest.raises(ValueError, match="unknown load"):
        check_actions([_action("ghost", ActionKind.SHIFT)], LOADS)


def test_bess_actions_skip_load_lookup():
    bess = Action(
        t=T,
        load_id="bess-01",
        kind=ActionKind.BESS_CHARGE,
        kw=10.0,
        why=WhyRecord("bess-01", Tier.T0, "solar surplus", 0.0, None, 0.0, 0.0, None),
    )
    check_actions([bess], LOADS)


def test_why_sentence_is_non_empty_and_names_load():
    sentence = _why("ev").sentence()
    assert sentence
    assert "ev" in sentence
    assert "T3" in sentence
    assert "deadline met" in sentence


def test_why_sentence_without_optional_fields():
    record = WhyRecord("cooler", Tier.T2, "curtailed", 1.5, None, 22.0, 21.0, None)
    sentence = record.sentence()
    assert "requirement" not in sentence
    assert "deadline" not in sentence
    assert sentence.startswith("cooler")
