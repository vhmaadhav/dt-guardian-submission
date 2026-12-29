"""Independent checks of the storage-only lower bound on critical energy lost."""

from dataclasses import replace
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dtg.dispatch.assets import Bess
from dtg.experiments.reserve_bound import minimum_eens_kwh


def _battery() -> Bess:
    return Bess(
        id="BESS",
        energy_kwh=10.0,
        p_max_kw=4.0,
        soc_min=0.2,
        soc_max=0.8,
        eta_charge=0.8,
        eta_discharge=0.5,
        soc=0.3,
    )


def test_no_storage_counts_only_outage_demand():
    assert minimum_eens_kwh([2, 100, 6], [False, True, False], None) == 2.0
    assert minimum_eens_kwh([], [], None) == 0.0


def test_short_recharge_gap_uses_both_efficiencies_and_preserves_inputs():
    battery = _battery()
    original = replace(battery)
    demand = np.array([8.0, 100.0, 8.0])
    supply = np.array([False, True, False])
    # Each outage needs 2 kWh. Initial usable energy delivers 0.5 kWh and
    # one intervening step adds only 4 * 0.25 * 0.8 * 0.5 = 0.4 kWh.
    assert minimum_eens_kwh(demand, supply, battery) == pytest.approx(3.1)
    assert battery == original
    np.testing.assert_array_equal(demand, [8.0, 100.0, 8.0])
    np.testing.assert_array_equal(supply, [False, True, False])


def test_power_limit_can_bind_even_when_energy_is_sufficient():
    full = replace(_battery(), soc=0.8)
    # The battery has 3 deliverable kWh but can supply only 1 kWh per step.
    assert minimum_eens_kwh([8, 0, 4], [False] * 3, full) == pytest.approx(1.0)


def test_grid_recharge_cannot_exceed_maximum_soc():
    full = replace(_battery(), soc=0.8)
    assert minimum_eens_kwh([4] * 5, [True] + [False] * 4, full) == pytest.approx(1.0)


def _enumerate_minimum(demand_kwh, supply, initial_kwh):
    """Try every signed integer change in storage, even voluntary outage rationing."""
    best = float("inf")
    for changes in product((-1, 0, 1), repeat=len(supply)):
        stored, missing = initial_kwh, 0
        for change, grid, need in zip(changes, supply, demand_kwh, strict=True):
            stored += change
            if not 0 <= stored <= 2:
                break
            if not grid:
                if not 0 <= -change <= need:
                    break
                missing += need + change
        else:
            best = min(best, missing)
    return best


def test_all_four_step_grid_patterns_match_exhaustive_dispatch():
    # 2 kWh capacity, 1 kWh/step power limit and unit efficiencies. Every
    # greedy transition is integral, so the enumerated set contains its path.
    demand_kwh = (2, 1, 0, 2)
    demand_kw = np.array(demand_kwh) * 4
    for initial in (0, 1, 2):
        battery = Bess("BESS", 2, 4, 0, 1, 1, 1, initial / 2)
        for supply in product((False, True), repeat=4):
            expected = _enumerate_minimum(demand_kwh, supply, initial)
            assert minimum_eens_kwh(demand_kw, supply, battery) == expected, (initial, supply)


def test_committed_outage_trace_has_two_full_and_two_partial_outages():
    fixtures = Path(__file__).resolve().parents[1] / "simulator" / "fixtures"
    trace = pd.read_csv(fixtures / "outage_6h_30kwh_busbar_battery_only_key.csv")
    demand = trace.critical_served_kw + trace.critical_unserved_kw
    battery = Bess("BESS", 30, 15, 0.1, 0.95, 0.95, 0.95, 0.9, topology="lv_busbar")
    # Midnight start/end split the stress schedule into 4, 6, 6 and 2 hours.
    # Each 18-hour grid gap is long enough for a full recharge. The last
    # outage needs only 16.027 kWh, less than one full usable charge.
    expected = (32.0727305965 - 22.8) + (47.9063603175 - 24.225) + (47.94038879025 - 24.225)
    actual = minimum_eens_kwh(demand, trace.supply_available, battery)
    assert actual == pytest.approx(expected, abs=1e-8)


@pytest.mark.parametrize(
    ("demand", "supply"),
    [
        ([1], [True, False]),
        ([[1]], [True]),
        ([1], [[True]]),
        ([-1], [True]),
        ([np.nan], [False]),
        ([np.inf], [False]),
        ([1], [np.nan]),
        ([1], ["False"]),
        ([1], [2]),
    ],
)
def test_invalid_traces_are_rejected_even_without_storage(demand, supply):
    with pytest.raises(ValueError):
        minimum_eens_kwh(demand, supply, None)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("energy_kwh", 0),
        ("energy_kwh", np.inf),
        ("p_max_kw", -1),
        ("p_max_kw", np.nan),
        ("soc", 0.99),
        ("soc_min", -0.1),
        ("soc_max", 1.1),
        ("eta_charge", 0),
        ("eta_discharge", 1.1),
    ],
)
def test_invalid_initial_battery_is_rejected(name, value):
    battery = _battery()
    setattr(battery, name, value)
    with pytest.raises(ValueError):
        minimum_eens_kwh([4], [False], battery)
