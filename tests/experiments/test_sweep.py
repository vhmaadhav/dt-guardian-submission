"""Participation and loading sweep (#60): matrix, rule, tables, manifest and a slow smoke integration.

Fast tests use toy metric dicts (no simulation) and keep matplotlib work to one small figure. The
simulator integration is marked ``slow``; it runs ``smoke`` with both controllers on two workers.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re

import pytest

from dtg.experiments import metrics as M
from dtg.experiments import sweep as S


def toy_metrics(**overrides) -> dict:
    """Every metric key: numeric zero, 'available' reasons, then the overrides."""
    out = {key: ("available" if metric.family == "reason" else 0.0) for key, metric in M.METRICS.items()}
    out.update(overrides)
    return out


def toy_result(
    group: str,
    scenario: str,
    controller: str,
    *,
    pct: float | None = None,
    peak_kva: float = 200.0,
    max_hot_spot_c: float = 100.0,
    minutes: float = 0.0,
    ev_completion_pct: float = 99.0,
    ev_reason: str = "available",
    tod_energy_cost_inr: float = 1000.0,
    curtailed_kwh: float = 0.0,
    verified_flex_kwh: float = 0.0,
    opt_in_circuits_n: int = 0,
    opt_in_curtailed_circuits_n: int = 0,
    opt_in_curtailed_kwh: float = 0.0,
    solver_fallback_greedy_steps: int = 0,
) -> dict:
    return {
        "group": group,
        "scenario": scenario,
        "label": scenario,
        "participation_pct": pct,
        "controller": controller,
        "forecaster": "persistence",
        "bess_kwh": 0.0,
        "bess_topology": "none",
        "controller_params": {},
        "solver_fallback_greedy_steps": solver_fallback_greedy_steps,
        "opt_in_circuits_n": opt_in_circuits_n,
        "opt_in_curtailed_circuits_n": opt_in_curtailed_circuits_n,
        "opt_in_curtailed_kwh": opt_in_curtailed_kwh,
        "metrics": toy_metrics(
            peak_kva=peak_kva,
            max_hot_spot_c=max_hot_spot_c,
            minutes_over_normal_criterion_min=minutes,
            ev_completion_pct=ev_completion_pct,
            ev_reason=ev_reason,
            tod_energy_cost_inr=tod_energy_cost_inr,
            curtailed_kwh=curtailed_kwh,
            verified_flex_kwh=verified_flex_kwh,
        ),
        "spec_sha256": "a" * 64,
        "seed": 20261207,
        "config_sha256": "b" * 64,
        "n_steps": 288,
        "solver_status_counts": {"optimal": 288},
        "optimiser_fallback_events_n": 0,
        "runtime_s": 1.0,
    }


def toy_results() -> list[dict]:
    """Three flat design-hot participation levels and three loading pairs (deploy / no-deploy)."""
    rows = []
    for pct, cost in ((20.0, 1000.0), (40.0, 1000.0), (60.0, 1000.0)):
        rows += [
            toy_result(
                "participation",
                f"participation_{pct:.0f}",
                "no_control",
                pct=pct,
                peak_kva=240.0,
                max_hot_spot_c=110.0,
                tod_energy_cost_inr=cost,
                opt_in_circuits_n=81,
            ),
            toy_result(
                "participation",
                f"participation_{pct:.0f}",
                "dt_guardian",
                pct=pct,
                peak_kva=228.0,
                max_hot_spot_c=108.0,
                ev_completion_pct=math.nan,
                ev_reason="no eligible EV sessions (test)",
                tod_energy_cost_inr=cost - 10.0,
                verified_flex_kwh=151.6,
                opt_in_circuits_n=81,
            ),
        ]
    rows += [
        toy_result(
            "loading",
            "lightly_loaded",
            "no_control",
            peak_kva=130.0,
            max_hot_spot_c=90.0,
            ev_completion_pct=98.0,
        ),
        toy_result(
            "loading",
            "lightly_loaded",
            "dt_guardian",
            peak_kva=129.9,
            max_hot_spot_c=89.9,
            ev_completion_pct=math.nan,
            ev_reason="no eligible EV sessions (test)",
            tod_energy_cost_inr=1001.0,
        ),
        toy_result("loading", "hot_evening", "no_control", peak_kva=245.0, max_hot_spot_c=111.0),
        toy_result(
            "loading",
            "hot_evening",
            "dt_guardian",
            peak_kva=225.0,
            max_hot_spot_c=108.0,
            tod_energy_cost_inr=980.0,
            curtailed_kwh=6.0,
            verified_flex_kwh=20.0,
        ),
        toy_result(
            "loading",
            "overloaded_1p5",
            "no_control",
            peak_kva=300.0,
            max_hot_spot_c=125.0,
            minutes=60.0,
        ),
        toy_result(
            "loading",
            "overloaded_1p5",
            "dt_guardian",
            peak_kva=270.0,
            max_hot_spot_c=121.0,
            minutes=0.0,
            tod_energy_cost_inr=1010.0,
            curtailed_kwh=9.0,
            verified_flex_kwh=25.0,
        ),
    ]
    return rows


# ---------------------------------------------------------------- matrix


def test_matrix_is_group_scenario_controller_in_canonical_order():
    cells = S.build_cells()
    assert len(cells) == 18
    assert [(c.group, c.scenario, c.controller) for c in cells] == [
        ("participation", "participation_20", "no_control"),
        ("participation", "participation_20", "dt_guardian"),
        ("participation", "participation_40", "no_control"),
        ("participation", "participation_40", "dt_guardian"),
        ("participation", "participation_60", "no_control"),
        ("participation", "participation_60", "dt_guardian"),
        ("participation_stressed", "participation_20_stressed", "no_control"),
        ("participation_stressed", "participation_20_stressed", "dt_guardian"),
        ("participation_stressed", "participation_40_stressed", "no_control"),
        ("participation_stressed", "participation_40_stressed", "dt_guardian"),
        ("participation_stressed", "participation_60_stressed", "no_control"),
        ("participation_stressed", "participation_60_stressed", "dt_guardian"),
        ("loading", "lightly_loaded", "no_control"),
        ("loading", "lightly_loaded", "dt_guardian"),
        ("loading", "hot_evening", "no_control"),
        ("loading", "hot_evening", "dt_guardian"),
        ("loading", "overloaded_1p5", "no_control"),
        ("loading", "overloaded_1p5", "dt_guardian"),
    ]
    assert [c.participation_pct for c in cells] == [
        20.0,
        20.0,
        40.0,
        40.0,
        60.0,
        60.0,
    ] * 2 + [None] * 6
    assert {c.controller for c in cells} == {"no_control", "dt_guardian"}
    assert all(c.label == c.scenario for c in cells)


def test_controllers_keep_the_scenario_forecaster():
    cells = {c.scenario: c for c in S.build_cells(participation=(), stressed=(), loading=("hot_evening",))}
    assert cells["hot_evening"].spec["forecaster"] == {
        "name": "persistence",
        "params": {"spread_frac": 0.1},
    }
    assert cells["hot_evening"].spec["controller"] == {"name": "dt_guardian", "params": {}}


def test_loading_cells_share_one_weather_window_and_participation_keeps_its_own():
    participation = S.build_cells(stressed=(), loading=())
    assert all(c.spec["days"] == {"pick": "design_hot", "n": 3} for c in participation)
    assert all("neighbourhood.household_scale" not in c.spec.get("overrides", {}) for c in participation)
    loading = S.build_cells(participation=(), stressed=())
    assert all(c.spec["days"] == {"pick": "hottest_contiguous", "n": 3} for c in loading)


def test_stressed_participation_uses_the_overloaded_days_and_overrides():
    stressed = S.build_cells(participation=(), loading=())
    assert all(c.group == "participation_stressed" for c in stressed)
    assert all(c.spec["days"] == {"pick": "hottest_contiguous", "n": 3} for c in stressed)
    _, overloaded = S.H.scenario_spec(S.STRESSED_SOURCE_SCENARIO, fast=False)
    expected = overloaded["overrides"]["neighbourhood.household_scale"]
    assert all(
        float(c.spec["overrides"]["neighbourhood.household_scale"]) == float(expected) for c in stressed
    )
    assert {c.spec["overrides"]["neighbourhood.low_income_opt_in_share_pct"] for c in stressed} == {
        20,
        40,
        60,
    }


def test_spec_hashes_are_stable_and_building_does_not_mutate_scenarios():
    first = S.build_cells()
    second = S.build_cells()
    assert [S.H.spec_sha256(c.spec) for c in first] == [S.H.spec_sha256(c.spec) for c in second]
    assert len({S.H.spec_sha256(c.spec) for c in first}) == len(first)
    assert (S.repo_root() / "scenarios" / "lightly_loaded.yaml").exists()


def test_execution_order_starts_the_longest_cell_and_stays_complete():
    cells = S.build_cells()
    order = S.execution_order(cells)
    assert sorted(order) == list(range(len(cells)))
    first = cells[order[0]]
    assert (first.group, first.scenario, first.controller) == (
        "loading",
        "overloaded_1p5",
        "dt_guardian",
    )
    assert all(cells[index].controller == "dt_guardian" for index in order[:9])
    assert all(cells[index].controller == "no_control" for index in order[9:])


# ---------------------------------------------------------------- rule


def test_rule_thresholds_are_fixed_constants():
    assert S.DEPLOY_MIN_PEAK_REDUCTION_PCT == 5.0
    assert S.DEPLOY_MIN_HOT_SPOT_REDUCTION_C == 2.0


def test_recommendation_requires_both_principal_benefits():
    base = toy_metrics(peak_kva=100.0, max_hot_spot_c=110.0, minutes_over_normal_criterion_min=0.0)
    deploy = toy_metrics(peak_kva=94.0, max_hot_spot_c=107.0)
    no_deploy = toy_metrics(peak_kva=99.0, max_hot_spot_c=109.0)
    peak_only = toy_metrics(peak_kva=94.0, max_hot_spot_c=109.0)
    hot_only = toy_metrics(peak_kva=99.0, max_hot_spot_c=107.0)
    assert S.recommendation(deploy, base) == S.DEPLOY
    assert S.recommendation(no_deploy, base) == S.NO_DEPLOY
    assert S.recommendation(peak_only, base) == S.CONDITIONAL
    assert S.recommendation(hot_only, base) == S.CONDITIONAL


def test_criterion_breach_avoided_counts_as_thermal_benefit():
    base = toy_metrics(peak_kva=100.0, max_hot_spot_c=125.0, minutes_over_normal_criterion_min=60.0)
    avoided = toy_metrics(peak_kva=94.0, max_hot_spot_c=124.9, minutes_over_normal_criterion_min=0.0)
    assert S.recommendation(avoided, base) == S.DEPLOY
    still_breaching = toy_metrics(peak_kva=94.0, max_hot_spot_c=124.9, minutes_over_normal_criterion_min=15.0)
    assert S.recommendation(still_breaching, base) == S.CONDITIONAL
    no_peak = toy_metrics(peak_kva=99.0, max_hot_spot_c=124.9, minutes_over_normal_criterion_min=0.0)
    assert S.recommendation(no_peak, base) == S.CONDITIONAL


def test_rule_is_unavailable_without_peak_or_hot_spot():
    base = toy_metrics(peak_kva=100.0, max_hot_spot_c=110.0)
    assert S.recommendation(toy_metrics(peak_kva=math.nan, max_hot_spot_c=107.0), base) == S.UNAVAILABLE
    assert S.recommendation(toy_metrics(peak_kva=94.0, max_hot_spot_c=math.nan), base) == S.UNAVAILABLE


def test_annotate_results_adds_paired_deltas_and_loading_recommendations():
    results = S.annotate_results(toy_results())
    by_key = {(r["scenario"], r["controller"]): r for r in results}
    hot = by_key[("hot_evening", "dt_guardian")]
    assert hot["delta"]["peak_kva_delta"] == pytest.approx(225.0 - 245.0)
    assert hot["delta"]["peak_kva_pct"] == pytest.approx(100.0 * (225.0 - 245.0) / 245.0)
    assert hot["recommendation"] == S.DEPLOY
    assert by_key[("lightly_loaded", "dt_guardian")]["recommendation"] == S.NO_DEPLOY
    assert by_key[("overloaded_1p5", "dt_guardian")]["recommendation"] == S.DEPLOY
    assert by_key[("participation_20", "dt_guardian")]["recommendation"] == ""
    assert by_key[("hot_evening", "no_control")]["recommendation"] == ""


def test_annotate_results_requires_a_no_control_baseline():
    rows = [toy_result("loading", "hot_evening", "dt_guardian")]
    with pytest.raises(ValueError, match="no no_control baseline"):
        S.annotate_results(rows)


# ---------------------------------------------------------------- tables


def test_csv_has_metadata_every_metric_and_no_runtime():
    text = S.sweep_csv(S.annotate_results(toy_results()))
    header = next(csv.reader(io.StringIO(text)))
    assert header[: len(S.CELL_COLUMNS)] == list(S.CELL_COLUMNS)
    assert header[len(S.CELL_COLUMNS) : len(S.CELL_COLUMNS) + len(M.METRICS)] == list(M.METRICS)
    assert header[-len(S.DELTA_KEYS) :] == list(S.DELTA_KEYS)
    assert "runtime_s" not in header and "hostname" not in text and "timestamp" not in header


def test_nan_is_an_empty_csv_cell_and_n_a_in_markdown():
    results = S.annotate_results(toy_results())
    text = S.sweep_csv(results)
    row = next(
        r
        for r in csv.DictReader(io.StringIO(text))
        if r["scenario"] == "lightly_loaded" and r["controller"] == "dt_guardian"
    )
    assert row["ev_completion_pct"] == ""
    md = S.render_markdown(text)
    assert "| n/a |" in md
    assert "SYNTHETIC" in md


def test_markdown_shows_the_rule_banner_and_generated_recommendations():
    text = S.sweep_csv(S.annotate_results(toy_results()))
    md = S.render_markdown(text)
    assert md == S.render_markdown(text)
    assert "simulation results, not field measurements" in md
    assert "## Recommendation rule (declared before the run)" in md
    assert f"{S.DEPLOY_MIN_PEAK_REDUCTION_PCT:.1f} %" in md
    assert f"{S.DEPLOY_MIN_HOT_SPOT_REDUCTION_C:.1f} degC" in md
    assert "**do not deploy**" in md
    assert "**deploy**" in md
    assert "DT-LIGHT" in md
    assert "## Participation curve" in md and "## Loading sweep" in md
    assert "| design-hot | 20 % | no_control |" in md
    assert "| design-hot | 20 % | dt_guardian |" in md
    assert "### What the curve shows" in md
    assert "The design-hot case saturates at 20 %." in md
    assert "EV completion is `n/a`" in md
    assert "no eligible EV sessions (test)" in md


def test_curve_lines_detects_a_binding_participation_axis():
    def row(group, controller, pct, peak, hot, curtailed, circuits, fallback=0):
        return {
            "group": group,
            "controller": controller,
            "participation_pct": str(pct),
            "peak_kva": str(peak),
            "max_hot_spot_c": str(hot),
            "opt_in_curtailed_kwh": str(curtailed),
            "opt_in_circuits_n": str(circuits),
            "solver_fallback_greedy_steps": str(fallback),
        }

    binding = [
        row("participation_stressed", "no_control", 20, 320.0, 126.0, 0.0, 61),
        row("participation_stressed", "no_control", 40, 320.0, 126.0, 0.0, 71),
        row("participation_stressed", "no_control", 60, 320.0, 126.0, 0.0, 81),
        row("participation_stressed", "dt_guardian", 20, 300.0, 122.0, 12.0, 61, fallback=42),
        row("participation_stressed", "dt_guardian", 40, 290.0, 120.0, 18.0, 71, fallback=197),
        row("participation_stressed", "dt_guardian", 60, 280.0, 118.0, 22.0, 81, fallback=196),
    ]
    text = " ".join(S._curve_lines(binding))
    assert "stressed changes with opt-in share" in text
    assert "300.00 kVA at 20 % vs 280.00 kVA at 60 %" in text
    assert "12.00 vs 22.00 kWh" in text
    assert "No-control peak is identical" in text
    assert "Solver fallback-greedy steps: 42/197/196" in text


def test_curve_lines_flags_non_monotonic_response():
    def row(controller, pct, peak, hot, curtailed, circuits):
        return {
            "group": "participation_stressed",
            "controller": controller,
            "participation_pct": str(pct),
            "peak_kva": str(peak),
            "max_hot_spot_c": str(hot),
            "opt_in_curtailed_kwh": str(curtailed),
            "opt_in_circuits_n": str(circuits),
            "solver_fallback_greedy_steps": "0",
        }

    rows = [
        row("no_control", 20, 309.7, 123.3, 0.0, 61),
        row("no_control", 40, 309.7, 123.3, 0.0, 81),
        row("no_control", 60, 309.7, 123.3, 0.0, 81),
        row("dt_guardian", 20, 269.02, 113.02, 43.63, 61),
        row("dt_guardian", 40, 275.27, 116.2, 47.32, 81),
        row("dt_guardian", 60, 275.27, 116.26, 45.19, 81),
    ]
    text = " ".join(S._curve_lines(rows))
    assert "**Non-monotonic**" in text
    assert "best peak reduction is at 20 %" in text
    assert "objective" in text and "#99/#68" in text


def test_curve_lines_ignores_tied_peak_reductions():
    def row(controller, pct, peak, hot, curtailed, circuits):
        return {
            "group": "participation_stressed",
            "controller": controller,
            "participation_pct": str(pct),
            "peak_kva": str(peak),
            "max_hot_spot_c": str(hot),
            "opt_in_curtailed_kwh": str(curtailed),
            "opt_in_circuits_n": str(circuits),
            "solver_fallback_greedy_steps": "0",
        }

    rows = [
        row("no_control", 20, 309.7, 123.3, 0.0, 61),
        row("no_control", 40, 309.7, 123.3, 0.0, 81),
        row("no_control", 60, 309.7, 123.3, 0.0, 81),
        row("dt_guardian", 20, 279.5, 117.0, 35.0, 61),
        row("dt_guardian", 40, 276.195, 116.2, 47.0, 81),
        row("dt_guardian", 60, 276.195, 116.2, 47.0, 81),
    ]
    text = " ".join(S._curve_lines(rows))
    assert "**Non-monotonic**" not in text


def test_markdown_table_rows_match_csv_order():
    results = S.annotate_results(toy_results())
    md = S.render_markdown(S.sweep_csv(results))
    participation = md.split("## Participation curve")[1].split("## Loading sweep")[0]
    rows = [line for line in participation.splitlines() if line.startswith("| ")][1:]
    assert [(row.split(" | ")[0].lstrip("| "), row.split(" | ")[1]) for row in rows] == [
        ("design-hot", "20 %"),
        ("design-hot", "20 %"),
        ("design-hot", "40 %"),
        ("design-hot", "40 %"),
        ("design-hot", "60 %"),
        ("design-hot", "60 %"),
    ]
    loading = md.split("## Loading sweep")[1].split("## Recommendation")[0]
    rows = [line for line in loading.splitlines() if line.startswith("| ")][1:]
    assert [row.split(" | ")[1] for row in rows] == [
        "lightly_loaded",
        "lightly_loaded",
        "hot_evening",
        "hot_evening",
        "overloaded_1p5",
        "overloaded_1p5",
    ]


def test_markdown_surfaces_a_controller_loss_on_cost_and_ev_completion():
    md = S.render_markdown(S.sweep_csv(S.annotate_results(toy_results())))
    # lightly_loaded loses 1 INR and its EV completion is undefined; both must be visible.
    assert "| DT-LIGHT | 0.08 | 0.10 | 1 | 0.10 | n/a | 0.0 | 0.0 |" in md


# ---------------------------------------------------------------- manifest and outputs


def test_manifest_has_the_required_audit_keys():
    results = S.annotate_results(toy_results())
    manifest = S.build_manifest(results, workers=2, git_sha="f" * 40, git_dirty=False, total_runtime_s=1.5)
    for key in (
        "generator",
        "git_sha",
        "git_dirty",
        "seed",
        "cells",
        "rule",
        "metric_metadata_sha256",
        "metric_keys",
        "loading_recommendations",
        "stressed_source",
        "total_runtime_s",
    ):
        assert key in manifest
    assert manifest["stressed_source"] == S.STRESSED_SOURCE_SCENARIO
    assert set(manifest["groups"]) == set(S.GROUPS)
    assert manifest["git_sha"] == "f" * 40
    assert manifest["git_dirty"] is False
    assert manifest["seed"] == 20261207
    assert manifest["metric_metadata_sha256"] == S.metric_metadata_sha256()
    assert manifest["rule"]["peak_reduction_pct_min"] == S.DEPLOY_MIN_PEAK_REDUCTION_PCT
    assert manifest["rule"]["hot_spot_reduction_c_min"] == S.DEPLOY_MIN_HOT_SPOT_REDUCTION_C
    assert [r["scenario"] for r in manifest["loading_recommendations"]] == [
        "lightly_loaded",
        "hot_evening",
        "overloaded_1p5",
    ]
    for cell in manifest["cells"]:
        for key in (
            "spec_sha256",
            "config_sha256",
            "seed",
            "runtime_s",
            "controller_params",
            "n_steps",
            "opt_in_circuits_n",
            "opt_in_curtailed_circuits_n",
            "opt_in_curtailed_kwh",
            "solver_fallback_greedy_steps",
        ):
            assert key in cell


def test_write_outputs_writes_four_files_and_hashes(tmp_path):
    results = S.annotate_results(toy_results())
    manifest = S.build_manifest(results, workers=2, git_sha="f" * 40, git_dirty=False, total_runtime_s=1.5)
    hashes = S.write_outputs(results, tmp_path, manifest)
    assert set(hashes) == {S.CSV_NAME, S.MD_NAME, S.PNG_NAME}
    for name in (*hashes, S.MANIFEST_NAME):
        assert (tmp_path / name).exists()
    payload = json.loads((tmp_path / S.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert payload["outputs"] == hashes
    assert (tmp_path / S.PNG_NAME).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert (tmp_path / S.MD_NAME).read_text(encoding="utf-8") == S.render_markdown(
        (tmp_path / S.CSV_NAME).read_text(encoding="utf-8")
    )


def test_png_is_byte_identical_when_re_rendered(tmp_path):
    results = S.annotate_results(toy_results())
    S.plot_sweep(results, tmp_path / "a.png")
    S.plot_sweep(results, tmp_path / "b.png")
    assert (tmp_path / "a.png").read_bytes() == (tmp_path / "b.png").read_bytes()


def test_rerender_round_trip_reads_fallback_from_manifest_when_csv_is_old(tmp_path):
    results = S.annotate_results(toy_results())
    results[1]["solver_fallback_greedy_steps"] = 49
    manifest = S.build_manifest(results, workers=2, git_sha="f" * 40, git_dirty=False, total_runtime_s=1.5)
    S.write_outputs(results, tmp_path, manifest)
    # Simulate the first-run CSV, which predates the fallback column.
    path = tmp_path / S.CSV_NAME
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    header = [key for key in rows[0] if key != "solver_fallback_greedy_steps"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows([{key: row[key] for key in header} for row in rows])
    loaded = S.load_results(tmp_path)
    assert [(r["group"], r["scenario"], r["controller"]) for r in loaded] == [
        (r["group"], r["scenario"], r["controller"]) for r in results
    ]
    assert loaded[1]["solver_fallback_greedy_steps"] == 49
    assert loaded[1]["metrics"]["peak_kva"] == pytest.approx(228.0)
    assert loaded[1]["delta"]["peak_kva_pct"] == pytest.approx(100.0 * (228.0 - 240.0) / 240.0)
    payload = json.loads((tmp_path / S.MANIFEST_NAME).read_text(encoding="utf-8"))
    S.write_outputs(loaded, tmp_path, payload)
    assert (tmp_path / S.CSV_NAME).read_text(encoding="utf-8") == S.sweep_csv(results)
    assert (tmp_path / S.MD_NAME).read_text(encoding="utf-8") == S.render_markdown(S.sweep_csv(results))


def test_metrics_metadata_hash_changes_when_a_definition_changes(monkeypatch):
    before = S.metric_metadata_sha256()
    metric = M.METRICS["peak_kva"]
    monkeypatch.setitem(
        M.METRICS, "peak_kva", M.Metric(metric.family, metric.unit, "different", metric.source)
    )
    assert S.metric_metadata_sha256() != before
    assert re.fullmatch(r"[0-9a-f]{64}", before)


def test_default_workers_is_capped_at_eight(monkeypatch):
    monkeypatch.setattr(S.os, "cpu_count", lambda: 16)
    assert S.default_workers() == 8
    monkeypatch.setattr(S.os, "cpu_count", lambda: 4)
    assert S.default_workers() == 4
    monkeypatch.setattr(S.os, "cpu_count", lambda: None)
    assert S.default_workers() == 1


def test_full_run_refuses_a_dirty_tree_before_running_anything(monkeypatch):
    monkeypatch.delenv("RESULTS_ALLOW_DIRTY", raising=False)
    monkeypatch.setattr(S.H, "git_state", lambda root=None: ("0" * 40, True))
    monkeypatch.setattr(S, "run_grid", lambda *a, **k: pytest.fail("sweep must not run on a dirty tree"))
    with pytest.raises(SystemExit, match="dirty git tree"):
        S.main([])


# ---------------------------------------------------------------- full simulator run (slow)


@pytest.mark.slow
def test_smoke_with_both_controllers_writes_a_consistent_bundle(tmp_path):
    cells = S.build_cells(participation=(), stressed=(), loading=("smoke",))
    assert [(c.scenario, c.controller) for c in cells] == [
        ("smoke", "no_control"),
        ("smoke", "dt_guardian"),
    ]
    results = S.annotate_results(S.run_grid(cells, 2))
    assert [r["controller"] for r in results] == ["no_control", "dt_guardian"]
    for result in results:
        assert math.isfinite(result["metrics"]["peak_kva"])
        assert result["metrics"]["ev_reason"] != ""
    manifest = S.build_manifest(results, workers=2, git_sha="f" * 40, git_dirty=False, total_runtime_s=1.0)
    S.write_outputs(results, tmp_path, manifest)
    payload = json.loads((tmp_path / S.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert len(payload["cells"]) == 2
    assert payload["cells"][1]["controller"] == "dt_guardian"
    assert (tmp_path / S.PNG_NAME).stat().st_size > 0
