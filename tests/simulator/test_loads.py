"""Tests for the SYNTHETIC uncontrolled load generators (#22). Loads here are model output, not field data."""

import copy
import time

import numpy as np
import pandas as pd
import pytest
import yaml

from dtg.config import load_assumptions, value
from dtg.dispatch.assets import ControlLevel
from dtg.rng import DEFAULT_SEED
from dtg.schema import STEP, TZ
from dtg.simulator.loads import (
    appliance_owner_counts,
    cooling_usage,
    daily_peak_kva,
    design_hot_inputs,
    diurnal_shape,
    fit_diurnal_shape,
    generate_loads,
    net_kva,
)

PUMPS = ("PUMP-1", "PUMP-2", "PUMP-3", "PUMP-4")


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions()


@pytest.fixture(scope="module")
def design(cfg):
    return design_hot_inputs(cfg)


@pytest.fixture(scope="module")
def ref(cfg, design):
    index, ambient, _ = design
    return generate_loads(index, ambient, cfg, DEFAULT_SEED, "DT-REF")


def _index(days=3):
    return pd.date_range("2025-05-10", periods=days * 96, freq=STEP, tz=TZ)


def _ambient(index, celsius=38.0):
    return pd.Series(np.full(len(index), celsius), index=index)


def test_shapes_and_ids_are_consistent(cfg):
    index = _index()
    loads = generate_loads(index, _ambient(index), cfg, 1, "DT-REF")
    assert loads.p_kw.index.equals(index)
    assert loads.p_kw.shape == loads.q_kvar.shape == (len(index), len(loads.meta))
    assert list(loads.p_kw.columns) == list(loads.q_kvar.columns) == list(loads.meta["id"])
    assert loads.meta["id"].is_unique
    assert set(loads.meta["control"]) <= {c.value for c in ControlLevel}
    known = set(loads.meta["id"])
    assert all(flex.id.split("/")[0] in known for flex in loads.flex_loads)
    assert set(loads.ev_requests["vehicle_id"]) <= known
    assert len(loads.ev_requests) == 3 * int(value(cfg, "ev_yard.vehicles"))


def test_power_is_nonnegative_and_finite(cfg, ref):
    assert np.isfinite(ref.p_kw.to_numpy()).all()
    assert np.isfinite(ref.q_kvar.to_numpy()).all()
    assert (ref.p_kw.to_numpy() >= 0).all()
    assert (ref.q_kvar.to_numpy() >= 0).all()


def test_reactive_power_follows_power_factor(cfg):
    index = _index(1)
    loads = generate_loads(index, _ambient(index), cfg, 2, "DT-REF")
    lighting_pf = value(cfg, "neighbourhood.lighting_pf")
    p = loads.p_kw["LIGHTING"].to_numpy()
    q = loads.q_kvar["LIGHTING"].to_numpy()
    assert np.allclose(q[p > 0], p[p > 0] * np.tan(np.arccos(lighting_pf)))


def test_deterministic_per_seed_and_differs_across_seeds(cfg):
    index = _index()
    amb = _ambient(index)
    first = generate_loads(index, amb, cfg, 7, "DT-REF")
    again = generate_loads(index, amb, cfg, 7, "DT-REF")
    other = generate_loads(index, amb, cfg, 8, "DT-REF")
    pd.testing.assert_frame_equal(first.p_kw, again.p_kw)
    pd.testing.assert_frame_equal(first.q_kvar, again.q_kvar)
    assert not np.allclose(first.p_kw.to_numpy(), other.p_kw.to_numpy())


def test_opt_in_circuit_count_is_capped_by_appliance_owners(cfg, ref):
    ac_ids = [i for i in ref.meta["id"] if i.endswith("-AC")]
    numbers = [int(i[3:6]) for i in ac_ids]
    low, middle, higher = (
        int(value(cfg, f"neighbourhood.{k}_count")) for k in ("low_income", "middle_income", "higher_use")
    )
    owners = appliance_owner_counts(cfg, "DT-REF")
    ranges = {
        "low": (
            1,
            low,
            value(cfg, "neighbourhood.low_income_opt_in_share_pct"),
            owners["household_low_income"],
        ),
        "middle": (
            low + 1,
            low + middle,
            value(cfg, "neighbourhood.middle_income_opt_in_share_pct"),
            owners["household_middle_income"],
        ),
        "higher": (
            low + middle + 1,
            low + middle + higher,
            value(cfg, "neighbourhood.higher_use_opt_in_share_pct"),
            owners["household_higher_use"],
        ),
    }
    for name, (lo, hi, pct, owned) in ranges.items():
        count = hi - lo + 1
        expected = min(int(np.floor(pct / 100 * count + 0.5)), owned)
        got = sum(lo <= n <= hi for n in numbers)
        assert got == expected, name
    ac_flex = [f for f in ref.flex_loads if f.id.endswith("-AC")]
    assert len(ac_flex) == len(ac_ids)
    assert all(f.control is ControlLevel.OPT_IN and f.consent and f.tier.name == "T2" for f in ac_flex)


