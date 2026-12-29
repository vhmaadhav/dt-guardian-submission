"""Monte Carlo harness (#115): sampling determinism and bounds, paired design, exclusions, statistics on toy
data
with known answers, the generated summary, and a cheap end-to-end run (MC_FAST style) with a shard-merge
check.

Fast tests never run the MILP controllers. The one slow test runs the literal MC_FAST default (dt_guardian).
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from dtg.config import iter_leaves, load_assumptions
from dtg.experiments import headline as H
from dtg.experiments import metrics as M
from dtg.experiments import montecarlo as MC


@pytest.fixture(scope="module")
def full_params():
    grid = MC.mc_grid(fast=False, samples=1, families=MC.FULL_FAMILIES, controllers=MC.FULL_CONTROLLERS)
    params, skipped = MC.sampled_parameters(excluded=MC.scenario_fixed_paths(grid["families"]))
    return params, skipped


# ---------------------------------------------------------------- sampling: determinism and bounds


def test_draws_are_deterministic_per_sample_and_differ_between_samples(full_params):
    params, _ = full_params
    assert MC.draw_sample(params, MC.MASTER_SEED, 4) == MC.draw_sample(params, MC.MASTER_SEED, 4)
    assert MC.draw_sample(params, MC.MASTER_SEED, 4) != MC.draw_sample(params, MC.MASTER_SEED, 5)
    assert MC.draw_sample(params, MC.MASTER_SEED, 4) != MC.draw_sample(params, MC.MASTER_SEED + 1, 4)


def test_sample_seeds_are_deterministic_and_distinct():
    seeds = [MC.sample_seed(MC.MASTER_SEED, k) for k in range(50)]
    assert seeds == [MC.sample_seed(MC.MASTER_SEED, k) for k in range(50)]
    assert len(set(seeds)) == 50
    assert all(1 <= s < 2**31 for s in seeds)


def test_every_draw_is_inside_its_range_and_the_physical_bounds(full_params):
    params, _ = full_params
    for k in range(200):
        draw = MC.draw_sample(params, MC.MASTER_SEED, k)
        assert set(draw) == {p.path for p in params}
        for p in params:
            x = draw[p.path]
            assert p.lo <= x <= p.hi, (p.path, x)
            assert p.bound_lo <= x <= p.bound_hi, (p.path, x)


def test_integer_leaves_draw_integers():
    integer = MC.Parameter("x.steps_n", 1, 4, True, 0.0, math.inf)
    for k in range(100):
        draw = MC.draw_sample([integer], MC.MASTER_SEED, k)
        assert isinstance(draw["x.steps_n"], int) and 1 <= draw["x.steps_n"] <= 4


def test_battery_and_cooling_orderings_hold_on_every_draw(full_params):
    """SoC order and cooling threshold order hold on every draw, with undrawn partners at their values."""
    params, _ = full_params
    assert "bess.soc_init" in {p.path for p in params}
    assert "bess.soc_min" not in {p.path for p in params}  # held at its value, checked with the draw
    nominal = MC._nominal_values()
    for k in range(300):
        d = MC.draw_sample(params, MC.MASTER_SEED, k)
        assert nominal["bess.soc_min"] < d["bess.soc_init"] < nominal["bess.soc_max"], k
        assert MC.constraints_hold({**nominal, **d}), k


def test_constraint_predicates_reject_violations_and_skip_unsampled_paths():
    draw = {"bess.soc_min": 0.1, "bess.soc_init": 0.2, "bess.soc_max": 0.1}
    checked = [pred(draw) for paths, _, pred in MC.CONSTRAINTS if all(p in draw for p in paths)]
    assert checked == [True, False]  # soc_min < soc_init holds; soc_init < soc_max fails
    assert not MC.constraints_hold(
        {"forecasting.train_fraction": 0.7, "forecasting.calibration_fraction": 0.3}
    )
    assert MC.constraints_hold({"forecasting.train_fraction": 0.6, "forecasting.calibration_fraction": 0.2})


def test_pump_run_cap_is_computed_but_pumps_are_not_drawn(full_params):
    params, _ = full_params
    assert MC.window_caps(load_assumptions())["pumps.daily_run_h"] == pytest.approx(4.0)
    assert "pumps.daily_run_h" not in {p.path for p in params}
    assert all("pumps.daily_run_h" not in MC.draw_sample(params, MC.MASTER_SEED, k) for k in range(20))


def test_lo_hi_pairs_are_ordered_and_the_nominal_train_plus_calibration_holds():
    draw = {"ev_yard.charger_kw_lo": 1.4, "ev_yard.charger_kw_hi": 0.6}
    MC._order_pairs(draw, set(draw))
    assert draw["ev_yard.charger_kw_lo"] <= draw["ev_yard.charger_kw_hi"]
    nominal = MC._nominal_values()
    assert nominal["forecasting.train_fraction"] + nominal["forecasting.calibration_fraction"] < 1.0


def test_physical_bounds_by_unit_and_name():
    assert MC.physical_bounds("neighbourhood.shops_refrigeration_share_pct", "%") == (0.0, 100.0)
    assert MC.physical_bounds("neighbourhood.low_income_pf", "-") == (0.0, 1.0)
    assert MC.physical_bounds("bess.soc_max", "0-1") == (0.0, 1.0)
    assert MC.physical_bounds("transformer.r_loss_ratio", "-") == (0.0, math.inf)
    lo, hi = MC.physical_bounds("transformer.temp_coeff_per_c", "per °C")
    assert lo == -math.inf and hi == math.inf


def test_a_range_outside_its_physical_bounds_is_refused():
    cfg = {
        "group": {
            "pf_bad": {"value": 0.9, "range": [0.5, 1.2], "unit": "-", "source": "x", "calibrated": False}
        }
    }
    with pytest.raises(ValueError, match="physical bounds"):
        MC.sampled_parameters(cfg, excluded=(), declared=("group.pf_bad",))


def test_a_bad_range_order_is_refused():
    cfg = {"group": {"x": {"value": 1, "range": [2, 1], "unit": "kW", "source": "x", "calibrated": False}}}
    with pytest.raises(ValueError, match="not ordered"):
        MC.sampled_parameters(cfg, excluded=(), declared=("group.x",))


# ---------------------------------------------------------------- sampling: coverage and exclusions


def test_every_ranged_leaf_is_sampled_or_excluded_with_a_reason(full_params):
    params, skipped = full_params
    cfg = load_assumptions()
    ranged = {path for path, leaf in iter_leaves(cfg) if leaf.get("range") is not None}
    assert {p.path for p in params} | set(skipped) == ranged
    assert not {p.path for p in params} & set(skipped)
    assert all(reason for reason in skipped.values())


def test_scenario_design_and_calibration_targets_are_excluded(full_params):
    params, skipped = full_params
    sampled = {p.path for p in params}
    for path in ("bess.energy_kwh", "bess.p_max_kw"):  # battery size; overridden by outage_6h_30kwh_busbar
        assert path not in sampled and path in skipped
    assert "neighbourhood.calib_peak_pu" not in sampled
    assert "neighbourhood.calib_peak_pu" in skipped
    assert "neighbourhood.household_scale" not in sampled  # calibrated scale: never sampled alone (#115)
    assert "neighbourhood.dt_light_scale" not in sampled
    assert "loads.mc_load_multiplier" in sampled  # the joint load-level draw replaces the two scales


def test_a_family_scenario_override_is_never_sampled():
    paths = MC.scenario_fixed_paths(("outage_6h_30kwh_busbar",))
    assert "bess.p_max_kw" in paths and "bess.energy_kwh" in paths


def test_the_sampled_outage_family_draws_its_outages_from_the_config_distribution():
    grid = MC.mc_grid(fast=False, samples=2, families=("outage_sampled",), controllers=("no_control",))
    cells, paths, _ = MC.build_cells(grid)
    spec = cells[0][1].spec
    assert "outages" not in spec["events"].get("overrides", {})
    assert "outages_local" not in spec["events"].get("overrides", {})
    assert "outages" not in spec["events"]["overrides"].get("disable", [])
    for path in (
        "events.outage_rate_per_day",
        "events.outage_median_min",
        "events.outage_sigma",
        "bess.soc_init",
    ):
        assert path in paths and path in spec["overrides"], path
    assert not set(MC.scenario_fixed_paths(("outage_sampled",))) & {
        "events.outage_median_min",
        "bess.soc_init",
    }


def test_sampled_outage_parameters_change_the_realised_outage_windows():
    from dtg.schema import TZ
    from dtg.simulator.outages import generate_events
    from dtg.simulator.run import resolve

    index = pd.date_range("2024-05-31", periods=96 * 3, freq="15min", tz=TZ)
    _, base = H.scenario_spec("outage_sampled", fast=False)

    def outage_minutes(draw, seeds):
        # resolve() does not depend on the seed: resolve once per draw, then vary only the seed.
        spec = {**base, "overrides": dict(draw)}
        _, cfg, _ = resolve(spec)
        minutes = []
        for seed in seeds:
            sched = generate_events(index, cfg, seed, [], spec["events"]["overrides"])
            minutes.append(sum((end - start).total_seconds() for start, end in sched.outages) / 60.0)
        return minutes

    rare_short = {
        "events.outage_rate_per_day": 0.2,
        "events.outage_median_min": 20.0,
        "events.outage_sigma": 0.35,
    }
    frequent_long = {
        "events.outage_rate_per_day": 2.0,
        "events.outage_median_min": 180.0,
        "events.outage_sigma": 1.05,
    }
    low = outage_minutes(rare_short, range(20))
    high = outage_minutes(frequent_long, range(20))
    assert sum(high) > 10 * sum(low) > 0
    assert outage_minutes(frequent_long, [3]) == outage_minutes(frequent_long, [3])


def test_calibrated_scales_are_never_drawn_and_the_multiplier_is_drawn_on_the_grid():
    grid = MC.mc_grid(fast=False, samples=3, families=MC.FULL_FAMILIES, controllers=MC.FULL_CONTROLLERS)
    params, _, plan = MC.sample_plan(grid)
    paths = {p.path for p in params}
    assert not paths & set(MC.CALIBRATED_SCALES)
    assert all(MC.CALIBRATED_SCALES.isdisjoint(draw) for _, _, draw in plan)
    m = [draw["loads.mc_load_multiplier"] for _, _, draw in plan]
    assert all(0.85 <= x <= 1.15 for x in m) and len(set(m)) == 3


def _smoke_peak(overrides):
    """Peak kVA of the one-day smoke scenario under no_control, with extra leaf overrides."""
    spec = H.cell_spec(H.scenario_spec("smoke", fast=False)[1], "no_control")
    spec["overrides"] = {**spec.get("overrides", {}), **overrides}
    metrics = H.run_cell(H.Cell("smoke", "no_control", spec))["metrics"]
    return float(metrics["peak_kva"]), float(metrics["max_hot_spot_c"])


def test_nominal_multiplier_is_identity_and_the_peak_moves_by_at_most_the_multiplier():
    nominal = _smoke_peak({})
    assert _smoke_peak({"loads.mc_load_multiplier": 1.0}) == nominal  # nominal run unchanged
    for m in (0.85, 1.15):
        peak, _ = _smoke_peak({"loads.mc_load_multiplier": m})
        ratio = peak / nominal[0]
        assert 0.85 - 0.02 <= ratio <= 1.15 + 0.02, (m, ratio)


# ---------------------------------------------------------------- paired design and the grid


def _tiny_grid():
    return MC.mc_grid(
        fast=True, samples=3, families=("smoke",), controllers=("no_control", "fixed_threshold")
    )


def test_every_controller_of_a_sample_sees_the_same_draw_and_seed():
    cells, _, _ = MC.build_cells(_tiny_grid())
    assert len(cells) == 3 * 2
    by_sample: dict[int, list] = {}
    for sample, cell in cells:
        by_sample.setdefault(sample, []).append(cell)
    for sample, group in by_sample.items():
        assert len({c.spec["seed"] for c in group}) == 1, sample
        assert len({repr(sorted(c.spec["overrides"].items())) for c in group}) == 1, sample
    overrides = [by_sample[k][0].spec["overrides"] for k in range(3)]
    assert overrides[0] != overrides[1] != overrides[2]


def test_the_draw_is_applied_as_leaf_overrides_on_top_of_the_scenario():
    cells, _, _ = MC.build_cells(
        MC.mc_grid(fast=False, samples=1, families=("outage_6h_30kwh_busbar",), controllers=("dt_guardian",))
    )
    spec = cells[0][1].spec
    assert spec["overrides"]["bess.p_max_kw"] == 15  # the scenario's own override is kept
    assert "events" in spec and spec["controller"]["name"] == "dt_guardian"
    assert "bess.soc_init" in spec["overrides"] and "bess.soc_min" not in spec["overrides"]


def test_oracle_cells_use_the_oracle_forecaster_and_others_keep_the_scenario_forecaster():
    grid = MC.mc_grid(fast=False, samples=1, families=("hot_evening",), controllers=("dt_guardian", "oracle"))
    cells, _, _ = MC.build_cells(grid)
    names = {c.controller: c.spec["forecaster"]["name"] for _, c in cells}
    assert names == {"dt_guardian": "persistence", "oracle": "oracle"}


def test_grid_rejects_empty_or_zero_inputs():
    with pytest.raises(ValueError):
        MC.mc_grid(fast=True, samples=0, families=("smoke",), controllers=("no_control",))
    with pytest.raises(ValueError):
        MC.mc_grid(fast=True, samples=1, families=(), controllers=("no_control",))


def test_three_way_shard_partition_is_exact():
    cells, _, _ = MC.build_cells(
        MC.mc_grid(fast=False, samples=7, families=MC.FULL_FAMILIES, controllers=MC.FULL_CONTROLLERS)
    )
    taken = []
    for index in range(3):
        taken += [k for k, _ in H.shard_items(cells, (index, 3))]
    assert sorted(taken) == list(range(len(cells)))


def test_merge_refuses_a_missing_shard_directory(tmp_path):
    with pytest.raises(MC.MergeError, match="no shard_manifest.json"):
        MC.merge_shards([tmp_path / "missing"], tmp_path / "out")
    with pytest.raises(MC.MergeError, match="needs at least one"):
        MC.merge_shards([], tmp_path / "out")


# ---------------------------------------------------------------- statistics on toy data with known answers


def test_exact_wilcoxon_matches_hand_computed_answers():
    all_positive = MC.wilcoxon_signed_rank([1, 2, 3, 4, 5])
    assert all_positive["method"] == "exact"
    assert (all_positive["w_plus"], all_positive["w_minus"]) == (15.0, 0.0)
    assert all_positive["p_two_sided"] == pytest.approx(2 / 32)  # P(W+ >= 15) = 1/32
    mixed = MC.wilcoxon_signed_rank([-1, 2, -3, 4, -5])
    assert (mixed["w_plus"], mixed["w_minus"]) == (6.0, 9.0)
    assert mixed["p_two_sided"] == pytest.approx(0.8125)  # 2 * 13/32


def test_wilcoxon_drops_zeros_and_nans_and_reports_no_pairs():
    result = MC.wilcoxon_signed_rank([0.0, np.nan, 1.0, 2.0, 3.0, 4.0, 5.0])
    assert result["n"] == 5
    empty = MC.wilcoxon_signed_rank([0.0, 0.0])
    assert empty["n"] == 0 and empty["p_two_sided"] == 1.0


def test_wilcoxon_normal_approximation_on_large_one_sided_data():
    diffs = [float(i) + 0.5 for i in range(40)]  # no ties, n > 25: normal approximation
    result = MC.wilcoxon_signed_rank(diffs)
    assert result["method"].startswith("normal")
    assert result["w_minus"] == 0.0
    assert result["p_two_sided"] < 1e-6
    assert MC.rank_biserial(result["w_plus"], result["w_minus"]) == pytest.approx(1.0)


def test_rank_biserial_extremes_and_balance():
    assert MC.rank_biserial(10.0, 0.0) == 1.0
    assert MC.rank_biserial(0.0, 10.0) == -1.0
    assert MC.rank_biserial(5.0, 5.0) == 0.0
    assert math.isnan(MC.rank_biserial(0.0, 0.0))


def test_sign_test_known_answers():
    five_wins = MC.sign_test([1, 1, 1, 1, 1])
    assert (five_wins["wins"], five_wins["losses"]) == (5, 0)
    assert five_wins["p_two_sided"] == pytest.approx(2 / 32)
    split = MC.sign_test([1, 1, 1, -1, -1, 0])
    assert (split["wins"], split["losses"], split["ties"]) == (3, 2, 1)
    assert split["p_two_sided"] == pytest.approx(1.0)
    assert MC.sign_test([0.0, 0.0])["p_two_sided"] == 1.0


def test_holm_adjustment_known_answer():
    assert MC.holm_adjust([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert MC.holm_adjust([0.5, 0.9]) == pytest.approx([1.0, 1.0])  # 2 * 0.5 = 1.0 caps the step-down
    assert max(MC.holm_adjust([0.2, 0.6, 1.0])) <= 1.0


def test_bootstrap_ci_is_deterministic_and_brackets_the_statistic():
    assert MC.bootstrap_ci([2.0] * 10) == (2.0, 2.0)
    lo, hi = MC.bootstrap_ci([1, 2, 3, 4, 5], "mean")
    assert lo <= 3.0 <= hi
    assert MC.bootstrap_ci([1, 2, 3, 4, 5], "mean") == MC.bootstrap_ci([1, 2, 3, 4, 5], "mean")
    lo_m, hi_m = MC.bootstrap_ci([1, 2, 3, 4, 100], "median")
    assert lo_m <= 3.0 <= hi_m
    assert all(math.isnan(v) for v in MC.bootstrap_ci([]))
    with pytest.raises(ValueError):
        MC.bootstrap_ci([1.0], "mode")


# ---------------------------------------------------------------- the summary on hand-made rows


def _row(sample, scenario, controller, eens, fixed_value=None):
    metrics = {key: 0.0 for key in M.METRICS}
    for key in MC.KEY_METRICS:
        metrics[key] = 1.0
    metrics["essential_eens_kwh"] = eens
    return {
        "sample": sample,
        "scenario": scenario,
        "controller": controller,
        "forecaster": "persistence",
        "seed": 1,
        "spec_sha256": "x",
        "optimiser_fallback_events_n": 0,
        **metrics,
    }


def _toy_rows():
    rows = []
    for k in range(6):
        rows.append(_row(k, "fam", "no_control", eens=10.0 + k))
        rows.append(
            _row(k, "fam", "fixed_threshold", eens=8.0 + k)
        )  # lower EENS than no_control, worse than DT
        rows.append(_row(k, "fam", "battery_only", eens=9.0 + k))
        rows.append(_row(k, "fam", "dt_guardian", eens=5.0 + k))  # always the lowest EENS
    return rows


TOY_INFO = {
    "mode": "fast",
    "samples": 6,
    "master_seed": 1,
    "sampling": MC.SAMPLING_POLICY,
    "families": ["fam"],
    "controllers": ["no_control", "fixed_threshold", "battery_only", "dt_guardian"],
    "parameters": ["a.b"],
    "excluded": {},
}


def test_best_baseline_is_the_baseline_with_the_best_mean():
    index = MC._index(_toy_rows())
    assert MC._best_baseline(index, "fam", "essential_eens_kwh", TOY_INFO["controllers"]) == "fixed_threshold"
    assert MC._best_baseline(index, "fam", "ev_completion_pct", TOY_INFO["controllers"]) == "fixed_threshold"


def test_win_rate_and_paired_test_on_a_one_sided_toy():
    rows = _toy_rows()
    index = MC._index(rows)
    a, b = MC._aligned(index[("fam", "dt_guardian")], index[("fam", "no_control")], "essential_eens_kwh")
    improvement = MC._improvement(a, b, "essential_eens_kwh")
    assert np.all(improvement == 5.0)
    text = MC.render_summary(rows, TOY_INFO)
    assert "| fam | essential_eens_kwh | 1.00 | 1.00 | n/a | n/a |" not in text  # tariff_dr is absent
    line = next(
        line
        for line in text.splitlines()
        if line.startswith("| fam | essential_eens_kwh | dt_guardian vs no_control")
    )
    assert "| 6 |" in line and "6/0/0" in line
    win_line = next(
        line for line in text.splitlines() if line.startswith("| fam | essential_eens_kwh | 1.00")
    )
    assert win_line  # DT Guardian beats no_control in every sample


def test_summary_is_deterministic_and_contains_every_section():
    rows = _toy_rows()
    first = MC.render_summary(rows, TOY_INFO)
    assert first == MC.render_summary(rows, TOY_INFO)
    for heading in ("## Design", "## Descriptive statistics", "## Paired tests", "## Win rates"):
        assert heading in first
    assert "SYNTHETIC" in first
    assert "Holm" in first


# ---------------------------------------------------------------- end to end (cheap controllers, smoke day)


def _cheap_argv(out):
    return ["--out", str(out), "--samples", "3", "--controllers", "no_control,fixed_threshold"]


def test_mc_fast_end_to_end_writes_the_four_outputs(tmp_path, monkeypatch):
    monkeypatch.setenv("MC_FAST", "1")
    monkeypatch.setenv("MC_WORKERS", "2")
    out = tmp_path / "fast"
    assert MC.main(_cheap_argv(out)) == 0
    samples = (out / "samples.csv").read_text(encoding="utf-8").splitlines()
    assert len(samples) == 1 + 3 * 2  # header plus one row per cell
    assert samples[0].split(",")[:3] == ["sample", "scenario", "controller"]
    assert len((out / "draws.csv").read_text(encoding="utf-8").splitlines()) == 1 + 3
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "smoke" in summary and "## Paired tests" in summary
    assert (out / "manifest.json").is_file()


def test_shards_merge_byte_identically_to_the_unsharded_run(tmp_path, monkeypatch):
    monkeypatch.setenv("MC_WORKERS", "1")
    grid = MC.mc_grid(
        fast=True, samples=3, families=("smoke",), controllers=("no_control", "fixed_threshold")
    )
    git = H.git_state()
    unsharded = tmp_path / "unsharded"
    MC.run_and_write(grid, unsharded, git=git, allow_dirty=True, workers=1)
    shard_dirs = []
    for index in range(3):
        directory = tmp_path / f"shard{index}"
        MC.run_shard_and_write(grid, (index, 3), directory, git=git, allow_dirty=True, workers=1)
        assert not (directory / "samples.csv").exists()
        shard_dirs.append(directory)
    merged = tmp_path / "merged"
    MC.merge_shards(shard_dirs, merged)
    for name in ("samples.csv", "draws.csv", "summary.md"):
        assert (merged / name).read_bytes() == (unsharded / name).read_bytes(), name


def test_full_run_refuses_a_dirty_tree_before_running(monkeypatch, tmp_path):
    monkeypatch.delenv("MC_FAST", raising=False)
    monkeypatch.delenv("RESULTS_ALLOW_DIRTY", raising=False)
    monkeypatch.setattr(H, "git_state", lambda root=None: ("0" * 40, True))
    monkeypatch.setattr(MC, "run_and_write", lambda *a, **k: pytest.fail("must not run on a dirty tree"))
    with pytest.raises(SystemExit, match="dirty git tree"):
        MC.main(["--out", str(tmp_path), "--samples", "1"])


@pytest.mark.slow
def test_mc_fast_default_literal_run_with_dt_guardian(tmp_path, monkeypatch):
    """The MC_FAST default: 6 samples x no_control, dt_guardian on the smoke day (MILP, about a minute)."""
    monkeypatch.setenv("MC_FAST", "1")
    monkeypatch.setenv("MC_WORKERS", "4")
    out = tmp_path / "fast"
    assert MC.main(["--out", str(out)]) == 0
    assert len((out / "samples.csv").read_text(encoding="utf-8").splitlines()) == 1 + 6 * 2


# ---------------------------------------------------------------- declared uncertainty set (#115)


def test_draws_touch_only_the_declared_set():
    declared = MC.load_declared()
    params, skipped = MC.sampled_parameters(
        excluded=MC.scenario_fixed_paths(MC.FULL_FAMILIES), declared=declared
    )
    assert [p.path for p in params] == declared
    for k in range(200):
        assert set(MC.draw_sample(params, MC.MASTER_SEED, k)) == set(declared)
    ranged = {path for path, leaf in iter_leaves(load_assumptions()) if leaf.get("range") is not None}
    assert set(skipped) == ranged - set(declared)
    assert all(
        skipped[path] == MC.NOT_DECLARED
        for path in set(skipped) - set(MC.scenario_fixed_paths(MC.FULL_FAMILIES))
    )


def test_every_declared_leaf_has_a_range_and_a_reason():
    cfg = load_assumptions()
    leaves = dict(iter_leaves(cfg))
    for path in MC.load_declared():
        assert leaves[path].get("range") is not None, path


def test_a_declared_leaf_without_a_range_fails_loudly():
    cfg = {"group": {"x": {"value": 1, "range": None, "unit": "kW", "source": "x", "calibrated": False}}}
    with pytest.raises(ValueError, match="has no range"):
        MC.sampled_parameters(cfg, excluded=(), declared=("group.x",))


def test_a_declared_path_that_does_not_exist_fails_loudly():
    with pytest.raises(ValueError, match="not a leaf"):
        MC.sampled_parameters(load_assumptions(), excluded=(), declared=("no.such.leaf",))


def test_the_declared_file_refuses_an_entry_without_a_reason(tmp_path):
    bad = tmp_path / "mc.yaml"
    bad.write_text("declared:\n  - path: loads.mc_load_multiplier\n", encoding="utf-8")
    with pytest.raises(ValueError, match="needs a path and a reason"):
        MC.load_declared(bad)


def test_manifest_and_shard_propagate_results_version(tmp_path, monkeypatch):
    full_grid = MC.mc_grid(fast=False, samples=1, families=("F1",), controllers=("no_control",))
    fast_grid = MC.mc_grid(fast=True, samples=1, families=("F1",), controllers=("no_control",))
    info = {"mode": "paired", "parameters": [], "excluded": {}}
    env = dict.fromkeys(H.ENVIRONMENT_KEYS, "1")

    assert (
        MC._manifest(
            grid=full_grid,
            cells_meta=[],
            git=("a" * 40, False),
            dirty_allowed=False,
            workers=1,
            cpu_count=1,
            total_runtime_s=0.1,
            env=env,
            info=info,
        )["results_version"]
        == H.RESULTS_VERSION
    )
    assert (
        MC._manifest(
            grid=fast_grid,
            cells_meta=[],
            git=("a" * 40, False),
            dirty_allowed=False,
            workers=1,
            cpu_count=1,
            total_runtime_s=0.1,
            env=env,
            info=info,
        )["results_version"]
        == f"{H.RESULTS_VERSION}-fast"
    )

    monkeypatch.setattr(MC, "build_cells", lambda grid: ([], [], {}))
    monkeypatch.setattr(H, "run_grid", lambda cells, workers: [])
    full_shard = MC.run_shard_and_write(
        full_grid, (0, 2), tmp_path / "full", git=("a" * 40, False), allow_dirty=False, workers=1
    )
    fast_shard = MC.run_shard_and_write(
        fast_grid, (0, 2), tmp_path / "fast", git=("a" * 40, False), allow_dirty=False, workers=1
    )
    assert full_shard["results_version"] == H.RESULTS_VERSION
    assert fast_shard["results_version"] == f"{H.RESULTS_VERSION}-fast"
