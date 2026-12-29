"""Economics benefit/cost model (#68) on toy leaves and toy result frames; no simulation."""

from __future__ import annotations

import copy
import math

import pandas as pd
import pytest

from dtg.experiments import economics as E


def toy_cfg() -> dict:
    """A compact stand-in for the register: every numeric leaf the model reads, with toy prices."""

    def leaf(value, bounds=None, unit="INR", tier="none"):
        return {
            "value": value,
            "range": bounds,
            "unit": unit,
            "tier": tier,
            "source": "toy",
        }

    return {
        "economics": {
            "capex": {
                "edge_gateway_inr": leaf(100, [80, 120], "INR", "C"),
                "smart_relay_inr": leaf(10, [8, 12], "INR", "C"),
                "evse_controller_inr": leaf(20, [15, 25], "INR", "B"),
                "comms_modem_inr": leaf(30, [25, 35], "INR", "C"),
                "bess_isolation_inr": leaf(5, [4, 6], "INR", "C"),
            },
            "opex": {
                "sim_inr_month": leaf(1, [0.5, 1.5], "INR", "C"),
                "operator_inr_month": leaf(100, [90, 110], "INR", "B"),
                "operator_fte_per_dt": leaf(0.1, [0.05, 0.2], "-", "none"),
                "maintenance_inr_month_per_dt": leaf(2, [1, 3], "INR", "none"),
            },
            "bess": {
                "energy_inr_kwh": leaf(50, [40, 60], "INR/kWh", "B"),
                "pcs_inr_kw": leaf(20, [10, 30], "INR/kW", "B"),
                "installation_frac": leaf(0.1, [0.05, 0.15], "-", "B"),
            },
        },
        "tariff": {
            "grid_base_inr_kwh": leaf(5, None, "INR/kWh", "A"),
            "grid_tod_summer_bands": {
                "value": [["05:00", "10:00", -15], ["19:00", "03:00", 15]],
                "range": None,
                "unit": "HH:MM start, HH:MM end, % of base",
                "tier": "A",
                "source": "toy",
            },
        },
        "dispatch": {
            "weights": {
                "unmet": leaf(100, [20, 200], "INR/kWh", "A"),
                "discomfort": leaf(10, [5, 15], "INR/kWh", "A"),
            }
        },
    }


@pytest.fixture()
def assumptions() -> dict[str, E.Assumption]:
    return E.assumptions_from_config(toy_cfg())


def toy_frame(*, losses: bool = False, demo_tod: float = 100.0) -> pd.DataFrame:
    rows = [
        {
            "group": "loading",
            "scenario": "below",
            "label": "below",
            "controller": "no_control",
            "peak_pu": 0.70,
            "tod_energy_cost_inr": 1000.0,
            "verified_flex_kwh": 0.0,
            "essential_eens_kwh": 10.0,
            "total_unserved_kwh": 20.0,
            "n_steps": 288,
            "opt_in_circuits_n": 27,
            "bess_kwh": 0.0,
            "bess_topology": "none",
        },
        {
            "group": "loading",
            "scenario": "below",
            "label": "below",
            "controller": "dt_guardian",
            "peak_pu": 0.65,
            "tod_energy_cost_inr": 1000.0 - demo_tod,
            "verified_flex_kwh": 10.0,
            "essential_eens_kwh": 6.0,
            "total_unserved_kwh": 14.0,
            "n_steps": 288,
            "opt_in_circuits_n": 27,
            "bess_kwh": 0.0,
            "bess_topology": "none",
        },
        {
            "group": "loading",
            "scenario": "bridge",
            "label": "bridge",
            "controller": "no_control",
            "peak_pu": 1.20,
            "tod_energy_cost_inr": 1000.0,
            "verified_flex_kwh": 0.0,
            "essential_eens_kwh": 10.0,
            "total_unserved_kwh": 20.0,
            "n_steps": 288,
            "opt_in_circuits_n": 54,
            "bess_kwh": 30.0,
            "bess_topology": "lv_busbar",
        },
        {
            "group": "loading",
            "scenario": "bridge",
            "label": "bridge",
            "controller": "dt_guardian",
            "peak_pu": 1.10,
            "tod_energy_cost_inr": 800.0,
            "verified_flex_kwh": 170.0,
            "essential_eens_kwh": 6.0,
            "total_unserved_kwh": 14.0,
            "n_steps": 288,
            "opt_in_circuits_n": 54,
            "bess_kwh": 30.0,
            "bess_topology": "lv_busbar",
        },
    ]
    if losses:
        for row in rows:
            row["losses_kwh"] = 2.0 if row["controller"] == "no_control" else 1.0
    return pd.DataFrame(rows)


