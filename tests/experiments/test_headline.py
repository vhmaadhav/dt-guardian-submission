"""Headline grid (#56): cell construction, deterministic tables, the dirty-tree guard and worker independence.

Fast tests build cells and render tables from hand-made metric dicts (no simulation). Tests that run the
full FAST grid are marked ``slow``: the MILP controllers take about 20 s per one-day smoke cell. One smoke-day
DT Guardian worker-identity test stays in the fast suite.
"""

from __future__ import annotations

import json
import math

import pandas as pd
import pytest
from regression_artifacts import grid_worker_trace, write_grid_worker_comparison

from dtg.config import repo_root
from dtg.dispatch.registry import REGISTRY
from dtg.experiments import headline as H
from dtg.experiments import metrics as M


def toy_metrics(**overrides) -> dict:
    """Every key of the metrics registry, numeric zeros with 'available' reasons, then overrides."""
    out = {}
    for key, metric in M.METRICS.items():
        out[key] = "available" if metric.family == "reason" else 0.0
    out.update(overrides)
    return out


def toy_result(scenario, controller, bess=0.0, forecaster="persistence", **metrics) -> dict:
    return {
        "scenario": scenario,
        "controller": controller,
        "forecaster": "oracle" if controller == "oracle" else forecaster,
        "bess_kwh": bess,
        "bess_topology": "critical_bus" if bess > 0 else "none",
        "metrics": toy_metrics(**metrics),
    }


def toy_grid() -> list[dict]:
    """Two scenarios; the second has a battery, a tie on EENS and an n/a EV completion."""
    return [
        toy_result("hot_evening", "no_control", peak_pu=1.4, max_hot_spot_c=110.0, curtailed_kwh=0.0),
        toy_result(
            "hot_evening",
            "dt_guardian",
            peak_pu=1.1,
            max_hot_spot_c=104.0,
            curtailed_kwh=12.5,
            ev_completion_pct=97.5,
        ),
        toy_result(
            "outage_2h",
            "no_control",
            bess=100.0,
            peak_pu=1.2,
            essential_eens_kwh=3.0,
            ev_completion_pct=math.nan,
        ),
        toy_result(
            "outage_2h",
            "dt_guardian",
            bess=100.0,
            peak_pu=1.0,
            essential_eens_kwh=3.0,
            ev_completion_pct=math.nan,
        ),
    ]


# ---------------------------------------------------------------- cells


def test_controllers_are_the_registry_names():
    # The default grid excludes the P0 rotation roster (results-v2 unchanged).
    # Reserve policies have a separate paired evaluation on unannounced outages.
    assert set(H.CONTROLLERS) | set(H.P0_CONTROLLERS) | {"reserve_only", "reserve_flex"} == set(REGISTRY)
    assert not set(H.CONTROLLERS) & set(H.P0_CONTROLLERS)
    assert len(H.CONTROLLERS) == len(set(H.CONTROLLERS))


def test_full_grid_is_scenario_major_and_uses_one_battery_per_scenario():
    cells = H.build_cells(fast=False)
    assert len(H.HEADLINE_SCENARIOS) == 10
    assert len(cells) == len(H.HEADLINE_SCENARIOS) * len(H.CONTROLLERS)
    assert [c.scenario for c in cells[:: len(H.CONTROLLERS)]] == list(H.HEADLINE_SCENARIOS)
    by_scenario: dict[str, set[float]] = {}
    for cell in cells:
        by_scenario.setdefault(cell.scenario, set()).add(float(cell.spec.get("bess_kwh", 0)))
    battery = {
        "outage_2h",
        "outage_4h",
        "outage_2h_busbar",
        "hot_evening_bess_busbar",
        "outage_6h_30kwh_busbar",
    }
    expected_kwh = {s: 100.0 for s in battery}
    expected_kwh["outage_6h_30kwh_busbar"] = 30.0
    assert all(by_scenario[s] == {expected_kwh[s]} for s in battery)
    assert all(by_scenario[s] == {0.0} for s in H.HEADLINE_SCENARIOS if s not in battery)
    topology = {c.scenario: c.spec.get("bess_topology", "critical_bus") for c in cells}
    assert topology["outage_2h_busbar"] == "lv_busbar"
    assert topology["hot_evening_bess_busbar"] == "lv_busbar"
    assert topology["outage_6h_30kwh_busbar"] == "lv_busbar"
    assert topology["outage_4h"] == "critical_bus"


