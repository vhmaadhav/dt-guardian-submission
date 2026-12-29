"""Plant battery topology: discharge caps for critical_bus and lv_busbar, export, and outage behaviour."""

import copy

import pytest
from crafted_world import INDEX, crafted

from dtg.config import load_assumptions
from dtg.dispatch.assets import BESS_CRITICAL_BUS, BESS_LV_BUSBAR, Bess, Tier
from dtg.dispatch.types import Action, ActionKind, WhyRecord
from dtg.simulator.plant import bess_from_config
from dtg.simulator.run import run_scenario

T = INDEX[0]  # 12:00: gross load 15.9 kW, critical demand 5 kW, no EV or pump draw


def _battery(topology, allow_export=False, soc=0.9):
    return Bess("BESS", 100.0, 50.0, 0.1, 0.95, 0.95, 0.95, soc, topology=topology, allow_export=allow_export)


def _discharge(kw):
    why = WhyRecord("BESS", Tier.T3, "test", 0.0, None, 0.0, 0.0, None)
    return Action(T, "BESS", ActionKind.BESS_DISCHARGE, kw, why)


def _step(topology, kw, *, allow_export=False, pv_kw=0.0, supply=True):
    loadset, plant = crafted(bess=_battery(topology, allow_export))
    actions = [] if kw is None else [_discharge(kw)]
    return plant.step(T, actions, supply, pv_kw=pv_kw)


def test_topology_must_be_known():
    with pytest.raises(ValueError, match="topology"):
        Bess("BESS", 100.0, 50.0, 0.1, 0.95, 0.95, 0.95, 0.9, topology="grid")


def test_config_defaults_are_critical_bus_without_export():
    cfg = copy.deepcopy(load_assumptions())
    assert bess_from_config(cfg) is None  # 0 kWh default: no battery
    cfg["bess"]["energy_kwh"]["value"] = 100
    battery = bess_from_config(cfg)
    assert battery.topology == BESS_CRITICAL_BUS
    assert battery.allow_export is False
    cfg["bess"]["topology"]["value"] = BESS_LV_BUSBAR
    assert bess_from_config(cfg).topology == BESS_LV_BUSBAR


def test_critical_bus_discharge_is_capped_at_critical_demand():
    result = _step(BESS_CRITICAL_BUS, 50.0)
    assert result.bess_p_kw == pytest.approx(5.0)
    assert result.dt_p_kw == pytest.approx(15.9 - 5.0)
    assert any("clipped" in note for note in result.notes)


def test_busbar_discharge_offsets_any_load_but_never_takes_net_import_below_zero():
    result = _step(BESS_LV_BUSBAR, 50.0)
    assert result.bess_p_kw == pytest.approx(15.9)  # the whole gross load
    assert result.dt_p_kw == pytest.approx(0.0)


def test_busbar_discharge_is_bounded_by_net_load_after_pv():
    result = _step(BESS_LV_BUSBAR, 50.0, pv_kw=10.0)
    assert result.bess_p_kw == pytest.approx(5.9)  # gross 15.9 minus PV 10
    assert result.dt_p_kw - 10.0 == pytest.approx(0.0)  # net DT import is zero


def test_busbar_export_removes_the_cap():
    result = _step(BESS_LV_BUSBAR, 50.0, allow_export=True)
    assert result.bess_p_kw == pytest.approx(50.0)
    assert result.dt_p_kw < 0  # exports


def test_charging_is_unchanged_by_topology():
    charge = Action(
        T, "BESS", ActionKind.BESS_CHARGE, 20.0, WhyRecord("BESS", Tier.T3, "t", 0.0, None, 0.0, 0.0, None)
    )
    for topology in (BESS_CRITICAL_BUS, BESS_LV_BUSBAR):
        _, plant = crafted(bess=_battery(topology, soc=0.5))
        result = plant.step(T, [charge], True)
        assert result.bess_p_kw == pytest.approx(-20.0)
        assert result.dt_p_kw == pytest.approx(15.9 + 20.0)


@pytest.mark.parametrize("topology", [BESS_CRITICAL_BUS, BESS_LV_BUSBAR])
def test_outage_islands_the_critical_bus_in_both_topologies(topology):
    result = _step(topology, None, supply=False)
    assert result.bess_p_kw == pytest.approx(5.0)  # serves the critical clinic only
    assert result.critical_served_kw == pytest.approx(5.0)
    assert result.dt_p_kw == pytest.approx(0.0)  # no DT import during the outage
    assert result.p_kw.sum() == pytest.approx(5.0)  # the other loads are off


def test_outage_result_is_identical_for_both_topologies():
    a = _step(BESS_CRITICAL_BUS, None, supply=False)
    b = _step(BESS_LV_BUSBAR, None, supply=False)
    assert a.bess_p_kw == pytest.approx(b.bess_p_kw)
    assert a.critical_unserved_kw == pytest.approx(b.critical_unserved_kw)


def test_busbar_scenario_protects_the_critical_bus_through_outages():
    result = run_scenario("scenarios/outage_2h_busbar.yaml", write=False)
    assert result.summary["critical_unserved_kwh"] == pytest.approx(0.0)
    assert (result.timeseries["bess_p_kw"] > 0).any()
