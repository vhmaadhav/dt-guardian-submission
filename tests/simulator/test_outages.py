import numpy as np
import pandas as pd
import pytest

from dtg.config import load_assumptions, value
from dtg.schema import STEP, TZ
from dtg.simulator.esmi import expected_snapped_minutes, load_outage_fit
from dtg.simulator.events import read_jsonl, write_jsonl
from dtg.simulator.outages import apply_meter_faults, generate_events

SEED = 7
MINUTE = pd.Timedelta("1min")
# Declared tolerances for the ESMI shape reproduction (#95).
ESMI_HOUR_TOLERANCE = 0.10  # absolute, per one-hour bin
ESMI_MEDIAN_REL_TOLERANCE = 0.25
ESMI_GT3H_TOLERANCE = 0.10  # absolute, in percentage points


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions()


@pytest.fixture(scope="module")
def sixty_days():
    return pd.date_range("2024-05-01", periods=96 * 60, freq="15min", tz=TZ)


@pytest.fixture(scope="module")
def long_index():
    return pd.date_range("2024-01-01", periods=96 * 2000, freq="15min", tz=TZ)


@pytest.fixture(scope="module")
def year_index():
    return pd.date_range("2024-01-01", periods=96 * 365, freq="15min", tz=TZ)


def _same_schedule(a, b):
    assert a.outages == b.outages
    assert a.comms_loss == b.comms_loss
    assert a.meter_missing.equals(b.meter_missing)
    assert a.meter_noise_sd_frac == b.meter_noise_sd_frac
    assert a.optimiser_timeouts == b.optimiser_timeouts


def test_same_seed_gives_same_schedule(sixty_days, cfg):
    ids = ["ev-01", "pump-01"]
    a = generate_events(sixty_days, cfg, SEED, endpoint_ids=ids)
    b = generate_events(sixty_days, cfg, SEED, endpoint_ids=ids)
    _same_schedule(a, b)


def test_different_seeds_differ(sixty_days, cfg):
    a = generate_events(sixty_days, cfg, 1)
    b = generate_events(sixty_days, cfg, 2)
    assert a.outages != b.outages
    assert not a.meter_missing.equals(b.meter_missing)


def test_outages_inside_index_on_grid_non_overlapping(year_index, cfg):
    schedule = generate_events(year_index, cfg, SEED)
    assert schedule.outages, "a year should contain outages at the configured rate"
    lo, hi = year_index[0], year_index[-1] + STEP
    previous_end = None
    for start, end in schedule.outages:
        assert lo <= start and end <= hi
        assert end - start >= pd.Timedelta("15min")
        assert (start - start.normalize()) % STEP == pd.Timedelta(0)
        assert (end - start) % STEP == pd.Timedelta(0)
        if previous_end is not None:
            assert start > previous_end
        previous_end = end


def test_outage_rate_matches_configured_mean(long_index, cfg):
    schedule = generate_events(long_index, cfg, SEED, overrides={"disable": ["comms", "meter", "timeouts"]})
    days = len(long_index) // 96
    mean = value(cfg, "events.outage_rate_per_day")
    rate = len(schedule.outages) / days
    assert rate == pytest.approx(mean, rel=0.10)


def test_override_forces_exact_outage_and_disables_others(cfg):
    index = pd.date_range("2024-05-31", periods=96, freq="15min", tz=TZ)
    overrides = {
        "outages": [("2024-05-31 22:00", "2024-06-01 00:00")],
        "disable": ["comms", "meter", "timeouts"],
        "outage_rate_per_day": 0,
    }
    schedule = generate_events(index, cfg, SEED, endpoint_ids=["ev-01"], overrides=overrides)
    assert schedule.outages == [
        (pd.Timestamp("2024-05-31 22:00", tz=TZ), pd.Timestamp("2024-06-01 00:00", tz=TZ))
    ]
    assert schedule.comms_loss == []
    assert not schedule.meter_missing.any()
    assert schedule.meter_noise_sd_frac == 0.0
    assert schedule.optimiser_timeouts == []


def test_override_empty_outages_and_zero_rate_give_no_outages(long_index, cfg):
    forced_none = generate_events(long_index, cfg, SEED, overrides={"outages": []})
    zero_rate = generate_events(long_index, cfg, SEED, overrides={"outage_rate_per_day": 0})
    assert forced_none.outages == []
    assert zero_rate.outages == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"unknown_key": 1},
        {"disable": ["solar"]},
        {"outages": [("2024-05-31 22:00", "2024-05-31 21:00")]},
        {"outages": [("2024-05-30 22:00", "2024-05-31 01:00")]},
        {"outages": [("2024-05-31 10:00", "2024-05-31 12:00"), ("2024-05-31 11:00", "2024-05-31 13:00")]},
        {"outage_rate_per_day": -1},
    ],
)
def test_bad_overrides_are_rejected(cfg, overrides):
    index = pd.date_range("2024-05-31", periods=96, freq="15min", tz=TZ)
    with pytest.raises(ValueError):
        generate_events(index, cfg, SEED, overrides=overrides)


