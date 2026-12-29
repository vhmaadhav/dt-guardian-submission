"""Stochastic fault and event schedules consumed by the scenario runner (#24).

SYNTHETIC SCHEDULES. Every event here is drawn from a model, not observed. The outage and comms-loss
statistics are placeholders pending deep-research Q5 (``events`` section of
``config/assumptions.yaml``). All randomness comes from ``dtg.rng(seed, "events", <kind>)``, one stream
per kind, so changing one kind does not change the draws of another.

Times are tz-aware ``Asia/Kolkata``. Outage and comms windows are half-open ``[start, end)``.

Models:

- Upstream outages (DISCOM supply loss, rostering): per calendar day a Poisson count with mean
  ``outage_rate_per_day``. Start hour is drawn from ``outage_start_weights``, then a quarter-hour
  within it. Duration is lognormal (median ``outage_median_min``, sigma ``outage_sigma``), rounded to
  whole 15-minute steps with a minimum of one step. Overlapping or touching outages are merged. Ends
  are clipped to the end of the index. Since #95 the four outage leaves are fitted to the Prayas ESMI
  minute-wise voltage data (tier B, ``docs/data-esmi.md``); the default profile is the urban shape
  scaled to the FY2024-25 supply anchor. Alternative profiles are selected by
  ``events.outage_profile`` (see ``_outage_parameters``): ``legacy_esmi`` keeps the same shape at the
  unscaled level (the stress case), ``scaled_rural`` and ``scaled_municipal`` use the class fits.
- Comms loss: ``uplink`` windows (DISCOM uplink, Poisson per day, ``comms_uplink_*``) and
  ``endpoint:<load_id>`` windows (one independent process per controllable endpoint,
  ``comms_endpoint_*``). Start times are uniform over the day.
- Meter faults: missing samples come in geometric bursts (mean ``meter_burst_mean_steps``). A burst
  starts with probability ``meter_missing_prob / meter_burst_mean_steps`` per step, so the long-run
  fraction of missing steps is about ``meter_missing_prob``. Noise is multiplicative Gaussian with sd
  ``meter_noise_sd_frac`` of the reading (see :func:`apply_meter_faults`).
- Optimiser timeouts: each planning step (one per 15-minute step) times out with probability
  ``optimiser_timeout_prob``. These are returned as timestamps for fallback testing.

``overrides`` (optional dict) lets a scenario force deterministic events. Keys:

- ``"outages"``: list of ``(start, end)`` pairs (strings or timestamps, read as Asia/Kolkata). They
  replace the generated outages entirely and are used exactly as given (no grid snapping). They must
  lie inside the index and must not overlap. ``[]`` means no outages.
- ``"outage_rate_per_day"``: float. Replaces the active profile's rate for generated outages.
- ``"outage_profile"``: one of ``scaled_urban`` (default), ``legacy_esmi``, ``scaled_rural`` or
  ``scaled_municipal``. Replaces ``events.outage_profile``; the profile's leaves supply the start-hour
  weights and the duration distribution.
- ``"disable"``: list of kinds to switch off. ``"outages"`` (cannot be combined with ``"outages"``),
  ``"comms"`` (uplink and endpoint loss), ``"meter"`` (no missing samples and noise sd 0) and
  ``"timeouts"``.

Any other key, or an unknown ``disable`` kind, raises ``ValueError``.

Events for the JSONL log come from :meth:`EventSchedule.to_events`. Meter faults and optimiser
timeouts are not logged here; the scenario runner logs them when it applies them.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from dtg.config import load_assumptions, value
from dtg.rng import rng
from dtg.schema import STEP, STEPS_PER_DAY, TZ
from dtg.simulator.events import COMMS_LOSS, OUTAGE_END, OUTAGE_START, Event
from dtg.simulator.renewable import supply_available as _supply_available

Window = tuple[pd.Timestamp, pd.Timestamp]
CommsWindow = tuple[pd.Timestamp, pd.Timestamp, str]

UPLINK_SCOPE = "uplink"
OVERRIDE_KEYS = frozenset({"outages", "outages_local", "disable", "outage_rate_per_day", "outage_profile"})
OUTAGE_PROFILES = ("scaled_urban", "legacy_esmi", "scaled_rural", "scaled_municipal")
DISABLE_KINDS = frozenset({"outages", "comms", "meter", "timeouts"})
STEP_MIN = int(STEP / pd.Timedelta("1min"))
HOURS_PER_DAY = 24


@dataclass
class EventSchedule:
    """Generated (or forced) fault and event windows for one run. See the module docstring."""

    outages: list[Window] = field(default_factory=list)
    comms_loss: list[CommsWindow] = field(default_factory=list)
    meter_missing: pd.Series = field(default_factory=lambda: pd.Series(dtype=bool))
    meter_noise_sd_frac: float = 0.0
    optimiser_timeouts: list[pd.Timestamp] = field(default_factory=list)

    def supply_available(self, index: pd.DatetimeIndex) -> pd.Series:
        """True where upstream supply is available (see :func:`dtg.simulator.renewable.supply_available`)."""
        return _supply_available(index, self.outages)

    def endpoint_online(self, t: Any, load_ids: Iterable[str]) -> dict[str, bool]:
        """Return ``{load_id: online}`` at time ``t``. Endpoint link loss takes an endpoint offline."""
        moment = _local(t)
        down = {scope for start, end, scope in self.comms_loss if start <= moment < end}
        return {load_id: f"endpoint:{load_id}" not in down for load_id in load_ids}

    def uplink_online(self, t: Any) -> bool:
        """True when the DISCOM uplink is up at time ``t``."""
        moment = _local(t)
        return not any(
            scope == UPLINK_SCOPE and start <= moment < end for start, end, scope in self.comms_loss
        )

    def to_events(self) -> list[Event]:
        """Return OUTAGE_START/END and COMMS_LOSS events, sorted by time, for ``events.write_jsonl``."""
        events: list[Event] = []
        for start, end in self.outages:
            minutes = float((end - start) / pd.Timedelta("1min"))
            events.append(Event(t=start, type=OUTAGE_START, payload={"duration_min": minutes}))
            events.append(Event(t=end, type=OUTAGE_END, payload={}))
        for start, end, scope in self.comms_loss:
            events.append(Event(t=start, type=COMMS_LOSS, payload={"scope": scope, "state": "lost"}))
            events.append(Event(t=end, type=COMMS_LOSS, payload={"scope": scope, "state": "restored"}))
        return sorted(events, key=lambda event: event.t)


def _local(moment: Any) -> pd.Timestamp:
    ts = pd.Timestamp(moment)
    return ts.tz_localize(TZ) if ts.tzinfo is None else ts.tz_convert(TZ)


def _index_bounds(index: pd.DatetimeIndex) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Return ``(first step, end of last step)`` for a tz-aware index on the 15-minute clock grid."""
    if not isinstance(index, pd.DatetimeIndex) or index.tz is None:
        raise ValueError(f"index must be a tz-aware DatetimeIndex; expected tz {TZ}")
    if len(index) == 0:
        raise ValueError("index is empty")
    local = index.tz_convert(TZ)
    if ((local - local.normalize()) % STEP != pd.Timedelta(0)).any():
        raise ValueError("index must lie on the 15-minute clock grid")
    return local[0], local[-1] + STEP