def test_ac_and_cooler_ownership_follows_the_measured_shares(cfg):
    owners = appliance_owner_counts(cfg, "DT-REF")
    households = sum(
        int(value(cfg, f"neighbourhood.{name}_count"))
        for name in ("low_income", "middle_income", "higher_use")
    )
    ac = owners["household_middle_income"] + owners["household_higher_use"]
    expected_ac = round(value(cfg, "neighbourhood.ac_ownership_pct") / 100 * households)
    assert ac == expected_ac
    assert ac <= int(value(cfg, "neighbourhood.middle_income_count")) + int(
        value(cfg, "neighbourhood.higher_use_count")
    )
    expected_cooler = round(
        value(cfg, "neighbourhood.cooler_ownership_pct") / 100 * value(cfg, "neighbourhood.low_income_count")
    )
    assert owners["household_low_income"] == expected_cooler
    dt_light = appliance_owner_counts(cfg, "DT-LIGHT")
    light_households = sum(
        int(value(cfg, f"neighbourhood.dt_light_{name}_count"))
        for name in ("low_income", "middle_income", "higher_use")
    )
    light_ac = dt_light["household_middle_income"] + dt_light["household_higher_use"]
    assert light_ac == round(value(cfg, "neighbourhood.ac_ownership_pct") / 100 * light_households)


def test_cooling_usage_windows_are_smoothed(cfg):
    minutes = np.arange(0, 1440, 15)
    usage = cooling_usage(minutes, cfg)
    assert usage.max() == pytest.approx(1.0, abs=0.03)
    assert np.abs(np.diff(usage)).max() < 0.2  # no step edges between adjacent 15-minute blocks
    assert usage[minutes == 23 * 60].item() == pytest.approx(1.0, abs=0.01)
    assert usage[minutes == 9 * 60].item() == pytest.approx(
        value(cfg, "load_model.cooling_usage_low"), abs=0.02
    )


def test_fit_diurnal_shape_recovers_a_known_shape():
    params = {
        "diurnal_base": 0.6,
        "diurnal_morning_centre_h": 7.0,
        "diurnal_morning_amp": 0.15,
        "diurnal_morning_sd_h": 1.25,
        "diurnal_evening_centre_h": 22.0,
        "diurnal_evening_amp": 0.4,
        "diurnal_evening_sd_h": 3.0,
    }
    fake_cfg = {"load_model": {key: {"value": val} for key, val in params.items()}}
    minutes = np.arange(96) * 15 + 7.5
    target = diurnal_shape(minutes, fake_cfg)
    fitted = fit_diurnal_shape(minutes, target)
    assert fitted["diurnal_base"] == pytest.approx(0.6, abs=0.08)
    assert fitted["diurnal_morning_centre_h"] == pytest.approx(7.0, abs=0.5)
    assert fitted["diurnal_morning_amp"] == pytest.approx(0.15, abs=0.1)
    assert fitted["diurnal_evening_centre_h"] == pytest.approx(22.0, abs=0.5)
    assert fitted["diurnal_evening_amp"] == pytest.approx(0.4, abs=0.1)
    assert fitted["diurnal_evening_sd_h"] == pytest.approx(3.0, abs=0.5)


def _apply_overrides(cfg, overrides):
    """Return a deep copy with scenario overrides applied to value leaves (as dtg.simulator.run does)."""
    out = copy.deepcopy(cfg)
    for path, val in overrides.items():
        node = out
        parts = path.split(".")
        for part in parts[:-1]:
            node = node[part]
        node[parts[-1]]["value"] = val
    return out