def test_naive_index_is_rejected(cfg):
    naive = pd.date_range("2024-05-31", periods=96, freq="15min")
    with pytest.raises(ValueError, match="tz-aware"):
        generate_events(naive, cfg, SEED)


def test_supply_available_false_exactly_within_outages(sixty_days, cfg):
    schedule = generate_events(sixty_days, cfg, SEED, overrides={"disable": ["comms", "meter", "timeouts"]})
    assert schedule.outages
    available = schedule.supply_available(sixty_days)
    expected = np.ones(len(sixty_days), dtype=bool)
    local = sixty_days.tz_convert(TZ)
    for start, end in schedule.outages:
        expected &= ~np.asarray((local >= start) & (local < end))
    assert (available.to_numpy() == expected).all()
    assert (~available).sum() == sum(int((end - start) / STEP) for start, end in schedule.outages)


def test_endpoint_and_uplink_respect_windows(year_index, cfg):
    ids = ["ev-01", "ev-02"]
    schedule = generate_events(year_index, cfg, SEED, endpoint_ids=ids)
    uplink = [(s, e) for s, e, scope in schedule.comms_loss if scope == "uplink"]
    endpoint = [(s, e, scope) for s, e, scope in schedule.comms_loss if scope.startswith("endpoint:")]
    assert uplink and endpoint

    start, end = uplink[0]
    assert not schedule.uplink_online(start)
    assert not schedule.uplink_online(start + (end - start) / 2)
    assert schedule.uplink_online(start - MINUTE)
    assert schedule.uplink_online(end)

    e_start, e_end, scope = endpoint[0]
    load_id = scope.split(":", 1)[1]
    assert not schedule.endpoint_online(e_start, [load_id])[load_id]
    assert schedule.endpoint_online(e_end, [load_id])[load_id]
    for other in ids:
        if other == load_id:
            continue
        down = any(s <= e_start < e and sc == f"endpoint:{other}" for s, e, sc in schedule.comms_loss)
        assert schedule.endpoint_online(e_start, [other])[other] is (not down)


def test_uplink_loss_does_not_take_endpoints_offline(year_index, cfg):
    schedule = generate_events(year_index, cfg, SEED, endpoint_ids=["ev-01"])
    start, end = next((s, e) for s, e, scope in schedule.comms_loss if scope == "uplink")
    assert schedule.endpoint_online(start, ["ev-01"])["ev-01"] is True


def test_meter_missing_count_matches_mask(sixty_days, cfg):
    schedule = generate_events(sixty_days, cfg, SEED)
    mask = schedule.meter_missing.to_numpy()
    assert mask.any()
    series = pd.Series(100.0, index=sixty_days, name="dt_kw")
    faulted = apply_meter_faults(series, schedule, SEED)
    assert faulted.isna().sum() == mask.sum()
    assert (faulted.isna().to_numpy() == mask).all()
    assert faulted.name == "dt_kw"


def test_meter_noise_sd_matches_configured_fraction(long_index, cfg):
    schedule = generate_events(long_index, cfg, SEED, overrides={"disable": ["comms", "timeouts"]})
    series = pd.Series(100.0, index=long_index)
    faulted = apply_meter_faults(series, schedule, SEED)
    observed = faulted.dropna().to_numpy()
    expected_sd = 100.0 * value(cfg, "events.meter_noise_sd_frac")
    assert np.std(observed, ddof=1) == pytest.approx(expected_sd, rel=0.20)
    again = apply_meter_faults(series, schedule, SEED)
    assert faulted.equals(again)


def test_meter_index_mismatch_is_rejected(sixty_days, cfg):
    schedule = generate_events(sixty_days, cfg, SEED)
    other = pd.Series(1.0, index=sixty_days[:10])
    with pytest.raises(ValueError, match="index"):
        apply_meter_faults(other, schedule, SEED)


def test_to_events_round_trips_through_jsonl(tmp_path, year_index, cfg):
    schedule = generate_events(year_index, cfg, SEED, endpoint_ids=["ev-01"])
    events = schedule.to_events()
    assert len(events) == 2 * len(schedule.outages) + 2 * len(schedule.comms_loss)
    assert [e.t for e in events] == sorted(e.t for e in events)
    path = tmp_path / "events.jsonl"
    write_jsonl(events, path)
    back = read_jsonl(path)
    assert back == events
    assert all(str(e.t.tz) == TZ for e in back)


