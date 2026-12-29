from datetime import time

import pandas as pd
import pytest

from dtg.dispatch.assets import Bess, ControlLevel, FlexLoad, Tier
from dtg.schema import TZ


def _load(**overrides) -> FlexLoad:
    base = dict(
        id="ev-01",
        load_class="ev_charger",
        feeder="F2",
        phase="ABC",
        tier=Tier.T3,
        control=ControlLevel.DIRECT,
        consent=True,
        p_max_kw=1.25,
        pf=0.95,
    )
    base.update(overrides)
    return FlexLoad(**base)


def test_tier_ordering_and_values():
    assert [int(t) for t in Tier] == [0, 1, 2, 3]
    assert Tier.T0 < Tier.T3


def test_control_levels():
    assert {c.name for c in ControlLevel} == {"DIRECT", "OPT_IN", "BEHAVIOURAL"}


def test_valid_flex_load_with_optional_fields():
    load = _load(
        energy_need_kwh=5.0,
        earliest=pd.Timestamp("2026-10-21 19:00", tz=TZ),
        deadline=pd.Timestamp("2026-10-22 07:00", tz=TZ),
        window=(time(5, 0), time(22, 0)),
    )
    assert load.energy_need_kwh == 5.0
    assert load.window == (time(5, 0), time(22, 0))


@pytest.mark.parametrize("pf", [0.0, -0.1, 1.01])
def test_pf_must_be_in_zero_one(pf):
    with pytest.raises(ValueError, match="pf"):
        _load(pf=pf)


def test_pf_of_one_is_allowed():
    assert _load(pf=1.0).pf == 1.0


@pytest.mark.parametrize("p_max", [0.0, -1.0])
def test_p_max_must_be_positive(p_max):
    with pytest.raises(ValueError, match="p_max_kw"):
        _load(p_max_kw=p_max)


def test_deadline_must_be_after_earliest():
    t = pd.Timestamp("2026-10-21 19:00", tz=TZ)
    with pytest.raises(ValueError, match="deadline"):
        _load(earliest=t, deadline=t)
    with pytest.raises(ValueError, match="deadline"):
        _load(earliest=t, deadline=t - pd.Timedelta("1h"))


def test_invalid_feeder_and_phase_raise():
    with pytest.raises(ValueError, match="feeder"):
        _load(feeder="F4")
    with pytest.raises(ValueError, match="phase"):
        _load(phase="D")


@pytest.mark.parametrize(
    ("control", "consent", "expected"),
    [
        (ControlLevel.DIRECT, True, True),
        (ControlLevel.DIRECT, False, False),
        (ControlLevel.OPT_IN, True, True),
        (ControlLevel.OPT_IN, False, False),
        (ControlLevel.BEHAVIOURAL, True, False),
        (ControlLevel.BEHAVIOURAL, False, False),
    ],
)
def test_controllable(control, consent, expected):
    assert _load(control=control, consent=consent).controllable is expected


def test_flex_load_is_frozen():
    load = _load()
    with pytest.raises(AttributeError):
        load.consent = False  # type: ignore[misc]


def test_bess_valid_and_soc_mutable():
    bess = Bess(
        id="bess-01",
        energy_kwh=100.0,
        p_max_kw=50.0,
        soc_min=0.1,
        soc_max=0.9,
        eta_charge=0.95,
        eta_discharge=0.95,
        soc=0.5,
    )
    bess.soc = 0.6
    assert bess.soc == 0.6


@pytest.mark.parametrize("soc", [0.05, 0.95])
def test_bess_soc_outside_limits_raises(soc):
    with pytest.raises(ValueError, match="soc"):
        Bess(
            id="bess-01",
            energy_kwh=100.0,
            p_max_kw=50.0,
            soc_min=0.1,
            soc_max=0.9,
            eta_charge=0.95,
            eta_discharge=0.95,
            soc=soc,
        )


def test_bess_efficiency_out_of_range_raises():
    with pytest.raises(ValueError, match="efficiencies"):
        Bess(
            id="bess-01",
            energy_kwh=100.0,
            p_max_kw=50.0,
            soc_min=0.1,
            soc_max=0.9,
            eta_charge=1.2,
            eta_discharge=0.95,
            soc=0.5,
        )