# DTGuardian-family rows (stochastic MPC subclasses DTGuardian): they all take the headline forecaster.
DT_CONTROLLERS = {"dt_guardian", "dtg_no_uncertainty", "dtg_no_fairness", "stochastic_mpc"}


def test_oracle_is_perfect_foresight_dt_uses_the_headline_forecaster_and_baselines_keep_the_scenario():
    cells = H.build_cells(fast=False, scenarios=("hot_evening",), headline_forecaster="quantile_gbm")
    for cell in cells:
        forecaster = cell.spec["forecaster"]
        if cell.controller == "oracle":
            assert forecaster == {"name": "oracle", "params": {}}
        elif cell.controller in DT_CONTROLLERS:
            assert forecaster == {"name": "quantile_gbm", "params": {}}
        else:
            assert forecaster == {"name": "persistence", "params": {"spread_frac": 0.1}}


def test_scenario_choice_keeps_every_scenario_forecaster_as_in_results_v1():
    cells = H.build_cells(fast=False, scenarios=("hot_evening",), headline_forecaster="scenario")
    for cell in cells:
        if cell.controller != "oracle":
            assert cell.spec["forecaster"] == {"name": "persistence", "params": {"spread_frac": 0.1}}


def test_headline_forecaster_defaults_to_the_production_quantile_model_from_config():
    assert H.default_headline_forecaster() == "quantile_gbm"
    cells = H.build_cells(fast=True, scenarios=("smoke",))
    by_controller = {c.controller: c.spec["forecaster"]["name"] for c in cells}
    assert by_controller["dt_guardian"] == "quantile_gbm"
    assert by_controller["oracle"] == "oracle"
    assert by_controller["no_control"] == "oracle"  # smoke's own forecaster, unchanged for baselines


def test_unknown_headline_forecaster_is_rejected():
    with pytest.raises(ValueError, match="headline_forecaster"):
        H.build_cells(fast=True, scenarios=("smoke",), headline_forecaster="persistence")
    with pytest.raises(ValueError, match="headline_forecaster"):
        H.cell_spec({}, "dt_guardian", "oracle")


def test_every_headline_and_fast_scenario_has_ten_days_of_prior_weather_for_the_forecaster():
    # fitted_before needs >= 10 days of synthetic history before each scenario start. History starts with the
    # first committed weather day, so every window must start at least 10 days after that day.
    from dtg.config import load_assumptions
    from dtg.simulator import weather
    from dtg.simulator.run import scenario_weather

    cfg = load_assumptions()
    first_day = weather.to_15min(weather.load_weather()).index[0]
    for fast in (False, True):
        for cell in H.build_cells(
            fast=fast, controllers=("dt_guardian",), headline_forecaster="quantile_gbm"
        ):
            if cell.spec["forecaster"]["name"] != "quantile_gbm":
                continue
            start = scenario_weather(cell.spec, cfg).index[0]
            assert start - first_day >= pd.Timedelta(days=10), cell.scenario


def test_ablation_cells_carry_their_registry_params():
    cells = {c.controller: c for c in H.build_cells(fast=False, scenarios=("hot_evening",))}
    assert cells["dtg_no_uncertainty"].spec["controller"] == {
        "name": "dtg_no_uncertainty",
        "params": {"use_quantile": 0.5},
    }
    assert cells["dtg_no_fairness"].spec["controller"]["params"] == {"fairness_weight": 0}
    assert cells["no_control"].spec["controller"] == {"name": "no_control", "params": {}}