def pairs(*, losses: bool = False, demo_tod: float = 100.0) -> list[E.PairedRun]:
    return E.pairs_from_frame(
        toy_frame(losses=losses, demo_tod=demo_tod),
        source="toy.csv",
        key_columns=("group", "scenario"),
    )


def below_params() -> E.CoreCostParams:
    return E.CoreCostParams(n_opt_in_relays=27, n_pump_starters=0, n_evse=0)


def bridge_params() -> E.CoreCostParams:
    return E.CoreCostParams(n_opt_in_relays=54, n_pump_starters=4, n_evse=20)


def resilience_params() -> E.ResilienceCostParams:
    return E.ResilienceCostParams(bess_kwh=30.0, pcs_kw=15.0)


def result_for(
    segment: str,
    core_pair: E.PairedRun | None,
    resilience_pair: E.PairedRun | None,
    assumptions: dict[str, E.Assumption],
    *,
    failure: float | None = None,
    deferral: float | None = None,
) -> E.SegmentResult:
    return E.segment_result(
        segment,
        core_pair=core_pair,
        resilience_pair=resilience_pair,
        assumptions=assumptions,
        core_params=below_params() if segment == "below_watchlist" else bridge_params(),
        resilience_params=resilience_params(),
        premium_fraction=0.15,
        failure_value_inr_year=failure,
        deferral_value_inr_year=deferral,
    )


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------


def test_segment_boundaries_are_exact():
    assert E.classify_segment(0.0) == "below_watchlist"
    assert E.classify_segment(0.799999) == "below_watchlist"
    assert E.classify_segment(0.80) == "approaching"
    assert E.classify_segment(0.899999) == "approaching"
    assert E.classify_segment(0.90) == "approaching"
    assert E.classify_segment(0.900001) == "bridge"
    assert E.classify_segment(1.5) == "bridge"


def test_post_reinforcement_only_below_the_watchlist():
    assert E.classify_segment(0.70, post_reinforcement=True) == "post_reinforcement"
    assert E.classify_segment(0.80, post_reinforcement=True) == "approaching"
    assert E.classify_segment(0.95, post_reinforcement=True) == "bridge"
    assert E.classify_segment(0.70, post_reinforcement=False) == "below_watchlist"


def test_segment_rejects_bad_loading():
    with pytest.raises(ValueError, match="finite non-negative"):
        E.classify_segment(float("nan"))
    with pytest.raises(ValueError, match="finite non-negative"):
        E.classify_segment(-0.1)
    with pytest.raises(ValueError, match="unknown segment"):
        E.segment_for("not-a-segment")


# ---------------------------------------------------------------------------
# Costs
# ---------------------------------------------------------------------------


def test_core_cost_exact_arithmetic(assumptions):
    core = E.core_cost(assumptions, E.CoreCostParams(n_opt_in_relays=2, n_pump_starters=1, n_evse=1))
    assert core.capex_inr.point == pytest.approx(150.0)
    assert core.capex_inr.low == pytest.approx(119.0)
    assert core.capex_inr.high == pytest.approx(181.0)
    assert core.capex_annual_inr.point == pytest.approx(15.0)
    assert core.opex_annual_inr.point == pytest.approx(156.0)
    assert core.opex_annual_inr.low == pytest.approx(72.0)
    assert core.opex_annual_inr.high == pytest.approx(318.0)
    assert core.annual_inr.point == pytest.approx(171.0)
    assert core.annual_inr.low == pytest.approx(83.9)
    assert core.annual_inr.high == pytest.approx(336.1)
    assert core.complete is True


def test_core_cost_includes_modem_only_when_asked(assumptions):
    without = E.core_cost(assumptions, E.CoreCostParams(n_opt_in_relays=0))
    with_modem = E.core_cost(assumptions, E.CoreCostParams(n_opt_in_relays=0, include_modem=True))
    assert with_modem.capex_inr.point - without.capex_inr.point == pytest.approx(30.0)


