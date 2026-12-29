"""Second-life BESS sensitivity (#181): replacement logic, NPV monotonicity, low <= central <= high.

Uses the real register (config/assumptions.yaml) and the arm functions only; no simulation and no
file writes. The committed-results cross-check skips cleanly when results/ is absent (sparse CI).
"""

from __future__ import annotations

import math

import pytest

from dtg.config import load_assumptions
from dtg.experiments import economics as E
from dtg.experiments import secondlife as S


@pytest.fixture(scope="module")
def cfg() -> dict:
    return load_assumptions()


def _arm(**overrides) -> S.ArmParams:
    base = dict(
        arm="test",
        nameplate_kwh=30.0,
        soh_start=1.0,
        fade_per_yr=0.025,
        eol_soh=0.80,
        cycles_per_yr=547.5,
        cycle_life=None,
        life_cap_years=None,
        pack_inr_kwh=13000.0,
        pcs_inr_kw=7800.0,
        pcs_kw=15.0,
        isolation_inr=10000.0,
        installation_frac=0.125,
        om_frac=0.025,
        discount_rate=0.0988,
    )
    base.update(overrides)
    return S.ArmParams(**base)


# ---------------------------------------------------------------------------
# Replacement count logic
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("interval", "expected"),
    [
        (8.0, 1),  # replacement at year 8 inside a 10-year horizon
        (10.0, 0),  # exactly at the horizon: not counted
        (11.0, 0),  # later than the horizon
        (5.0, 1),  # at 5 only (10 is the horizon)
        (4.0, 2),  # at 4 and 8
        (2.5, 3),  # at 2.5, 5, 7.5
        (1.0, 9),  # at 1..9
    ],
)
def test_replacement_count_is_strictly_inside_the_horizon(interval, expected):
    assert S.replacement_count(10, interval) == expected
    assert len(S.replacement_times(10, interval)) == expected


def test_replacement_count_is_robust_to_float_noise():
    # 0.2 / 0.02 and 0.1 / 0.025 are not exact in binary floating point
    assert S.replacement_count(10, (0.80 - 0.60) / 0.02) == 0
    assert S.replacement_count(10, (0.75 - 0.65) / 0.025) == 2


def test_replacement_times_are_multiples_of_the_interval():
    assert S.replacement_times(10, 4.0) == [4.0, 8.0]


def test_interval_is_the_tightest_of_fade_cycle_and_calendar_limits():
    fade_limited = _arm(fade_per_yr=0.025, eol_soh=0.80)  # (1.0 - 0.8) / 0.025 = 8
    assert S.replacement_interval_years(fade_limited) == pytest.approx(8.0)

    cycle_limited = _arm(cycle_life=1500.0)  # 1500 / 547.5 = 2.74 years
    assert S.replacement_interval_years(cycle_limited) == pytest.approx(1500.0 / 547.5)

    calendar_limited = _arm(life_cap_years=6.0)
    assert S.replacement_interval_years(calendar_limited) == pytest.approx(6.0)


def test_invalid_arm_inputs_are_rejected():
    with pytest.raises(ValueError):
        _arm(eol_soh=1.0)  # end-of-life not below start
    with pytest.raises(ValueError):
        _arm(fade_per_yr=0.0)
    with pytest.raises(ValueError):
        S.replacement_count(10, 0.0)


# ---------------------------------------------------------------------------
# NPV and cost monotonicity
# ---------------------------------------------------------------------------


def test_npv_of_cost_falls_as_pack_price_rises():
    cheaper = S.arm_results(_arm(pack_inr_kwh=6000.0))
    dearer = S.arm_results(_arm(pack_inr_kwh=9000.0))
    assert dearer.npv_cost_inr < cheaper.npv_cost_inr
    assert dearer.pv_cost_inr > cheaper.pv_cost_inr


def test_npv_of_cost_falls_as_fade_rises():
    slow = S.arm_results(_arm(fade_per_yr=0.02))
    fast = S.arm_results(_arm(fade_per_yr=0.03))
    assert fast.n_replacements >= slow.n_replacements
    assert fast.npv_cost_inr <= slow.npv_cost_inr