def test_overloaded_scenario_keeps_its_documented_peak():
    """The hard-coded household_scale in scenarios/overloaded_1p5.yaml is re-bisected when the mix changes."""
    from dtg.simulator.renewable import pv_kw
    from dtg.simulator.run import resolve, scenario_weather

    spec, cfg, _ = resolve("scenarios/overloaded_1p5.yaml")
    met = scenario_weather(spec, cfg)
    pv = pv_kw(met.shortwave_wm2, None, met.temperature_c, cfg=cfg)
    peaks = daily_peak_kva(cfg, "DT-REF", met.index, met.temperature_c, pv, spec["seed"])
    # The scenario documents a 1.5 pu mean design-hot peak (300 kVA) and is regenerated by
    # scripts/calibrate_overload.py whenever the base load model changes.
    assert peaks.mean() == pytest.approx(300.0, abs=3.0)


def test_high_ac_scenario_restores_the_old_mix(cfg):
    from dtg.config import repo_root

    spec = yaml.safe_load((repo_root() / "scenarios" / "high_ac.yaml").read_text())
    high = _apply_overrides(cfg, spec["overrides"])
    base_owners = appliance_owner_counts(cfg, "DT-REF")
    high_owners = appliance_owner_counts(high, "DT-REF")
    base_ac = base_owners["household_middle_income"] + base_owners["household_higher_use"]
    high_ac = high_owners["household_middle_income"] + high_owners["household_higher_use"]
    assert high_ac > base_ac
    assert high_owners["household_low_income"] == int(value(cfg, "neighbourhood.low_income_count"))
    index, ambient, pv = design_hot_inputs(cfg)
    base_peak = daily_peak_kva(cfg, "DT-REF", index, ambient, pv).mean()
    high_peak = daily_peak_kva(high, "DT-REF", index, ambient, pv).mean()
    assert high_peak > base_peak * 1.1


def test_critical_loads_are_t0_on_critical_bus(cfg, ref):
    crit = ref.meta[ref.meta["load_class"] == "critical"]
    assert set(crit["id"]) == {"CLINIC", "TELECOM"}
    assert crit["critical_bus"].all()
    assert (crit["tier"] == "T0").all()
    assert not ref.meta.loc[ref.meta["load_class"] != "critical", "critical_bus"].any()
    assert abs(ref.p_kw["CLINIC"].mean() - value(cfg, "critical.clinic_load_kw")) < 0.05
    assert np.allclose(ref.p_kw["TELECOM"], value(cfg, "critical.telecom_load_kw"))


def test_behavioural_loads_are_not_flex(ref):
    behavioural = set(ref.meta.loc[ref.meta["control"] == "behavioural", "id"])
    flex_ids = {flex.id.split("/")[0] for flex in ref.flex_loads}
    assert not behavioural & flex_ids
    assert all(flex.controllable for flex in ref.flex_loads)


def test_ev_delivers_min_of_need_and_available_time_and_only_while_parked(cfg):
    index = _index(3)
    loads = generate_loads(index, _ambient(index), cfg, 3, "DT-REF")
    sessions = loads.ev_requests
    last_step_end = index[-1] + STEP
    complete = sessions[sessions["departure"] <= last_step_end]
    assert len(complete) > 0
    for row in complete.itertuples():
        window = (index >= row.arrival) & (index < row.departure)
        delivered = loads.p_kw.loc[window, row.vehicle_id].sum() * STEP / pd.Timedelta(hours=1)
        available_h = (row.departure - row.arrival) / pd.Timedelta(hours=1)
        assert delivered == pytest.approx(min(row.energy_kwh, row.charger_kw * available_h), abs=1e-6)
    for vehicle, group in sessions.groupby("vehicle_id"):
        parked = np.zeros(len(index), dtype=bool)
        for row in group.itertuples():
            parked |= (index >= row.arrival) & (index < row.departure)
        assert (loads.p_kw[vehicle].to_numpy()[~parked] == 0).all()


def test_pumps_run_four_hours_each_day(ref):
    run_hours = (ref.p_kw[list(PUMPS)] > 0).groupby(ref.p_kw.index.normalize()).sum() * 0.25
    assert (run_hours == 4).all().all()
    pump_flex = [f for f in ref.flex_loads if f.id in PUMPS]
    assert len(pump_flex) == len(PUMPS)
    assert all(f.daily_run_h == 4 for f in pump_flex)


def test_shops_follow_opening_hours_with_constant_refrigeration(ref):
    shops = [i for i in ref.meta["id"] if i.startswith("SHOP-")]
    night = ref.p_kw.index.hour == 3
    values = ref.p_kw.loc[night, shops].to_numpy()
    assert np.all(np.isclose(values, 0.0) | np.isclose(values, 0.2))
    assert (ref.p_kw.loc[night, shops] > 0).any(axis=0).sum() == 10
    day = ref.p_kw.index.hour == 12
    assert ref.p_kw.loc[day, shops].to_numpy().max() > 0