@pytest.fixture(scope="module")
def five_years():
    return pd.date_range("2024-01-01", periods=96 * 365 * 5, freq="15min", tz=TZ)


def _outage_durations(schedule):
    return np.array([(end - start) / MINUTE for start, end in schedule.outages])


def _outage_hours(schedule):
    return np.array([start.hour for start, _ in schedule.outages])


def test_esmi_scaled_urban_profile_reproduces_the_fitted_shape(cfg, five_years):
    urban = load_outage_fit()["classes"]["urban"]
    overrides = {"disable": ["comms", "meter", "timeouts"]}
    schedule = generate_events(five_years, cfg, SEED, overrides=overrides)
    durations = _outage_durations(schedule)
    assert len(durations) > 500, "five years at the configured rate must contain enough outages"
    observed = np.bincount(_outage_hours(schedule), minlength=24) / len(durations)
    weights = np.asarray(urban["events"]["start_hour_weights"])
    assert np.max(np.abs(observed - weights)) <= ESMI_HOUR_TOLERANCE
    assert np.median(durations) == pytest.approx(
        urban["events"]["grid_median_min"], rel=ESMI_MEDIAN_REL_TOLERANCE
    )
    assert np.mean(durations > 180) == pytest.approx(urban["events"]["share_gt_3h"], abs=ESMI_GT3H_TOLERANCE)
    again = generate_events(five_years, cfg, SEED, overrides=overrides)
    assert again.outages == schedule.outages


@pytest.mark.parametrize(
    ("profile", "rate_key", "median_key", "sigma_key"),
    [
        ("scaled_urban", "outage_rate_per_day", "outage_median_min", "outage_sigma"),
        ("scaled_rural", "outage_rural_rate_per_day", "outage_rural_median_min", "outage_rural_sigma"),
        (
            "scaled_municipal",
            "outage_municipal_rate_per_day",
            "outage_municipal_median_min",
            "outage_municipal_sigma",
        ),
    ],
)
def test_scaled_profiles_hit_the_supply_hour_anchor(cfg, profile, rate_key, median_key, sigma_key):
    fit = load_outage_fit()
    entry = fit["classes"][profile.removeprefix("scaled_")]
    rate = value(cfg, f"events.{rate_key}")
    median = value(cfg, f"events.{median_key}")
    sigma = value(cfg, f"events.{sigma_key}")
    level = rate * expected_snapped_minutes(median, sigma)
    assert level == pytest.approx(entry["anchor"]["outage_min_per_day"], rel=0.02)
    assert median == pytest.approx(entry["fit"]["median_min"], rel=0.01)
    assert sigma == pytest.approx(entry["fit"]["sigma"], rel=0.01)


def test_legacy_esmi_profile_is_the_unscaled_stress(cfg, five_years):
    urban = load_outage_fit()["classes"]["urban"]
    disabled = {"disable": ["comms", "meter", "timeouts"]}
    scaled = generate_events(five_years, cfg, SEED, overrides=disabled)
    legacy = generate_events(five_years, cfg, SEED, overrides={**disabled, "outage_profile": "legacy_esmi"})
    days = len(five_years) / 96
    scaled_min = _outage_durations(scaled).sum() / days
    legacy_min = _outage_durations(legacy).sum() / days
    assert legacy_min > scaled_min
    assert legacy_min == pytest.approx(urban["level_min_per_day"]["raw"], rel=ESMI_MEDIAN_REL_TOLERANCE)
    assert value(cfg, "events.outage_legacy_rate_per_day") > value(cfg, "events.outage_rate_per_day")


def test_class_profile_switches_the_duration_shape(cfg, five_years):
    # The rural empirical grid median is 15 min, but 50.5 % of the fitted lognormal is below 22.5 min,
    # so a seeded sample can land on either side of the 15/30-minute step. The mean and the >3 h share
    # are the stable statistics here (documented in docs/data-esmi.md).
    rural = load_outage_fit()["classes"]["rural"]
    schedule = generate_events(
        five_years,
        cfg,
        SEED,
        overrides={"disable": ["comms", "meter", "timeouts"], "outage_profile": "scaled_rural"},
    )
    durations = _outage_durations(schedule)
    assert np.mean(durations) == pytest.approx(rural["events"]["grid_mean_min"], rel=0.30)
    assert np.mean(durations > 180) == pytest.approx(rural["events"]["share_gt_3h"], abs=ESMI_GT3H_TOLERANCE)


def test_unknown_outage_profile_is_rejected(cfg):
    index = pd.date_range("2024-05-01", periods=96, freq="15min", tz=TZ)
    with pytest.raises(ValueError, match="unknown outage profile"):
        generate_events(index, cfg, SEED, overrides={"outage_profile": "no_such_profile"})