def test_outage_value_raises_npv_with_outage_monotonically():
    rate = 0.0988
    small = S.outage_value(10.0, 1.0, 3.0, unmet_inr_kwh=140.0, discomfort_inr_kwh=20.0)
    large = S.outage_value(60.0, 15.0, 3.0, unmet_inr_kwh=140.0, discomfort_inr_kwh=20.0)
    res = S.arm_results(_arm())
    npv_small = S.pv_outage_value(small, 10, rate) - res.pv_cost_inr
    npv_large = S.pv_outage_value(large, 10, rate) - res.pv_cost_inr
    assert npv_large > npv_small


def test_breakeven_days_solve_pv_equality():
    rate = 0.0988
    pv_cost = 876_465.0
    per_day = 3_121.0
    days = S.breakeven_stress_days_per_year(pv_cost, per_day, 10, rate)
    assert days * per_day * S.annuity(10, rate) == pytest.approx(pv_cost)


def test_breakeven_is_nan_without_value_per_day():
    assert math.isnan(S.breakeven_stress_days_per_year(1.0, 0.0, 10, 0.1))


# ---------------------------------------------------------------------------
# Low <= central <= high ordering on the real register
# ---------------------------------------------------------------------------


def _results(cfg, case):
    new, second = S.build_arms(cfg, case=case)
    return S.arm_results(new), S.arm_results(second)


def test_low_central_high_ordering_for_each_arm(cfg):
    lows, centrals, highs = (_results(cfg, c) for c in ("low", "central", "high"))
    for index in (0, 1):  # new arm, second-life arm
        low, central, high = lows[index], centrals[index], highs[index]
        assert low.pv_cost_inr <= central.pv_cost_inr <= high.pv_cost_inr
        assert low.lcos_inr_per_kwh <= central.lcos_inr_per_kwh <= high.lcos_inr_per_kwh
        assert low.npv_cost_inr >= central.npv_cost_inr >= high.npv_cost_inr


def test_second_life_costs_are_ordered_low_to_high(cfg):
    _, low = _results(cfg, "low")
    _, central = _results(cfg, "central")
    _, high = _results(cfg, "high")
    assert low.pv_cost_inr <= central.pv_cost_inr <= high.pv_cost_inr


def test_central_new_arm_capex_matches_economics_resilience_cost(cfg):
    assert S.check_new_arm_capex(cfg) == pytest.approx(0.0, abs=1e-6)
    assert S.arm_results(S.build_arms(cfg)[0]).capex_inr == pytest.approx(580_375.0)


def test_second_life_arm_delivers_the_same_starting_usable_energy(cfg):
    _, second = S.build_arms(cfg, case="central")
    assert second.nameplate_kwh * second.soh_start == pytest.approx(S.USABLE_KWH)


def test_delivered_energy_is_positive_and_declines_within_a_pack_life(cfg):
    new, _ = S.build_arms(cfg, case="central")
    res = S.arm_results(new)
    assert res.kwh_year1 > 0
    # year 10 is 1.5 yr past the year-8 replacement, vs 0.5 yr in year 1
    assert res.kwh_final_year < res.kwh_year1
    assert res.lcos_inr_per_kwh > 0


# ---------------------------------------------------------------------------
# Outage value convention (reuses economics helpers; no new simulation)
# ---------------------------------------------------------------------------