def test_fast_grid_is_smoke_and_one_day_outage():
    cells = H.build_cells(fast=True)
    labels = {
        "smoke",
        "outage_2h_1day",
        "outage_4h_1day",
        "outage_2h_busbar_1day",
        "hot_evening_bess_busbar_1day",
        "outage_6h_30kwh_busbar_1day",
    }
    assert len(cells) == len(labels) * len(H.CONTROLLERS)
    assert {c.scenario for c in cells} == labels
    trimmed = [c for c in cells if c.scenario != "smoke"]
    assert all(c.spec["days"] == {"pick": "hottest_contiguous", "n": 1} for c in trimmed)
    sizes = {c.scenario: float(c.spec["bess_kwh"]) for c in trimmed}
    assert sizes["outage_6h_30kwh_busbar_1day"] == 30.0
    assert all(v == 100.0 for k, v in sizes.items() if k != "outage_6h_30kwh_busbar_1day")
    assert all(c.spec["name"] == c.scenario for c in cells)


def test_pip_freeze_lists_pinned_installed_distributions():
    pins = H.pip_freeze()
    assert pins == sorted(pins, key=str.lower)
    assert any(p.startswith("numpy==") for p in pins)
    assert all("==" in p for p in pins)


def test_cell_building_does_not_mutate_the_scenario_files():
    before = H.scenario_spec("hot_evening", fast=False)[1]
    H.build_cells(fast=False, scenarios=("hot_evening",))
    assert H.scenario_spec("hot_evening", fast=False)[1] == before
    assert (repo_root() / "scenarios" / "hot_evening.yaml").exists()


def test_cell_specs_are_hashed_deterministically():
    a = H.build_cells(fast=True, controllers=("no_control",))
    b = H.build_cells(fast=True, controllers=("no_control",))
    assert [H.spec_sha256(c.spec) for c in a] == [H.spec_sha256(c.spec) for c in b]
    assert H.spec_sha256(a[0].spec) != H.spec_sha256(a[1].spec)


# ---------------------------------------------------------------- tables


def test_headline_csv_has_every_metric_and_no_timestamps_or_runtimes():
    text = H.headline_csv(toy_grid())
    header = text.splitlines()[0].split(",")
    assert header[:5] == ["scenario", "controller", "forecaster", "bess_kwh", "bess_topology"]
    assert header[5:] == list(M.METRICS)
    assert "runtime" not in text and "hostname" not in text
    assert "ev_completion_pct" in header


def test_nan_is_written_as_an_empty_field():
    text = H.headline_csv(toy_grid())
    row = next(line for line in text.splitlines() if line.startswith("outage_2h,no_control"))
    header = text.splitlines()[0].split(",")
    assert row.split(",")[header.index("ev_completion_pct")] == ""


def test_vs_no_control_deltas_and_pct_against_the_same_scenario():
    text = H.vs_no_control_csv(toy_grid())
    lines = text.splitlines()
    header = lines[0].split(",")
    rows = {(line.split(",")[0], line.split(",")[1]): line.split(",") for line in lines[1:]}
    assert len(rows) == 4
    base = rows[("hot_evening", "no_control")]
    cell = rows[("hot_evening", "dt_guardian")]
    assert float(base[header.index("peak_pu_delta")]) == 0.0
    assert float(cell[header.index("peak_pu_delta")]) == pytest.approx(1.1 - 1.4)
    assert float(cell[header.index("peak_pu_pct")]) == pytest.approx(100 * (1.1 - 1.4) / 1.4)
    assert "peak_import_reduction_kw" in header


def test_vs_no_control_needs_a_baseline_per_scenario():
    with pytest.raises(ValueError, match="no no_control baseline"):
        H.vs_no_control_csv([toy_result("hot_evening", "dt_guardian")])


