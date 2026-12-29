"""Write the Prayas ESMI outage fit into ``config/assumptions.yaml`` (#95).

Reads the small committed fit written by ``scripts/fetch_esmi.py`` from the ESMI minute-wise voltage
data and rewrites the ``events`` outage leaves:

- the four active leaves (``outage_rate_per_day``, ``outage_start_weights``, ``outage_median_min``,
  ``outage_sigma``) with the FY2024-25-anchored **urban** profile, because DT-REF is an urban
  neighbourhood and the design-hot days use Lucknow weather;
- ``outage_legacy_rate_per_day`` with the **unscaled** urban level, used by ``scenarios/legacy_esmi.yaml``
  as the pre-scaling stress case;
- the ``outage_rural_*`` and ``outage_municipal_*`` leaves with the class-specific scaled profiles
  selected by ``events.outage_profile``.

The Poisson rate is derived from the measured outage-time level and the fitted duration distribution:
``rate = level_min_per_day / E[round(lognormal(median, sigma) to the 15-minute grid)]``, so the
generator reproduces the annual outage time even though it cannot represent sub-15-minute or multi-day
interruptions directly.

Run with ``make fit-outages``. The script is offline and deterministic; run ``make assumptions`` (the
make target does it) to regenerate ``docs/assumptions.md`` afterwards. ``calibrated`` stays ``false``
until reviewed.
"""

from __future__ import annotations

import sys

from dtg.config import ASSUMPTIONS_RELPATH, iter_leaves, load_assumptions, repo_root, rewrite_leaf, value
from dtg.simulator.esmi import CLASSES, load_outage_fit, rate_per_day

CLASS_LABELS = {
    "urban": "State Capital",
    "municipal": "District Headquarters and Other Municipal Area",
    "rural": "Gram Panchayat",
}
ANCHOR_KIND = {"urban": "urban", "municipal": "urban", "rural": "rural"}


def _number(value: float) -> str:
    """Format a fitted scalar compactly and deterministically (three decimals at most)."""
    return f"{round(float(value), 3):g}"


def _weights(values: list[float]) -> str:
    return "[" + ", ".join(f"{float(value):.6f}" for value in values) + "]"


def _percent(value: float) -> str:
    return f"{100.0 * float(value):.1f} %"


def _source(fit: dict, name: str) -> str:
    dataset = fit["dataset"]
    entry = fit["classes"][name]
    return (
        f"Prayas ESMI minute-wise voltage, {dataset['window_start']} to {dataset['window_end']}, "
        f"{entry['sites']} {CLASS_LABELS[name]} sites; DOI 10.7910/DVN/CLLZZM "
        f"accessed {dataset['access_date']}"
    )


def _rate_notes(fit: dict, name: str, scale: str) -> dict[str, str]:
    entry = fit["classes"][name]
    anchor = entry["anchor"]
    return {
        "rate": (
            f"scaled to the FY2024-25 {scale} supply anchor {anchor['supply_hours_per_day']:g} h/day = "
            f"{anchor['outage_min_per_day']:g} min/day; Poisson mean per calendar day"
        ),
        "weights": (
            f"fitted start-hour distribution of ESMI {name} events lasting 5 min to 24 h; normalised to sum 1"
        ),
        "median": (
            f"lognormal median of the raw ESMI {name} durations; the 15-minute grid rounds the model to a "
            f"{entry['fit']['predicted_grid_median_min']:g}-minute median"
        ),
        "sigma": (
            f"lognormal sigma from mean/median; predicts {_percent(entry['fit']['predicted_share_gt_3h'])} "
            f"of events over 3 h against {_percent(entry['events']['share_gt_3h'])} measured"
        ),
    }


