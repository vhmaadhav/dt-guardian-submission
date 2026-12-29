"""Tests for dtg.experiments.evidence (make evidence): the submission evidence table.

The tests use a small synthetic input so they do not depend on the committed results being checked out
(CI uses a sparse checkout without ``results/``). They check the arithmetic, that unfavourable results are
kept, and that a missing source is an error rather than a silently empty figure.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from dtg.experiments import evidence as E


def _headline() -> list[dict[str, str]]:
    """Two scenarios: a long outage where DT Guardian beats every baseline, and a short one where it ties."""
    rows = []
    plan = {
        # scenario: {controller: (essential_eens_kwh, max_hot_spot_c, loss_of_life_h)}
        E.STRESS: {
            "no_control": (100.0, 99.0, 5.0),
            "fixed_threshold": (100.0, 96.0, 4.0),
            "tariff_dr": (100.0, 95.0, 4.2),
            "battery_only": (70.0, 97.0, 4.6),
            "dt_guardian": (50.0, 92.0, 3.8),
        },
        "outage_4h": {
            "no_control": (20.0, 80.0, 2.0),
            "fixed_threshold": (20.0, 80.0, 2.0),
            "tariff_dr": (20.0, 80.0, 2.0),
            "battery_only": (0.0, 80.0, 2.0),
            "dt_guardian": (0.0, 80.0, 2.0),
        },
        E.HOT: {
            "no_control": (0.0, 101.0, 10.0),
            "fixed_threshold": (0.0, 99.0, 8.0),
            "tariff_dr": (0.0, 97.0, 7.0),
            "battery_only": (0.0, 101.0, 10.0),
            "dt_guardian": (0.0, 92.0, 6.0),
        },
        # The other life scenarios share one row set; the controller values are what matter.
    }
    for name in (E.HEATWAVE, E.OVERLOADED, E.LEGACY):
        plan[name] = {c: v for c, v in plan[E.HOT].items()}

    for scenario, controllers in plan.items():
        for controller, (eens, hot, lol) in controllers.items():
            rows.append(
                {
                    "scenario": scenario,
                    "controller": controller,
                    "essential_eens_kwh": str(eens),
                    "max_hot_spot_c": str(hot),
                    "loss_of_life_h": str(lol),
                }
            )
    return rows


def _econ(bridge_break_even: float = 18.6) -> list[dict[str, str]]:
    return [
        {
            "segment": "below_watchlist",
            "break_even_outage_days_per_year": "99",
            "resilience_annual_inr_point": "41188",
            "resilience_value_inr_year_point": "1000",
        },
        {
            "segment": "bridge",
            "break_even_outage_days_per_year": str(bridge_break_even),
            "resilience_annual_inr_point": "58038",
            "resilience_value_inr_year_point": "1138996",
        },
    ]


def _fit() -> dict:
    """Two site classes; the long-outage share is the field the report reads."""
    return {
        "classes": {
            "urban": {"sites": 55, "events": {"site_day_share_with_gt_3h": 0.0171}},
            "rural": {"sites": 46, "events": {"site_day_share_with_gt_3h": 0.244}},
        }
    }


# ------------------------------------------------------------------------------------------------
def test_margin_uses_the_best_simple_baseline_and_keeps_the_tie() -> None:
    rows = E.margin_rows(_headline())
    long = next(
        r for r in rows if r["key"] == "essential_eens_vs_best_baseline" and r["scenario"] == E.STRESS
    )
    assert long["comparator"] == "battery_only"  # 70 kWh is the best of the three
    assert long["comparator_value"] == 70.0 and long["value"] == 50.0
    short = next(
        r for r in rows if r["key"] == "essential_eens_vs_best_baseline" and r["scenario"] == "outage_4h"
    )
    assert short["comparator_value"] == 0.0  # a battery alone already solves the short outage


def test_clear_margin_rule_excludes_a_tie_and_a_small_gain() -> None:
    rows = E.margin_rows(_headline())
    split = E.scenarios_with_clear_margin(rows, "essential_eens_vs_best_baseline", min_abs=1.0, min_pct=5.0)
    assert split["clear"] == [E.STRESS]
    assert sorted(split["not_clear"]) == sorted(["outage_4h", E.HOT, E.HEATWAVE, E.OVERLOADED, E.LEGACY])


def test_thermal_margin_is_counted_separately() -> None:
    rows = E.margin_rows(_headline())
    split = E.scenarios_with_clear_margin(rows, "max_hot_spot_vs_best_baseline", min_abs=2.0, min_pct=0.0)
    assert sorted(split["clear"]) == sorted([E.STRESS, E.HOT, E.HEATWAVE, E.OVERLOADED, E.LEGACY])


def test_life_reduction_is_signed_and_keeps_the_unfavourable_case() -> None:
    plan = _headline()
    # Make the legacy-style case: DT Guardian ages the transformer more than no control.
    for r in plan:
        if r["scenario"] == "outage_4h" and r["controller"] == "dt_guardian":
            r["loss_of_life_h"] = "2.5"
    rows = E.life_rows(plan)
    unfav = next(
        r
        for r in rows
        if r["key"] == "loss_of_life_reduction_vs_no_control_pct" and r["scenario"] == "outage_4h"
    )
    assert unfav["value"] == pytest.approx(-25.0)  # 2.0 -> 2.5 is 25 % MORE loss of life


def test_break_even_and_measured_frequency_are_compared_in_days_per_year() -> None:
    rows = E.economics_rows(_econ(bridge_break_even=18.6), _fit())
    be = next(r for r in rows if r["key"] == "break_even_long_outage_days_per_year")
    assert be["value"] == 18.6
    rural = next(r for r in rows if r["key"] == "esmi_long_outage_days_per_year_rural")
    urban = next(r for r in rows if r["key"] == "esmi_long_outage_days_per_year_urban")
    assert rural["value"] == pytest.approx(365.25 * 0.244)
    assert urban["value"] == pytest.approx(365.25 * 0.0171)
    assert rural["value"] > be["value"] > urban["value"]


def test_missing_bridge_segment_is_an_error_not_a_zero() -> None:
    with pytest.raises(E.MissingEvidence):
        E.economics_rows([r for r in _econ() if r["segment"] != "bridge"], _fit())


def test_missing_source_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(E.MissingEvidence):
        E.build(tmp_path)


def test_build_writes_a_manifest_that_names_every_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A tiny tree with only the inputs the report reads; no git, so git state is "unknown and dirty".
    (tmp_path / "results").mkdir()
    (tmp_path / "data" / "real_optional").mkdir(parents=True)
    import csv

    with (tmp_path / "results" / "headline.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(_headline()[0]))
        writer.writeheader()
        writer.writerows(_headline())
    with (tmp_path / "results" / "economics.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(_econ()[0]))
        writer.writeheader()
        writer.writerows(_econ())
    (tmp_path / "data" / "real_optional" / "esmi_outage_fit.json").write_text(json.dumps(_fit()))

    monkeypatch.setattr(E, "repo_root", lambda: tmp_path)
    markdown, csv_out, manifest = E.build()
    assert "rural" in markdown and "18.6" in markdown
    assert set(manifest["sources"]) == {
        "results/headline.csv",
        "results/economics.csv",
        "data/real_optional/esmi_outage_fit.json",
    }
    # headline_vs_no_control.csv is optional, so it is simply not listed when absent.
    assert manifest["git_dirty"] is True
    assert "results_version" not in manifest  # no source manifests present -> no release label
    assert math.isnan(manifest["rows"][0]["comparator_value"]) or isinstance(
        manifest["rows"][0]["comparator_value"], float
    )


def test_readme_headline_matches_committed_results() -> None:
    """README.md states the headline result in prose; keep it equal to results/headline.csv."""
    import csv

    root = Path(__file__).resolve().parents[2]
    headline = root / "results" / "headline.csv"
    readme = root / "README.md"
    if not headline.is_file() or not readme.is_file():
        pytest.skip("README.md or results/headline.csv is not checked out")
    with headline.open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["scenario"] == "outage_6h_30kwh_busbar"]
    text = readme.read_text(encoding="utf-8")
    for controller in ("no_control", "tariff_dr", "battery_only", "dt_guardian"):
        value = next(float(r["essential_eens_kwh"]) for r in rows if r["controller"] == controller)
        assert f"{value:.1f} kWh" in text, f"README headline is stale for {controller}: {value:.1f}"


def test_monte_carlo_rows_use_paired_samples_and_count_ties_as_not_wins(tmp_path: Path) -> None:
    """mc_rows must pair by sample, respect the metric direction and not count a tie as a win."""
    import csv

    # 4 paired worlds. Lower essential_eens_kwh is better.
    # dt_guardian beats battery_only in worlds 1-3 and ties in world 4 -> win rate 0.75.
    # tariff_dr equals dt_guardian in every world -> win rate 0.0 (ties are not wins).
    plan = {
        "dt_guardian": [10.0, 10.0, 10.0, 10.0],
        "battery_only": [20.0, 15.0, 12.0, 10.0],
        "tariff_dr": [10.0, 10.0, 10.0, 10.0],
        "no_control": [30.0, 30.0, 30.0, 30.0],
    }
    (tmp_path / "results" / "mc").mkdir(parents=True)
    with (tmp_path / "results" / "mc" / "samples.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["sample", "scenario", "controller", "essential_eens_kwh"])
        writer.writeheader()
        for controller, values in plan.items():
            for sample, value in enumerate(values):
                writer.writerow(
                    {
                        "sample": sample,
                        "scenario": "outage_sampled",
                        "controller": controller,
                        "essential_eens_kwh": value,
                    }
                )
    rows = E.mc_rows(tmp_path)
    win = {r["controller"]: r for r in rows if r["key"] == "win_rate"}
    assert win["battery_only"]["value"] == pytest.approx(0.75)
    assert win["tariff_dr"]["value"] == pytest.approx(0.0)
    assert win["no_control"]["value"] == pytest.approx(1.0)
    assert all(r["comparator_value"] == 4.0 for r in rows)  # every comparison is over all 4 paired worlds
    med = {r["controller"]: r for r in rows if r["key"] == "median_improvement"}
    assert med["battery_only"]["value"] == pytest.approx(3.5)
    # improvements 10, 5, 2, 0 -> the median of four values is the mean of the middle two


def test_monte_carlo_section_is_empty_until_a_run_is_committed(tmp_path: Path) -> None:
    assert E.mc_rows(tmp_path) == []