def test_markdown_marks_primary_and_bests_and_is_rendered_from_csv_text_only():
    csv_text = H.headline_csv(toy_grid())
    md = H.render_markdown(csv_text)
    assert md == H.render_markdown(csv_text)
    assert "Essential EENS kWh (**primary**)" in md
    assert "## hot_evening" in md and "## outage_2h" in md
    assert "Battery: none. Forecaster: persistence (no_control, dt_guardian)." in md
    assert "Battery: 100 kWh, topology critical_bus. Forecaster: persistence (no_control, dt_guardian)." in md
    hot = md.split("## hot_evening")[1].split("## outage_2h")[0]
    # Lower peak wins for dt_guardian; no_control is the only zero-curtailment row, so it wins curtailment.
    assert "Peak pu: dt_guardian (1.100)" in hot
    assert "Curtailed kWh: no_control (0.0)" in hot
    assert "Max hot-spot °C: dt_guardian (104.0)" in hot
    outage = md.split("## outage_2h")[1]
    assert "Essential EENS kWh (**primary**): all tied (3.00)" in outage
    assert "EV completion %: n/a" in outage


def test_markdown_table_has_one_row_per_cell_in_order():
    md = H.render_markdown(H.headline_csv(toy_grid()))
    rows = [line for line in md.splitlines() if line.startswith("| ") and "Controller" not in line]
    assert [r.split(" | ")[0].lstrip("| ") for r in rows] == [
        "no_control",
        "dt_guardian",
        "no_control",
        "dt_guardian",
    ]


def test_render_is_stable_when_the_csv_is_written_and_read_back(tmp_path):
    csv_text = H.headline_csv(toy_grid())
    path = tmp_path / "headline.csv"
    path.write_text(csv_text, encoding="utf-8")
    assert H.render_markdown(path.read_text(encoding="utf-8")) == H.render_markdown(csv_text)


# ---------------------------------------------------------------- guard and workers


def test_workers_default_to_the_cpu_count(monkeypatch):
    monkeypatch.delenv("RESULTS_WORKERS", raising=False)
    monkeypatch.setattr(H.os, "cpu_count", lambda: 16)
    assert H._workers() == 16
    monkeypatch.setattr(H.os, "cpu_count", lambda: 4)
    assert H._workers() == 4
    monkeypatch.setenv("RESULTS_WORKERS", "3")
    assert H._workers() == 3
    monkeypatch.setenv("RESULTS_WORKERS", "0")
    with pytest.raises(ValueError):
        H._workers()


def test_full_run_refuses_a_dirty_tree_before_running_anything(monkeypatch):
    monkeypatch.delenv("RESULTS_FAST", raising=False)
    monkeypatch.delenv("RESULTS_ALLOW_DIRTY", raising=False)
    monkeypatch.setattr(H, "git_state", lambda root=None: ("0" * 40, True))
    monkeypatch.setattr(H, "run_grid", lambda *a, **k: pytest.fail("grid must not run on a dirty tree"))
    with pytest.raises(SystemExit, match="dirty git tree"):
        H.main([])


def test_fast_run_is_allowed_on_a_dirty_tree(monkeypatch):
    monkeypatch.setenv("RESULTS_FAST", "1")
    monkeypatch.setattr(H, "git_state", lambda root=None: ("0" * 40, True))
    monkeypatch.setattr(H, "run_grid", lambda cells, workers: [])
    monkeypatch.setattr(H, "headline_csv", lambda results: "scenario,controller\n")
    monkeypatch.setattr(H, "vs_no_control_csv", lambda results: "scenario,controller\n")
    monkeypatch.setattr(H, "render_markdown", lambda text: "")
    captured: dict = {}

    def fake_write(results, out_dir, manifest):
        captured.update(out_dir=out_dir, manifest=manifest)

    monkeypatch.setattr(H, "write_outputs", fake_write)
    assert H.main([]) == 0
    assert captured["out_dir"] == repo_root() / "results" / "fast"
    assert captured["manifest"]["git_dirty"] is True
    assert captured["manifest"]["mode"] == "fast"