def test_resilience_cost_exact_arithmetic_and_floor(assumptions):
    cost = E.resilience_cost(assumptions, E.ResilienceCostParams(bess_kwh=10.0, pcs_kw=5.0))
    assert cost.capex_inr.point == pytest.approx(665.0)
    assert cost.capex_inr.low == pytest.approx(476.5)
    assert cost.capex_inr.high == pytest.approx(868.5)
    assert cost.capex_annual_inr.point == pytest.approx(66.5)
    assert cost.annual_inr.point == pytest.approx(66.5)
    assert math.isnan(cost.opex_annual_inr.point)
    assert cost.complete is False
    assert any("BESS O&M" in item for item in cost.excludes)


def test_resilience_cost_adds_user_om(assumptions):
    cost = E.resilience_cost(assumptions, E.ResilienceCostParams(bess_kwh=10.0, pcs_kw=5.0, om_inr_year=12.5))
    assert cost.annual_inr.point == pytest.approx(79.0)
    assert cost.complete is True


# ---------------------------------------------------------------------------
# Paired frames and benefits
# ---------------------------------------------------------------------------


def test_pairs_from_frame_pairs_and_classifies():
    table = pairs()
    assert [pair.segment for pair in table] == ["below_watchlist", "bridge"]
    below, bridge = table
    assert below.days == pytest.approx(3.0)
    assert below.annual_factor == pytest.approx(365.0 / 3.0)
    assert below.tod_saving_inr == pytest.approx(100.0)
    assert below.verified_flex_delta_kwh == pytest.approx(10.0)
    assert below.essential_eens_avoided_kwh == pytest.approx(4.0)
    assert below.nonessential_eens_avoided_kwh == pytest.approx(2.0)
    assert bridge.opt_in_circuits_n == 54
    assert bridge.bess_kwh == pytest.approx(30.0)


def test_pairs_from_frame_requires_exactly_one_row_per_controller():
    frame = toy_frame()
    with pytest.raises(ValueError, match="expected exactly one no_control"):
        E.pairs_from_frame(
            frame[frame["controller"] != "no_control"],
            source="toy.csv",
            key_columns=("group", "scenario"),
        )
    duplicate = pd.concat([frame, frame[frame["scenario"] == "below"].head(1)], ignore_index=True)
    with pytest.raises(ValueError, match="expected exactly one dt_guardian|no_control"):
        E.pairs_from_frame(duplicate, source="toy.csv", key_columns=("group", "scenario"))


def test_verified_flex_and_tod_formulas(assumptions):
    below = pairs()[0]
    result = result_for("below_watchlist", below, None, assumptions)
    assert result.verified_flex_kwh_year == pytest.approx(10.0 * 365.0 / 3.0)
    assert result.verified_flex_value_inr_year.point == pytest.approx(10.0 * 5.0 * 0.15 * 365.0 / 3.0)
    assert result.tod_saving_inr_year.point == pytest.approx(100.0 * 365.0 / 3.0)
    assert result.tod_saving_inr_year.low == pytest.approx(result.tod_saving_inr_year.high)


def test_resilience_formula_uses_two_committed_prices(assumptions):
    target = pairs()[1]
    result = result_for("bridge", target, target, assumptions)
    assert result.essential_eens_avoided_kwh_year == pytest.approx(4.0 * 365.0 / 3.0)
    assert result.nonessential_eens_avoided_kwh_year == pytest.approx(2.0 * 365.0 / 3.0)
    # 4 kWh essential * 100 INR/kWh + 2 kWh non-essential * 10 INR/kWh, then annualised.
    assert result.resilience_value_inr_per_run.point == pytest.approx(420.0)
    assert result.resilience_value_inr_year.point == pytest.approx(420.0 * 365.0 / 3.0)
    assert result.resilience_value_inr_year.low == pytest.approx((4 * 20 + 2 * 5) * 365.0 / 3.0)
    assert result.resilience_value_inr_year.high == pytest.approx((4 * 200 + 2 * 15) * 365.0 / 3.0)


def test_loss_is_nan_without_a_committed_measurement(assumptions):
    target = pairs()[0]
    result = result_for("below_watchlist", target, None, assumptions)
    assert not result.loss_reduction_inr_year.finite
    assert result.reasons["loss"] == "n/a — no committed DT load-loss (losses_kwh) column"