def _write(path, fit: dict) -> dict[str, dict[str, float]]:
    """Rewrite the event leaves and return the values written, for printing and checking."""
    written: dict[str, dict[str, float]] = {}
    dataset = fit["dataset"]
    rewrite_leaf(
        path,
        "outage_profile",
        '"scaled_urban"',
        source=f"fitted outage profiles for #95 (docs/data-esmi.md), window {dataset['window_start']} "
        f"to {dataset['window_end']}",
        note=(
            "active profile: scaled_urban uses the four fitted leaves below; legacy_esmi reuses their shape "
            "at the unscaled level; scaled_rural and scaled_municipal select the outage_rural_* and "
            "outage_municipal_* leaves"
        ),
    )
    for name in CLASSES:
        entry = fit["classes"][name]
        notes = _rate_notes(fit, name, ANCHOR_KIND[name])
        source = _source(fit, name)
        scaled = rate_per_day(
            entry["anchor"]["outage_min_per_day"], entry["fit"]["median_min"], entry["fit"]["sigma"]
        )
        legacy = rate_per_day(
            entry["level_min_per_day"]["raw"], entry["fit"]["median_min"], entry["fit"]["sigma"]
        )
        prefix = "" if name == "urban" else f"{name}_"
        rewrite_leaf(
            path,
            "outage_rate_per_day" if not prefix else f"outage_{prefix}rate_per_day",
            _number(scaled),
            source=source,
            note=notes["rate"],
        )
        rewrite_leaf(
            path,
            "outage_start_weights" if not prefix else f"outage_{prefix}start_weights",
            _weights(entry["events"]["start_hour_weights"]),
            source=source,
            note=notes["weights"],
        )
        rewrite_leaf(
            path,
            "outage_median_min" if not prefix else f"outage_{prefix}median_min",
            _number(entry["fit"]["median_min"]),
            source=source,
            note=notes["median"],
        )
        rewrite_leaf(
            path,
            "outage_sigma" if not prefix else f"outage_{prefix}sigma",
            _number(entry["fit"]["sigma"]),
            source=source,
            note=notes["sigma"],
        )
        if name == "urban":
            offline = entry["level_min_per_day"]["offline_blocks"]
            rewrite_leaf(
                path,
                "outage_legacy_rate_per_day",
                _number(legacy),
                source=source,
                note=(
                    f"unscaled ESMI urban level {entry['level_min_per_day']['raw']:.1f} min/day "
                    f"(0 V counts as an outage, including {offline:.1f} min/day of 24 h-or-longer "
                    "monitoring-downtime blocks) spread over event-equivalents; stress case, "
                    "not a current estimate"
                ),
            )
        written[name] = {
            "scaled_rate_per_day": round(scaled, 3),
            "legacy_rate_per_day": round(legacy, 3) if name == "urban" else 0.0,
            "median_min": entry["fit"]["median_min"],
            "sigma": round(entry["fit"]["sigma"], 3),
        }
    return written


def main() -> int:
    fit = load_outage_fit()
    path = repo_root() / ASSUMPTIONS_RELPATH
    text = path.read_text(encoding="utf-8")
    if "outage_profile:" not in text:
        print(
            "config/assumptions.yaml has no events.outage_profile leaf; add the profile leaves before "
            "running this script (see commit for #95)",
            file=sys.stderr,
        )
        return 1
    written = _write(path, fit)
    cfg = load_assumptions()
    for dotted, leaf in iter_leaves(cfg):
        bounds = leaf["range"]
        nominal = leaf["value"]
        if bounds is not None and isinstance(nominal, (int, float)) and not isinstance(nominal, bool):
            if not bounds[0] <= nominal <= bounds[1]:
                print(f"{dotted}: {nominal} outside declared range {bounds}", file=sys.stderr)
                return 1
    expected = fit["dataset"]["years_used"]
    dataset = fit["dataset"]
    print(f"fitted window: {' + '.join(expected)} ({dataset['window_start']} to {dataset['window_end']})")
    print("profile  sites  rate/day  median  sigma  legacy/day  source")
    for name in CLASSES:
        entry = fit["classes"][name]
        print(
            f"{name:9s} {entry['sites']:5d} {written[name]['scaled_rate_per_day']:9.3f} "
            f"{written[name]['median_min']:6.1f} {written[name]['sigma']:6.3f} "
            f"{written[name]['legacy_rate_per_day']:10.3f}  {_source(fit, name)}"
        )
    for key in (
        "events.outage_rate_per_day",
        "events.outage_legacy_rate_per_day",
        "events.outage_rural_rate_per_day",
        "events.outage_municipal_rate_per_day",
        "events.outage_median_min",
        "events.outage_sigma",
    ):
        print(f"  {key} = {value(cfg, key)}")
    print("\nrun `make assumptions` (or `python scripts/gen_assumptions_md.py`) to regenerate the docs table")
    return 0


if __name__ == "__main__":
    sys.exit(main())