def test_run_grid_is_independent_of_worker_count_on_a_cheap_subset():
    cells = H.build_cells(
        fast=True,
        controllers=("no_control", "fixed_threshold", "tariff_dr", "battery_only"),
        scenarios=("smoke",),
    )
    one = H.run_grid(cells, 1)
    three = H.run_grid(cells, 3)
    assert H.headline_csv(one) == H.headline_csv(three)
    assert H.vs_no_control_csv(one) == H.vs_no_control_csv(three)
    assert H.render_markdown(H.headline_csv(one)) == H.render_markdown(H.headline_csv(three))


def test_dt_guardian_smoke_cell_bytes_do_not_depend_on_worker_count():
    """MILP identity in the fast suite: one smoke-day DT Guardian cell, 1 worker against 2 workers.

    The slow test above runs the whole FAST grid. This one keeps the solver path under the default suite, so a
    wall-clock solver limit that differs between worker counts shows up here too.
    """
    cells = H.build_cells(fast=True, controllers=("dt_guardian",), scenarios=("smoke",))
    one = H.run_grid(cells, 1)
    two = H.run_grid(cells, 2)
    assert H.headline_csv(one) == H.headline_csv(two)
    assert H.render_markdown(H.headline_csv(one)) == H.render_markdown(H.headline_csv(two))
    assert one[0]["solver_status_counts"] == two[0]["solver_status_counts"]
    assert one[0]["optimiser_fallback_events_n"] == two[0]["optimiser_fallback_events_n"]


# ---------------------------------------------------------------- full simulator runs (slow)


@pytest.mark.slow
def test_every_registry_controller_runs_on_smoke():
    cells = H.build_cells(fast=True, scenarios=("smoke",))
    results = H.run_grid(cells, 3)
    assert [r["controller"] for r in results] == list(H.CONTROLLERS)
    for r in results:
        assert math.isfinite(r["metrics"]["peak_pu"]), r["controller"]
        assert r["metrics"]["ev_reason"] != ""


@pytest.mark.slow
def test_fast_grid_bytes_do_not_depend_on_worker_count(tmp_path):
    cells = H.build_cells(fast=True)
    with grid_worker_trace("workers1"):
        one = H.run_grid(cells, 1)
    with grid_worker_trace("workers3"):
        three = H.run_grid(cells, 3)
    csv_one, csv_three = H.headline_csv(one), H.headline_csv(three)
    if csv_one != csv_three:
        write_grid_worker_comparison(one, three, csv_one, csv_three)
    assert csv_one == csv_three
    assert H.vs_no_control_csv(one) == H.vs_no_control_csv(three)
    H.write_outputs(three, tmp_path, {"mode": "fast"})
    assert (tmp_path / "headline.md").read_text(encoding="utf-8") == H.render_markdown(csv_one)


def test_markdown_notes_flag_rows_identical_by_construction():
    rows = [
        toy_result("no_battery", "no_control"),
        toy_result("no_battery", "battery_only"),
        toy_result("no_battery", "dt_guardian", curtailed_kwh=0.0),
        toy_result("no_battery", "dtg_no_fairness", curtailed_kwh=0.0),
        toy_result("with_battery", "battery_only", bess=100.0, curtailed_kwh=3.0),
        toy_result("with_battery", "dt_guardian", bess=100.0, curtailed_kwh=0.0),
        toy_result("with_battery", "dtg_no_fairness", bess=100.0, curtailed_kwh=0.0),
    ]
    md = H.render_markdown(H.headline_csv(rows))
    no_battery = md.split("## no_battery")[1].split("## with_battery")[0]
    with_battery = md.split("## with_battery")[1]
    assert (
        "Battery: none. Forecaster: persistence (no_control, battery_only, dt_guardian, dtg_no_fairness)."
        in no_battery
    )
    assert "battery_only is a no-op and its row equals no_control by construction" in no_battery
    assert "dtg_no_fairness should match dt_guardian" in no_battery
    assert "Battery: 100 kWh, topology critical_bus." in with_battery
    assert "no-op" not in with_battery
    assert "dtg_no_fairness should match" in with_battery