def test_loss_formula_when_a_loss_column_exists(assumptions):
    frame = toy_frame(losses=True).copy()
    for row in frame.itertuples():
        frame.loc[row.Index, "n_steps"] = 4
    target = E.pairs_from_frame(frame, source="toy.csv", key_columns=("group", "scenario"))[0]
    assert target.losses_kwh == pytest.approx(1.0)  # run-total DT load loss, dt_guardian row
    assert target.baseline_losses_kwh == pytest.approx(2.0)  # no_control row
    assert target.loss_saving_kwh == pytest.approx(1.0)
    result = result_for("below_watchlist", target, None, assumptions)
    # 1 kWh saved per run; annualised by the run length (4 steps = 1 h) at INR 5/kWh over 8760 hours.
    assert result.loss_reduction_inr_year.point == pytest.approx(1.0 * 5.0 * 8760.0)


def test_identical_loading_gives_zero_loss_reduction(assumptions):
    frame = toy_frame(losses=True)
    frame.loc[frame["controller"] == "no_control", "losses_kwh"] = 1.0
    target = E.pairs_from_frame(frame, source="toy.csv", key_columns=("group", "scenario"))[0]
    assert target.loss_saving_kwh == pytest.approx(0.0)


def test_losses_kw_column_is_not_read_as_dt_load_loss(assumptions):
    # losses_kw is the LV feeder proxy (OpenDSS-deferred), never DT load loss.
    frame = toy_frame(losses=False)
    frame["losses_kw"] = 5.0
    target = E.pairs_from_frame(frame, source="toy.csv", key_columns=("group", "scenario"))[0]
    assert target.losses_kwh is None
    assert target.loss_saving_kwh is None


def test_nan_losses_kwh_is_treated_as_absent(assumptions):
    frame = toy_frame(losses=True)
    frame.loc[frame["controller"] == "dt_guardian", "losses_kwh"] = float("nan")
    target = E.pairs_from_frame(frame, source="toy.csv", key_columns=("group", "scenario"))[0]
    assert target.losses_kwh is None
    assert target.loss_saving_kwh is None


def test_negative_loss_saving_with_ranged_tariff_keeps_range_order(assumptions):
    frame = toy_frame(losses=True).copy()
    frame.loc[frame["controller"] == "dt_guardian", "losses_kwh"] = 3.0  # higher than no_control (2.0)
    frame["n_steps"] = 4
    target = E.pairs_from_frame(frame, source="toy.csv", key_columns=("group", "scenario"))[0]
    ranged = dict(assumptions)
    base = assumptions["tariff.grid_base_inr_kwh"]
    ranged["tariff.grid_base_inr_kwh"] = E.Assumption(
        key=base.key,
        low=4.0,
        point=5.0,
        high=7.0,
        unit=base.unit,
        tier=base.tier,
        source=base.source,
    )
    result = result_for("below_watchlist", target, None, ranged)
    assert result.loss_reduction_inr_year.low == pytest.approx(-1.0 * 7.0 * 8760.0)
    assert result.loss_reduction_inr_year.point == pytest.approx(-1.0 * 5.0 * 8760.0)
    assert result.loss_reduction_inr_year.high == pytest.approx(-1.0 * 4.0 * 8760.0)


def test_missing_core_pair_loss_reason_reports_no_scenario(assumptions):
    result = result_for("approaching", None, None, assumptions)
    assert not result.loss_reduction_inr_year.finite
    assert result.reasons["loss"] == "n/a — no committed scenario in this band"


def test_failure_and_deferral_are_user_supplied_only(assumptions):
    target = pairs()[0]
    default = result_for("below_watchlist", target, None, assumptions)
    assert not default.failure_value_inr_year.finite
    assert default.reasons["failure"].startswith("n/a — no sourced avoided-failure rate")
    assert not default.deferral_inr_year.finite
    assert default.reasons["deferral"].startswith("n/a — no validated augmentation cost")

    supplied = result_for("below_watchlist", target, None, assumptions, failure=1000.0, deferral=500.0)
    assert supplied.failure_value_inr_year.point == pytest.approx(1000.0)
    assert supplied.deferral_inr_year.point == pytest.approx(500.0)
    assert supplied.core_net_inr_year.point == pytest.approx(default.core_net_inr_year.point + 1500.0)
    assert supplied.reasons["failure"].startswith("user-supplied")


