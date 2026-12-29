"""Domain randomisation: sample uncertain parameters from their assumptions ``range`` for each episode.

Monte Carlo style. For a reset seed ``s``, each path in the list is drawn uniformly from its ``range`` with
``dtg.rng(s, "rl", "domain")``, and the draw is applied as an override of that leaf's ``value`` (the same
mechanism as a scenario's ``overrides``). Only the paths below are randomised: parameters the load, EV, pump,
PV, weather and outage generators read, each with a non-null ``range``. Reward weights and ageing cost are
never randomised, so every episode is scored on the same objective as the MILP.
"""

from __future__ import annotations

from dtg.config import value
from dtg.rng import rng

DEFAULT_PATHS: tuple[str, ...] = (
    "loads.mc_load_multiplier",
    "neighbourhood.per_customer_scale_sd",
    "neighbourhood.low_income_opt_in_share_pct",
    "neighbourhood.middle_income_opt_in_share_pct",
    "neighbourhood.higher_use_opt_in_share_pct",
    "load_model.diurnal_evening_amp",
    "load_model.cooling_unit_on_probability",
    "ev_yard.midday_dwell_share",
    "ev_yard.battery_usable_kwh",
    "pumps.daily_run_h",
    "pumps.rating_kw",
    "pv.derate",
    "weather.forecast_error_sd_c",
    "events.outage_rate_per_day",
    "events.outage_median_min",
)


def leaf_range(cfg: dict, path: str) -> tuple[float, float]:
    """Return the ``[lo, hi]`` range of the leaf at ``path``; raises if the leaf has no range."""
    value(cfg, path)  # rejects unknown paths and non-leaves
    node = cfg
    for part in path.split("."):
        node = node[part]
    bounds = node.get("range")
    if bounds is None:
        raise ValueError(f"{path} has no range, so it cannot be randomised")
    lo, hi = float(bounds[0]), float(bounds[1])
    if path == "pumps.daily_run_h":
        # BAU construction requires the complete daily service to fit in its shortest run window.
        windows = str(value(cfg, "pumps.bau_windows")).split(",")
        durations = []
        for window in windows:
            start, end = (int(h) * 60 + int(m) for h, m in (t.split(":") for t in window.split("-")))
            durations.append((end - start) / 60.0)
        hi = min(hi, min(durations))
    if not lo <= float(node["value"]) <= hi:
        raise ValueError(f"{path}: value {node['value']} lies outside its range {[lo, hi]}")
    return lo, hi


def sample_overrides(cfg: dict, paths: tuple[str, ...], seed: int) -> dict[str, float]:
    """Draw one value per path, uniformly in its range, reproducibly from ``seed``."""
    generator = rng(seed, "rl", "domain")
    draws: dict[str, float] = {}
    for path in paths:
        lo, hi = leaf_range(cfg, path)
        draws[path] = float(generator.uniform(lo, hi))
    return draws


def resolve_paths(domain_randomisation) -> tuple[str, ...]:
    """``None`` or ``False``: no randomisation. ``True``: :data:`DEFAULT_PATHS`. Otherwise a list of paths."""
    if domain_randomisation is None or domain_randomisation is False:
        return ()
    if domain_randomisation is True:
        return DEFAULT_PATHS
    paths = tuple(str(p) for p in domain_randomisation)
    if len(set(paths)) != len(paths):
        raise ValueError("domain_randomisation paths must be unique")
    return paths