def _merge(windows: Iterable[Window]) -> list[Window]:
    """Merge overlapping or touching windows; the result is sorted and non-overlapping."""
    merged: list[Window] = []
    for start, end in sorted(windows, key=lambda window: window[0]):
        if merged and start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def _draw_windows(
    gen: np.random.Generator,
    first_day: pd.Timestamp,
    n_days: int,
    bounds: Window,
    rate: float,
    median_min: float,
    sigma: float,
    hour_weights: Sequence[float] | None,
) -> list[Window]:
    """Draw Poisson-per-day windows with lognormal durations, clipped to ``bounds``."""
    lo, hi = bounds
    counts = gen.poisson(rate, size=n_days)
    total = int(counts.sum())
    if total == 0:
        return []
    day_of = np.repeat(np.arange(n_days), counts)
    if hour_weights is None:
        slot = gen.integers(0, STEPS_PER_DAY, size=total)
    else:
        probs = np.asarray(hour_weights, dtype=float)
        probs = probs / probs.sum()
        per_hour = STEPS_PER_DAY // HOURS_PER_DAY
        hour = gen.choice(HOURS_PER_DAY, size=total, p=probs)
        slot = hour * per_hour + gen.integers(0, per_hour, size=total)
    durations_min = gen.lognormal(mean=np.log(median_min), sigma=sigma, size=total)
    steps = np.maximum(1, np.rint(durations_min / STEP_MIN).astype(int))
    starts = first_day + pd.to_timedelta(day_of, unit="D") + pd.to_timedelta(slot * STEP_MIN, unit="min")
    windows: list[Window] = []
    for i in np.flatnonzero((starts >= lo) & (starts < hi)):
        start = starts[i]
        end = min(start + pd.Timedelta(minutes=int(steps[i]) * STEP_MIN), hi)
        windows.append((start, end))
    return _merge(windows)


def _missing_mask(gen: np.random.Generator, n: int, prob: float, mean_len: float) -> np.ndarray:
    """Boolean mask of length ``n``: geometric bursts with a long-run missing fraction of ``prob``."""
    starts = np.flatnonzero(gen.random(n) < prob / mean_len)
    lengths = gen.geometric(1.0 / mean_len, size=len(starts))
    mask = np.zeros(n, dtype=bool)
    for start, length in zip(starts, lengths, strict=True):
        mask[start : start + length] = True
    return mask