def test_deferral_is_zero_above_the_augmentation_threshold(assumptions):
    target = pairs()[1]
    result = result_for("bridge", target, target, assumptions, deferral=500.0)
    assert result.deferral_inr_year.point == 0.0
    assert result.reasons["deferral"].startswith("0 by rule")


def test_deferral_is_zero_after_reinforcement(assumptions):
    target = pairs()[1]
    result = result_for("post_reinforcement", None, target, assumptions, deferral=500.0)
    assert result.deferral_inr_year.point == 0.0
    assert "already reinforced" in result.reasons["deferral"]


def test_user_values_do_not_create_a_core_net_without_an_anchor(assumptions):
    target = pairs()[1]
    result = result_for("approaching", None, target, assumptions, failure=1000.0, deferral=500.0)
    assert result.failure_value_inr_year.point == 1000.0
    assert result.deferral_inr_year.point == 500.0
    assert not result.core_net_inr_year.finite
    assert not result.total_net_inr_year.finite


def test_wrong_core_pair_segment_is_rejected(assumptions):
    target = pairs()[0]
    with pytest.raises(ValueError, match="not 'bridge'"):
        E.segment_result(
            "bridge",
            core_pair=target,
            resilience_pair=None,
            assumptions=assumptions,
            core_params=bridge_params(),
            resilience_params=resilience_params(),
            premium_fraction=0.15,
        )


# ---------------------------------------------------------------------------
# Nets, sensitivity and break-even
# ---------------------------------------------------------------------------


def test_net_and_break_even_arithmetic(assumptions):
    target = pairs(demo_tod=1.0)[0]
    result = result_for("below_watchlist", target, None, assumptions)
    assert result.core_cost.annual_inr.point == pytest.approx(193.0)
    assert result.tod_saving_inr_year.point == pytest.approx(1.0 * 365.0 / 3.0)
    gap = 193.0 - 1.0 * 365.0 / 3.0
    assert result.break_even_flex_inr_kwh == pytest.approx(gap / (10.0 * 365.0 / 3.0))
    assert result.core_net_inr_year.point == pytest.approx(1.0 * 365.0 / 3.0 - 193.0)
    assert not result.total_net_inr_year.finite  # no resilience pair


def test_break_even_is_not_meaningful_when_tod_already_covers_core(assumptions):
    target = pairs()[0]
    result = result_for("below_watchlist", target, None, assumptions)
    assert math.isnan(result.break_even_flex_inr_kwh)


def test_sensitivity_ordering_and_bounds(assumptions):
    target = pairs()[1]
    result = result_for("bridge", target, target, assumptions)
    for item in (
        result.core_cost.annual_inr,
        result.resilience_cost.annual_inr,
        result.resilience_value_inr_year,
        result.core_net_inr_year,
        result.resilience_net_inr_year,
        result.total_net_inr_year,
    ):
        assert item.low <= item.point <= item.high
    assert result.core_cost.annual_inr.low < result.core_cost.annual_inr.point
    assert result.core_cost.annual_inr.point < result.core_cost.annual_inr.high
    assert result.resilience_cost.annual_inr.low < result.resilience_cost.annual_inr.point
    assert result.resilience_cost.annual_inr.point < result.resilience_cost.annual_inr.high


def test_break_even_outage_frequency(assumptions):
    target = pairs()[1]
    result = result_for("bridge", target, target, assumptions)
    annual_cost = result.resilience_cost.annual_inr.point
    per_day = result.resilience_value_inr_per_run.point / target.days
    assert result.break_even_outage_days_per_year == pytest.approx(annual_cost / per_day)


def test_tod_premium_comes_from_the_band_leaf():
    cfg = toy_cfg()
    assert E.tod_peak_premium_fraction(cfg) == pytest.approx(0.15)
    broken = copy.deepcopy(cfg)
    broken["tariff"]["grid_tod_summer_bands"]["value"] = [["05:00", "10:00", -15]]
    with pytest.raises(ValueError, match="no positive band"):
        E.tod_peak_premium_fraction(broken)


# ---------------------------------------------------------------------------
# Report generation from tiny fake inputs
# ---------------------------------------------------------------------------