def test_street_lighting_runs_dusk_to_dawn(ref):
    light = ref.p_kw["LIGHTING"]
    assert light[(light.index.hour == 19)].eq(4.0).all()
    assert light[(light.index.hour == 12)].eq(0.0).all()


def test_dt_light_has_no_yard_and_two_pumps(cfg):
    index = _index(1)
    loads = generate_loads(index, _ambient(index), cfg, 4, "DT-LIGHT")
    classes = loads.meta["load_class"]
    assert (classes == "ev_charger").sum() == 0
    assert (classes == "pump").sum() == 2
    assert (classes == "shop").sum() == int(value(cfg, "neighbourhood.dt_light_shops_count"))
    assert len(loads.ev_requests) == 0


def test_net_kva_nets_pv_at_unity_power_factor(cfg):
    index = _index(1)
    loads = generate_loads(index, _ambient(index), cfg, 5, "DT-REF")
    totals = loads.totals()
    assert np.allclose(net_kva(loads, 0.0), totals["dt_kva"])
    pv = pd.Series(10.0, index=index)
    expected = np.hypot(totals["dt_p_kw"] - 10.0, totals["dt_q_kvar"])
    assert np.allclose(net_kva(loads, pv), expected)


def test_calibrated_design_hot_peak_is_245_kva(cfg, design):
    index, ambient, pv = design
    peaks = daily_peak_kva(cfg, "DT-REF", index, ambient, pv)
    assert abs(peaks.mean() - value(cfg, "neighbourhood.calib_peak_p50_kva")) <= 5


def test_design_hot_peak_falls_between_19_00_and_01_00(cfg, design):
    index, ambient, pv = design
    loads = generate_loads(index, ambient, cfg, DEFAULT_SEED, "DT-REF")
    kva = net_kva(loads, pv)
    peak_at = kva.groupby(kva.index.normalize()).idxmax()
    hours = peak_at.dt.hour
    assert ((hours >= 19) | (hours < 1)).all()


def test_dt_light_peak_in_pu_band(cfg, design):
    index, ambient, pv = design
    peaks = daily_peak_kva(cfg, "DT-LIGHT", index, ambient, pv)
    assert 0.55 <= peaks.mean() / value(cfg, "transformer.rating_kva") <= 0.75


@pytest.mark.slow
def test_ninety_days_of_loads_under_two_seconds(cfg):
    index = pd.date_range("2025-04-01", periods=90 * 96, freq=STEP, tz=TZ)
    started = time.perf_counter()
    generate_loads(index, _ambient(index, 36.0), cfg, DEFAULT_SEED, "DT-REF")
    assert time.perf_counter() - started < 2.0


def test_apparent_power_is_correctly_rounded_and_platform_independent():
    """``totals()`` and ``net_kva`` must not depend on the C library's ``hypot``.

    ``np.hypot`` calls libm, which is not required to be correctly rounded and differs between
    builds (Apple's returns the adjacent lower double for about 16 % of pairs in this range).
    The runner regression fixture exposed this as a one-ULP divergence between macOS and Linux.
    """
    from fractions import Fraction

    from dtg.simulator.loads import correctly_rounded_hypot

    # The operand pair from the smoke-day peak that the FORECAST fixture pins.
    p, q = 230.50880295871409, 116.14226547420238
    got = correctly_rounded_hypot(np.array([p]), np.array([q]))[0]

    # The correctly rounded double, computed here with exact rational arithmetic so the
    # assertion does not itself depend on the platform's libm.
    exact_sqrt = (Fraction(p) ** 2 + Fraction(q) ** 2) ** Fraction(1, 2)
    assert float(exact_sqrt) == got
    assert got == 258.1149628962633  # the value pinned in the runner regression fixture

    # A whole array must be elementwise, preserve shape and keep NaNs.
    ps = np.array([[p, 3.0], [4.0, np.nan]])
    qs = np.array([[q, 4.0], [3.0, 1.0]])
    out = correctly_rounded_hypot(ps, qs)
    assert out.shape == ps.shape
    assert out[0, 1] == 5.0
    assert out[1, 0] == 5.0
    assert np.isnan(out[1, 1])