def _outage_parameters(c: dict[str, Any], profile: str) -> tuple[float, Sequence[float], float, float]:
    """Return ``(rate, start-hour weights, median, sigma)`` for one fitted outage profile.

    ``scaled_urban`` reads the four top-level ``events.outage_*`` leaves; ``legacy_esmi`` reuses their
    shape with the unscaled rate; ``scaled_rural`` and ``scaled_municipal`` read the matching
    ``events.outage_<class>_*`` leaves. All four profiles are fitted in ``data/real_optional/
    esmi_outage_fit.json``; :func:`dtg.simulator.esmi.load_outage_fit` validates that file.
    """
    if profile not in OUTAGE_PROFILES:
        raise ValueError(f"unknown outage profile {profile!r}; expected one of {list(OUTAGE_PROFILES)}")
    keys = {
        "rate": "events.outage_rate_per_day",
        "weights": "events.outage_start_weights",
        "median": "events.outage_median_min",
        "sigma": "events.outage_sigma",
    }
    if profile == "legacy_esmi":
        keys["rate"] = "events.outage_legacy_rate_per_day"
    elif profile in ("scaled_rural", "scaled_municipal"):
        class_name = profile.removeprefix("scaled_")
        keys = {
            "rate": f"events.outage_{class_name}_rate_per_day",
            "weights": f"events.outage_{class_name}_start_weights",
            "median": f"events.outage_{class_name}_median_min",
            "sigma": f"events.outage_{class_name}_sigma",
        }
    return (
        float(value(c, keys["rate"])),
        value(c, keys["weights"]),
        float(value(c, keys["median"])),
        float(value(c, keys["sigma"])),
    )


def _parse_overrides(
    overrides: dict[str, Any], bounds: Window
) -> tuple[set[str], list[Window] | None, float | None, str | None]:
    """Validate ``overrides`` and return disabled kinds, forced outages, rate and profile overrides."""
    unknown = set(overrides) - OVERRIDE_KEYS
    if unknown:
        raise ValueError(f"unknown override keys: {sorted(unknown)}")
    disable = set(overrides.get("disable", ()))
    bad = disable - DISABLE_KINDS
    if bad:
        raise ValueError(f"unknown disable kinds: {sorted(bad)}")
    forced: list[Window] | None = None
    if "outages" in overrides:
        if "outages" in disable:
            raise ValueError("override 'outages' cannot be combined with disable 'outages'")
        lo, hi = bounds
        forced = []
        for pair in overrides["outages"]:
            start_raw, end_raw = pair
            start, end = _local(start_raw), _local(end_raw)
            if end <= start:
                raise ValueError(f"forced outage end must be after start: {start_raw} to {end_raw}")
            if start < lo or end > hi:
                raise ValueError(f"forced outage {start_raw} to {end_raw} lies outside the index")
            forced.append((start, end))
        forced.sort(key=lambda window: window[0])
        for (_, prev_end), (next_start, _) in zip(forced, forced[1:], strict=False):
            if next_start < prev_end:
                raise ValueError("forced outages must not overlap")
    rate = overrides.get("outage_rate_per_day")
    if rate is not None and float(rate) < 0:
        raise ValueError("outage_rate_per_day must be non-negative")
    profile = overrides.get("outage_profile")
    if profile is not None and profile not in OUTAGE_PROFILES:
        raise ValueError(f"unknown outage profile {profile!r}; expected one of {list(OUTAGE_PROFILES)}")
    return disable, forced, None if rate is None else float(rate), None if profile is None else str(profile)