def _tiny_results(assumptions):
    below, bridge = pairs()
    return [
        result_for("below_watchlist", below, bridge, assumptions),
        result_for("approaching", None, bridge, assumptions),
        result_for("bridge", bridge, bridge, assumptions),
        result_for("post_reinforcement", None, bridge, assumptions),
    ]


def _context():
    return {
        "finance": [{"item": "Core asset life", "value": "10 years", "source": "test"}],
        "counts": {"bridge": {"n_opt_in_relays": 54}},
        "premium": {
            "fraction": 0.15,
            "leaf": "tariff.grid_tod_summer_bands",
            "value": [["19:00", "03:00", 15]],
            "tier": "A",
            "source": "toy",
        },
        "source_rows": [
            {
                "segment": "Below watchlist",
                "benefit": "Core",
                "file": "toy.csv",
                "csv_lines": "2, 3",
                "scenario": "below",
                "controllers": "no_control, dt_guardian",
                "values": "toy",
            }
        ],
        "source_results": {
            "toy.csv": {
                "sha256": "a" * 64,
                "manifest": "toy_manifest.json",
                "manifest_git_sha": "b" * 40,
                "hash_checked": True,
                "outputs_match": True,
                "used_for": "test",
            }
        },
    }


def test_build_from_tiny_inputs(assumptions):
    results = _tiny_results(assumptions)
    markdown, csv_text, manifest = E.build(results, assumptions=assumptions, context=_context())
    assert "SYNTHETIC" in markdown
    assert "not a single ROI" in markdown
    assert "n/a — no committed scenario in this band" in markdown
    assert "no committed DT load-loss (losses_kwh) column" in markdown
    assert "managed storage" in markdown
    assert "tariff.grid_tod_summer_bands" in markdown
    assert csv_text.splitlines()[0].startswith("segment,label,peak_band_pu")
    assert len(csv_text.splitlines()) == len(results) + 1
    assert manifest["synthetic"] is True
    assert manifest["issue"] == 68
    assert manifest["generator"] == "dtg.experiments.economics"
    assert set(manifest["outputs"]) == {"economics.md", "economics.csv"}
    assert len(manifest["outputs"]["economics.md"]) == 64
    assert [row["segment"] for row in manifest["rows"]] == [
        "below_watchlist",
        "approaching",
        "bridge",
        "post_reinforcement",
    ]
    assert manifest["rows"][0]["n_opt_in_relays"] == 27
    assert manifest["rows"][2]["n_evse"] == 20
    assert manifest["premium"]["fraction"] == 0.15
    assert manifest["source_results"]["toy.csv"]["outputs_match"] is True


def test_build_is_deterministic(assumptions):
    results = _tiny_results(assumptions)
    first = E.build(results, assumptions=assumptions, context=_context())
    second = E.build(results, assumptions=assumptions, context=_context())
    assert first == second


def test_csv_nan_cells_are_empty(assumptions):
    rows = E.table_rows(_tiny_results(assumptions))
    csv_text = E.render_csv(rows)
    header = csv_text.splitlines()[0].split(",")
    loss_index = header.index("loss_reduction_inr_year")
    first_row = csv_text.splitlines()[1].split(",")
    assert first_row[loss_index] == ""
    assert rows[0]["loss_reason"] == "n/a — no committed DT load-loss (losses_kwh) column"


def test_release_version_propagates_only_from_matching_source_manifests(assumptions):
    from dtg.experiments.version import RESULTS_VERSION

    matching = ({"results_version": RESULTS_VERSION}, {"results_version": RESULTS_VERSION})
    assert E.release_version_from_sources(matching) == RESULTS_VERSION
    assert E.release_version_from_sources(()) is None
    assert E.release_version_from_sources(({}, {"results_version": RESULTS_VERSION})) is None
    assert (
        E.release_version_from_sources(
            ({"results_version": RESULTS_VERSION + "-fast"}, {"results_version": RESULTS_VERSION})
        )
        is None
    )

    results = _tiny_results(assumptions)
    _, _, unversioned = E.build(results, assumptions=assumptions, context=_context())
    assert "results_version" not in unversioned
    _, _, versioned = E.build(
        results,
        assumptions=assumptions,
        context=_context(),
        results_version=RESULTS_VERSION,
    )
    assert versioned["results_version"] == RESULTS_VERSION