def test_outage_value_matches_economics_convention(cfg):
    import pandas as pd

    frame = pd.DataFrame(
        [
            {
                "group": "headline",
                "scenario": "outage_6h_30kwh_busbar",
                "controller": "no_control",
                "peak_pu": 1.05,
                "tod_energy_cost_inr": 1000.0,
                "verified_flex_kwh": 0.0,
                "essential_eens_kwh": 70.0,
                "total_unserved_kwh": 90.0,
                "n_steps": 288,  # 3 days at 15-min steps
                "opt_in_circuits_n": 27,
                "bess_kwh": 30.0,
                "bess_topology": "lv_busbar",
            },
            {
                "group": "headline",
                "scenario": "outage_6h_30kwh_busbar",
                "controller": "dt_guardian",
                "peak_pu": 0.92,
                "tod_energy_cost_inr": 950.0,
                "verified_flex_kwh": 15.0,
                "essential_eens_kwh": 5.523171,
                "total_unserved_kwh": 8.780427,
                "n_steps": 288,
                "opt_in_circuits_n": 27,
                "bess_kwh": 30.0,
                "bess_topology": "lv_busbar",
            },
        ]
    )
    pairs = E.pairs_from_frame(frame, source="synthetic", key_columns=("scenario",))
    pair = pairs[0]
    assumptions = E.assumptions_from_config(cfg)
    econ_res = E.segment_result(
        pair.segment,
        core_pair=None,
        resilience_pair=pair,
        assumptions=assumptions,
        core_params=E.CoreCostParams(n_opt_in_relays=27),
        resilience_params=E.ResilienceCostParams(bess_kwh=30.0, pcs_kw=15.0),
        premium_fraction=0.15,
    )
    value = S.outage_value(
        pair.essential_eens_avoided_kwh,
        pair.nonessential_eens_avoided_kwh,
        pair.days,
        unmet_inr_kwh=E.assumption(cfg, "dispatch.weights.unmet").point,
        discomfort_inr_kwh=E.assumption(cfg, "dispatch.weights.discomfort").point,
    )
    assert value.annual_inr == pytest.approx(econ_res.resilience_value_inr_year.point, rel=1e-12)
    assert value.value_per_run_inr == pytest.approx(econ_res.resilience_value_inr_per_run.point, rel=1e-12)


def test_outage_value_matches_committed_economics_convention(cfg):
    import json

    import pandas as pd

    from dtg.config import repo_root

    headline_path = repo_root() / "results" / "headline.csv"
    manifest_path = repo_root() / "results" / "manifest.json"
    if not (headline_path.is_file() and manifest_path.is_file()):
        pytest.skip("results/headline.csv not present in sparse checkout")

    headline = pd.read_csv(headline_path).copy()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    steps = {tuple(c[k] for k in ("scenario", "controller")): int(c["n_steps"]) for c in manifest["cells"]}
    headline["n_steps"] = [
        steps[(s, c)] for s, c in zip(headline["scenario"], headline["controller"], strict=True)
    ]
    headline["group"] = "headline"
    pairs = E.pairs_from_frame(headline, source="results/headline.csv", key_columns=("scenario",))
    pair = next(p for p in pairs if p.scenario == "outage_6h_30kwh_busbar")
    assumptions = E.assumptions_from_config(cfg)
    econ_res = E.segment_result(
        pair.segment,
        core_pair=None,
        resilience_pair=pair,
        assumptions=assumptions,
        core_params=E.CoreCostParams(n_opt_in_relays=27),
        resilience_params=E.ResilienceCostParams(bess_kwh=30.0, pcs_kw=15.0),
        premium_fraction=0.15,
    )
    value = S.outage_value(
        pair.essential_eens_avoided_kwh,
        pair.nonessential_eens_avoided_kwh,
        pair.days,
        unmet_inr_kwh=E.assumption(cfg, "dispatch.weights.unmet").point,
        discomfort_inr_kwh=E.assumption(cfg, "dispatch.weights.discomfort").point,
    )
    assert value.annual_inr > 0
    assert value.annual_inr == pytest.approx(econ_res.resilience_value_inr_year.point, rel=1e-12)


# ---------------------------------------------------------------------------
# Review fixes (#181): binding limit, price definition, break-even, throughput
# ---------------------------------------------------------------------------