def test_markdown_has_no_fairness_note_when_dt_guardian_curtails():
    rows = [
        toy_result("hot", "dt_guardian", curtailed_kwh=4.0),
        toy_result("hot", "dtg_no_fairness", curtailed_kwh=4.0),
    ]
    md = H.render_markdown(H.headline_csv(rows))
    assert "fairness term" not in md


# ---------------------------------------------------------------- shards


CHEAP_CONTROLLERS = ("no_control", "fixed_threshold", "tariff_dr", "battery_only")


def test_parse_shard_takes_zero_based_i_of_n():
    assert H.parse_shard("0/3") == (0, 3)
    assert H.parse_shard(" 2/3 ") == (2, 3)
    for bad in ("3/3", "1", "a/3", "0/0", "-1/3", "1/2/3", ""):
        with pytest.raises(ValueError):
            H.parse_shard(bad)


@pytest.mark.parametrize("count", [1, 3, 5, 48, 60])
def test_shards_partition_the_canonical_order(count):
    cells = H.build_cells(fast=True)
    taken = []
    for index in range(count):
        selected = H.shard_cells(cells, (index, count))
        assert all(k % count == index for k, _ in selected)
        taken += [k for k, _ in selected]
    assert sorted(taken) == list(range(len(cells)))


@pytest.fixture(scope="module")
def cheap_shard_runs(tmp_path_factory):
    """One unsharded run and its three shards on the cheap grid, shared by the two shard tests below."""
    root = tmp_path_factory.mktemp("cheap_shard_runs")
    grid = H.grid_spec(fast=True, scenarios=("smoke",), controllers=CHEAP_CONTROLLERS)
    git = H.git_state()
    unsharded = root / "unsharded"
    H.run_and_write(grid, unsharded, git=git, allow_dirty=True, workers=1)
    shard_dirs = []
    for index in range(3):
        directory = root / f"shard{index}"
        H.run_shard_and_write(grid, (index, 3), directory, git=git, allow_dirty=True, workers=1)
        shard_dirs.append(directory)
    return unsharded, shard_dirs


def test_three_way_shard_merge_matches_unsharded_run_byte_for_byte(cheap_shard_runs, tmp_path):
    """Fast-grid definitions on a cheap subset: the full FAST grid runs MILP cells, too slow for make test."""
    unsharded, shard_dirs = cheap_shard_runs
    for directory in shard_dirs:
        assert not (directory / "headline.csv").exists()  # shards write no final tables
    merged = tmp_path / "merged"
    H.merge_shards(shard_dirs, merged)
    for name in ("headline.csv", "headline_vs_no_control.csv", "headline.md"):
        assert (merged / name).read_bytes() == (unsharded / name).read_bytes(), name
    expected = json.loads((unsharded / "manifest.json").read_text(encoding="utf-8"))
    actual = json.loads((merged / "manifest.json").read_text(encoding="utf-8"))
    for manifest in (expected, actual):
        for key in H.VOLATILE_MANIFEST_KEYS:
            manifest.pop(key, None)
        for cell in manifest["cells"]:
            cell.pop("runtime_s")
    assert actual == expected
    assert "merged_from" in json.loads((merged / "manifest.json").read_text(encoding="utf-8"))


def test_merge_refuses_missing_and_repeated_shards(cheap_shard_runs, tmp_path):
    _, dirs = cheap_shard_runs
    with pytest.raises(H.MergeError, match="missing shards \\[2\\] of 3"):
        H.merge_shards(dirs[:2], tmp_path / "x")
    with pytest.raises(H.MergeError, match="given more than once"):
        H.merge_shards([dirs[0], dirs[0], dirs[1], dirs[2]], tmp_path / "x")
    with pytest.raises(H.MergeError, match="no shard_manifest.json"):
        H.merge_shards([tmp_path / "nowhere"], tmp_path / "x")
    assert not (tmp_path / "x").exists()
