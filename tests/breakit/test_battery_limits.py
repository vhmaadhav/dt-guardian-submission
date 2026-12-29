"""Break-it: battery limits and critical-bus behaviour (#59).

Documented behaviour:
* ``docs/technical-contract.md``, "Safety constraints": "SoC limits" and "Battery topology:
  protected transfer/isolation -> critical bus -> BESS + grid-forming PCS (simulated only)."
* ``docs/safety.md``:
    "The battery sits on the critical bus, never exports, never discharges more than critical
    demand, and cannot charge and discharge together. SoC dynamics include both efficiencies.
    Risk/interval-width reserve is bounded by configured SoC limits. A depleted battery may remain
    below the reserve target until recharged; the reserve constraint never invents stored energy.
    During an outage the plant serves the bus automatically and voids network control."
* The plant is a simulator, not certified protection.
"""


def test_no_battery_means_no_critical_bus_service(breakit):
    """With bess_kwh=0 the outage leaves the critical bus unserved -- no invented battery state."""
    result = breakit("battery_absent_outage")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.metrics["has_battery"] is False
    assert observation.metrics["critical_served_kw"] == 0.0
    assert observation.metrics["max_critical_unserved_kw"] > 0.0
    assert observation.metrics["outage_steps"] > 0


def test_battery_at_min_soc_cannot_invent_energy(breakit):
    """soc_min is a hard floor: the reserve constraint cannot promise stored energy that is absent."""
    result = breakit("battery_min_soc_outage")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.metrics["soc_bounds_ok"] is True
    assert observation.metrics["soc_min_observed"] >= observation.metrics["soc_min_cfg"] - 1e-9
    assert observation.metrics["critical_served_kw"] == 0.0
    assert observation.metrics["max_critical_unserved_kw"] > 0.0
    assert observation.metrics["max_bess_p_kw"] <= observation.metrics["max_critical_demand_kw"] + 1e-9


def test_battery_near_min_serves_briefly_then_reports_unserved(breakit):
    """One step of energy above soc_min is served, then the bus is explicitly unserved."""
    result = breakit("battery_near_min_outage")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.metrics["soc_bounds_ok"] is True
    assert observation.metrics["first_step_served_kw"] > 0.0
    assert observation.metrics["later_max_served_kw"] == 0.0
    assert observation.metrics["max_critical_unserved_kw"] > 0.0


def test_reserve_is_clipped_to_the_battery_limits(breakit):
    """An impossible reserve (2.0 SoC) is clipped; an absent battery has no reserve at all."""
    result = breakit("battery_reserve_clipped")
    assert not result.failures, result.failures
    observation = result.observation
    assert observation.metrics["reserve_bounds_ok"] is True
    assert observation.metrics["extreme_bounds_ok"] is True
    assert observation.metrics["reserve_extreme_clipped"] <= 0.95 + 1e-12
    assert observation.metrics["no_battery_reserve"] == 0.0