def test_second_life_replacements_bind_on_the_soh_floor_not_the_calendar_cap(cfg):
    _, second = S.build_arms(cfg, case="central", cycles_per_day=1.294)
    # (75 % - 65 %) / 2.5 pp per yr = 4 yr; the 12.5 yr second-use cap does not bind
    assert second.soh_start == pytest.approx(0.75)
    assert second.eol_soh == pytest.approx(0.65)
    assert S.replacement_interval_years(second) == pytest.approx(4.0)
    capped = S.replacement_interval_years(second) == pytest.approx(second.life_cap_years or 12.5)
    assert not capped
    res = S.arm_results(second)
    assert res.n_replacements == 2  # replacements at years 4 and 8
    assert S.replacement_times(10, res.replacement_interval_yr) == pytest.approx([4.0, 8.0])


def test_second_life_needs_no_replacement_when_fade_is_at_most_one_point_per_year(cfg):
    _, second = S.build_arms(cfg, case="central", cycles_per_day=1.294)
    slow = S.ArmParams(**{**second.__dict__, "fade_per_yr": 0.010})
    assert S.arm_results(slow).n_replacements == 0


def test_central_second_life_price_is_acquisition_plus_repurposing(cfg):
    _, second = S.build_arms(cfg, case="central")
    energy = E.assumption(cfg, "economics.bess.energy_inr_kwh").point
    ratio = E.assumption(cfg, "bess_secondlife.secondlife_price_ratio").point
    fx = E.assumption(cfg, "bess_secondlife.fx_inr_per_usd").point
    repurposing = E.assumption(cfg, "bess_secondlife.repurposing_usd_kwh").point * fx
    assert second.pack_inr_kwh == pytest.approx(energy * ratio + repurposing)


def test_low_case_treats_the_ratio_as_all_in(cfg):
    _, second = S.build_arms(cfg, case="low")
    energy_low = E.assumption(cfg, "economics.bess.energy_inr_kwh").low
    ratio_low = E.assumption(cfg, "bess_secondlife.secondlife_price_ratio").low
    assert second.pack_inr_kwh == pytest.approx(energy_low * ratio_low)


def test_breakeven_ratio_equates_second_life_and_new_lcos(cfg):
    cycles = 1.294
    ratio = S.breakeven_ratio(cfg, case="central", cycles_per_day=cycles)
    assert ratio == ratio and 0.0 < ratio < 2.0
    new, _ = S.build_arms(cfg, case="central", cycles_per_day=cycles)
    _, second = S.build_arms(cfg, case="central", cycles_per_day=cycles, ratio=ratio)
    assert S.arm_results(second).lcos_inr_per_kwh == pytest.approx(
        S.arm_results(new).lcos_inr_per_kwh, rel=1e-6
    )


def test_lcos_falls_as_throughput_rises_for_both_arms(cfg):
    for index in (0, 1):
        slow = S.arm_results(S.build_arms(cfg, case="central", cycles_per_day=0.5)[index])
        fast = S.arm_results(S.build_arms(cfg, case="central", cycles_per_day=1.5)[index])
        assert fast.lcos_inr_per_kwh < slow.lcos_inr_per_kwh
        assert fast.pv_kwh > slow.pv_kwh


def test_report_breakevens_match_build_arms_across_all_cases(cfg):
    import importlib.util

    from dtg.config import repo_root

    path = repo_root() / "scripts" / "secondlife_report.py"
    spec = importlib.util.spec_from_file_location("secondlife_report", path)
    assert spec is not None and spec.loader is not None
    report = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(report)

    cycles = 1.294
    rows = report._breakevens(cfg, pcs_kw=15.0, cycles=cycles)
    assert [row["case"] for row in rows] == ["low", "central", "high"]
    for row in rows:
        case = row["case"]
        ratio = row["breakeven_acquisition_ratio"]
        new_arm, second_arm = S.build_arms(cfg, case=case, cycles_per_day=cycles, pcs_kw=15.0, ratio=ratio)
        _, second_zero = S.build_arms(cfg, case=case, cycles_per_day=cycles, pcs_kw=15.0, ratio=0.0)
        assert row["repurposing_inr_kwh"] == pytest.approx(second_zero.pack_inr_kwh, rel=1e-12)
        assert row["all_in_fraction_of_new_dc_block"] == pytest.approx(
            second_arm.pack_inr_kwh / new_arm.pack_inr_kwh, rel=1e-12
        )
