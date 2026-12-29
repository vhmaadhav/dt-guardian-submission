"""Small hand-built loadset shared by the baseline and registry tests (not a test module).

One day of 15-minute steps from 12:00 on 15 May 2025: a T0 clinic on the critical bus, a T2 behavioural
household, three opt-in AC circuits (T2 consenting, T1 consenting, T2 non-consenting), two EV sessions and
one pump with a BAU evening run. Every value is a fixed test input, not simulator data.
"""

from datetime import time

import numpy as np
import pandas as pd

from dtg.dispatch.assets import ControlLevel, FlexLoad, Tier
from dtg.schema import STEP, TZ
from dtg.simulator.loads import META_COLUMNS, LoadSet
from dtg.simulator.plant import Plant

INDEX = pd.date_range("2025-05-15 12:00", periods=96, freq=STEP, tz=TZ)
STEP_H = 0.25
PROTECTED = {"CLINIC", "HH-001", "HH-004-AC", "HH-005-AC"}  # T0, behavioural, T1 and non-consenting


def _ts(text):
    return pd.Timestamp(text, tz=TZ)


def _ev_bau(index, arrival, departure, need, charger):
    """Uncontrolled session draw: full charger power from arrival until the need is met or departure."""
    out = np.zeros(len(index))
    remaining = need
    for k, t in enumerate(index):
        if arrival <= t < departure and remaining > 1e-9:
            kw = min(charger, remaining / STEP_H)
            out[k] = kw
            remaining -= kw * STEP_H
    return out


def crafted(ev2_need=4.0, bess=None, base_kw=0.0):
    """Loads: T0 clinic (critical bus), T2 behavioural, T2 opt-in AC, T1 opt-in AC (consenting),
    T2 opt-in AC without consent, two EV sessions and one pump with a BAU evening run.

    ``base_kw`` adds a constant uncontrolled bulk load (for thermal loading), and the function returns
    ``(loadset, plant)`` with ``bess`` attached to the plant when given.
    """
    index = INDEX
    ev1 = FlexLoad(
        id="EV-01/2025-05-15",
        load_class="ev_charger",
        feeder="F2",
        phase="ABC",
        tier=Tier.T3,
        control=ControlLevel.DIRECT,
        consent=True,
        p_max_kw=1.25,
        pf=0.95,
        energy_need_kwh=5.0,
        energy_capacity_kwh=6.0,
        earliest=_ts("2025-05-15 19:00"),
        deadline=_ts("2025-05-16 07:00"),
    )
    ev2 = FlexLoad(
        id="EV-02/2025-05-15",
        load_class="ev_charger",
        feeder="F2",
        phase="ABC",
        tier=Tier.T3,
        control=ControlLevel.DIRECT,
        consent=True,
        p_max_kw=1.0,
        pf=0.95,
        energy_need_kwh=ev2_need,
        energy_capacity_kwh=6.0,
        earliest=_ts("2025-05-15 19:30"),
        deadline=_ts("2025-05-16 08:00"),
    )
    pump = FlexLoad(
        id="PUMP-1",
        load_class="pump",
        feeder="F3",
        phase="ABC",
        tier=Tier.T3,
        control=ControlLevel.DIRECT,
        consent=True,
        p_max_kw=3.7,
        pf=0.8,
        daily_run_h=4.0,
        window=(time(5, 0), time(22, 0)),
    )

    def ac(circuit_id, tier, consent, kw):
        return FlexLoad(
            id=circuit_id,
            load_class="household_ac_opt_in",
            feeder="F1",
            phase="A",
            tier=tier,
            control=ControlLevel.OPT_IN,
            consent=consent,
            p_max_kw=kw,
            pf=0.9,
            max_curtail_continuous_min=30,
            max_curtail_daily_min=90,
        )

    flex = [
        ev1,
        ev2,
        pump,
        ac("HH-002-AC", Tier.T2, True, 1.9),
        ac("HH-003-AC", Tier.T2, True, 2.0),
        ac("HH-004-AC", Tier.T1, True, 2.0),
        ac("HH-005-AC", Tier.T2, False, 2.0),
    ]
    # id -> (BAU kW series, pf, tier, control, consent, critical_bus, max kW, load class)
    series = {
        "CLINIC": (np.full(96, 5.0), 0.9, "T0", "behavioural", False, True, 5.0, "clinic"),
        "HH-001": (np.full(96, 3.0), 0.95, "T2", "behavioural", False, False, 3.0, "household"),
        "EV-01": (
            _ev_bau(index, ev1.earliest, ev1.deadline, 5.0, 1.25),
            0.95,
            "T3",
            "direct",
            True,
            False,
            1.25,
            "ev_charger",
        ),
        "EV-02": (
            _ev_bau(index, ev2.earliest, ev2.deadline, ev2_need, 1.0),
            0.95,
            "T3",
            "direct",
            True,
            False,
            1.0,
            "ev_charger",
        ),
        "PUMP-1": (
            np.where((index.hour >= 18) & (index.hour < 22) & (index.day == 15), 3.7, 0.0),
            0.8,
            "T3",
            "direct",
            True,
            False,
            3.7,
            "pump",
        ),
        "HH-002-AC": (np.full(96, 1.9), 0.9, "T2", "opt_in", True, False, 1.9, "household_ac_opt_in"),
        "HH-003-AC": (np.full(96, 2.0), 0.9, "T2", "opt_in", True, False, 2.0, "household_ac_opt_in"),
        "HH-004-AC": (np.full(96, 2.0), 0.9, "T1", "opt_in", True, False, 2.0, "household_ac_opt_in"),
        "HH-005-AC": (np.full(96, 2.0), 0.9, "T2", "opt_in", False, False, 2.0, "household_ac_opt_in"),
    }
    if base_kw > 0:  # uncontrolled bulk load, to reach a thermally meaningful loading
        series["HH-BASE"] = (
            np.full(96, base_kw),
            0.95,
            "T2",
            "behavioural",
            False,
            False,
            base_kw,
            "household",
        )
    p = pd.DataFrame({k: v[0] for k, v in series.items()}, index=index)
    q = pd.DataFrame({k: v[0] * np.tan(np.arccos(v[1])) for k, v in series.items()}, index=index)
    meta = pd.DataFrame(
        [
            {
                "id": k,
                "load_class": v[7],
                "feeder": "F1",
                "phase": "A",
                "tier": v[2],
                "control": v[3],
                "consent": v[4],
                "p_max_kw": v[6],
                "pf": v[1],
                "critical_bus": v[5],
                "vulnerable": False,
            }
            for k, v in series.items()
        ],
        columns=list(META_COLUMNS),
    )
    loadset = LoadSet(p_kw=p, q_kvar=q, meta=meta, ev_requests=pd.DataFrame(), flex_loads=flex)
    return loadset, Plant(loadset, bess)