def generate_events(
    index: pd.DatetimeIndex,
    cfg: dict[str, Any] | None,
    seed: int | None,
    endpoint_ids: Sequence[str] = (),
    overrides: dict[str, Any] | None = None,
) -> EventSchedule:
    """Generate one run's :class:`EventSchedule` on the tz-aware 15-minute ``index``.

    ``cfg`` is the assumptions mapping (``None`` loads ``config/assumptions.yaml``). ``seed`` is the
    root seed for ``dtg.rng``. ``endpoint_ids`` are the controllable loads that get their own link-loss
    process. ``overrides`` is described in the module docstring.
    """
    c = load_assumptions() if cfg is None else cfg
    bounds = _index_bounds(index)
    lo, hi = bounds
    overrides = dict(overrides or {})
    if "outages_local" in overrides:
        if "outages" in overrides:
            raise ValueError("outages and outages_local are mutually exclusive")
        windows = overrides.pop("outages_local")
        forced_local = []
        for day in index.normalize().unique():
            for start, end in windows:

                def offset(text):
                    h, m = map(int, text.split(":"))
                    if not (0 <= h <= 24 and 0 <= m < 60 and (h < 24 or m == 0)):
                        raise ValueError("invalid local outage time")
                    return pd.Timedelta(hours=h, minutes=m)

                a, b = day + offset(start), day + offset(end)
                if b <= a:
                    raise ValueError("local outages must end after start; use 24:00 at midnight")
                if max(a, lo) < min(b, hi):
                    forced_local.append((max(a, lo), min(b, hi)))
        overrides["outages"] = forced_local
    disable, forced, rate_override, profile_override = _parse_overrides(overrides, bounds)
    ids = list(endpoint_ids)
    if len(set(ids)) != len(ids):
        raise ValueError("endpoint_ids must be unique")

    first_day = lo.normalize()
    n_days = ((hi - STEP).normalize() - first_day).days + 1
    profile = profile_override if profile_override is not None else str(value(c, "events.outage_profile"))
    profile_rate, profile_weights, outage_median, outage_sigma = _outage_parameters(c, profile)
    weights = list(profile_weights)
    if len(weights) != HOURS_PER_DAY or min(weights) < 0 or sum(weights) <= 0:
        raise ValueError(f"outage profile {profile!r} needs 24 non-negative start-hour weights")
    if outage_median <= 0 or outage_sigma < 0:
        raise ValueError(f"outage profile {profile!r} needs a positive median and a non-negative sigma")
    comms_sigma = float(value(c, "events.comms_sigma"))

    if forced is not None:
        outages = forced
    elif "outages" in disable:
        outages = []
    else:
        rate = profile_rate if rate_override is None else rate_override
        outages = _draw_windows(
            rng(seed, "events", "outage"),
            first_day,
            n_days,
            bounds,
            rate,
            outage_median,
            outage_sigma,
            weights,
        )

    comms: list[CommsWindow] = []
    if "comms" not in disable:
        uplink = _draw_windows(
            rng(seed, "events", "comms_uplink"),
            first_day,
            n_days,
            bounds,
            float(value(c, "events.comms_uplink_rate_per_day")),
            float(value(c, "events.comms_uplink_median_min")),
            comms_sigma,
            None,
        )
        comms += [(start, end, UPLINK_SCOPE) for start, end in uplink]
        endpoint_rate = float(value(c, "events.comms_endpoint_rate_per_day"))
        endpoint_median = float(value(c, "events.comms_endpoint_median_min"))
        for load_id in ids:
            windows = _draw_windows(
                rng(seed, "events", f"comms_endpoint:{load_id}"),
                first_day,
                n_days,
                bounds,
                endpoint_rate,
                endpoint_median,
                comms_sigma,
                None,
            )
            comms += [(start, end, f"endpoint:{load_id}") for start, end in windows]
    comms.sort(key=lambda window: (window[0], window[2]))

    n = len(index)
    if "meter" in disable:
        missing = np.zeros(n, dtype=bool)
        noise_sd = 0.0
    else:
        missing = _missing_mask(
            rng(seed, "events", "meter"),
            n,
            float(value(c, "events.meter_missing_prob")),
            float(value(c, "events.meter_burst_mean_steps")),
        )
        noise_sd = float(value(c, "events.meter_noise_sd_frac"))
    meter_missing = pd.Series(missing, index=index, name="meter_missing")

    timeouts: list[pd.Timestamp] = []
    if "timeouts" not in disable:
        hits = rng(seed, "events", "timeouts").random(n) < float(value(c, "events.optimiser_timeout_prob"))
        local = index.tz_convert(TZ)
        timeouts = [local[i] for i in np.flatnonzero(hits)]

    return EventSchedule(
        outages=outages,
        comms_loss=comms,
        meter_missing=meter_missing,
        meter_noise_sd_frac=noise_sd,
        optimiser_timeouts=timeouts,
    )


def apply_meter_faults(series: pd.Series, schedule: EventSchedule, seed: int | None) -> pd.Series:
    """Return ``series`` with multiplicative Gaussian noise and NaN where the schedule marks a missing sample.

    The noise is ``reading * (1 + sd * z)`` with ``z`` standard normal, so its sd is
    ``meter_noise_sd_frac`` of the reading. ``series.index`` must equal the schedule's meter index.
    Noise draws come from ``dtg.rng(seed, "events", "meter_noise")``.
    """
    if not series.index.equals(schedule.meter_missing.index):
        raise ValueError("series index must match the schedule's meter index")
    noise = rng(seed, "events", "meter_noise").standard_normal(len(series))
    values = series.astype(float) * (1.0 + schedule.meter_noise_sd_frac * noise)
    return values.mask(schedule.meter_missing.to_numpy()).rename(series.name)
