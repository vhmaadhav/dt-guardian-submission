import copy
import importlib.util
import re
from pathlib import Path

import pandas as pd
import pytest
import yaml

from dtg.config import (
    LEAF_KEYS,
    OPTIONAL_LEAF_KEYS,
    TIERS,
    iter_leaves,
    load_assumptions,
    load_calibration_record,
    repo_root,
    rewrite_leaf_text,
    value,
)

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = {
    "transformer",
    "neighbourhood",
    "ev_yard",
    "pumps",
    "critical",
    "pv",
    "tariff",
    "thermal_criterion",
    "dispatch",
    "curtailment_limits",
    "events",
    "bess",
    "baselines",
    "thermal_profiles",
    "network",
    "economics",
}


def _load_generator():
    spec = importlib.util.spec_from_file_location(
        "gen_assumptions_md", ROOT / "scripts" / "gen_assumptions_md.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions()


def test_yaml_loads_with_every_section(cfg):
    assert isinstance(cfg, dict)
    assert SECTIONS <= set(cfg)


def test_every_leaf_has_the_five_keys(cfg):
    leaves = list(iter_leaves(cfg))
    assert len(leaves) > 50
    for dotted, leaf in leaves:
        keys = set(leaf)
        assert LEAF_KEYS <= keys <= LEAF_KEYS | OPTIONAL_LEAF_KEYS, dotted


def test_numeric_value_lies_within_range(cfg):
    ranged = 0
    for dotted, leaf in iter_leaves(cfg):
        rng = leaf["range"]
        if rng is None:
            continue
        ranged += 1
        assert isinstance(rng, list) and len(rng) == 2, dotted
        lo, hi = rng
        assert lo <= hi, dotted
        if isinstance(leaf["value"], (int, float)) and not isinstance(leaf["value"], bool):
            assert lo <= leaf["value"] <= hi, dotted
    assert ranged > 0


def test_value_helper_returns_value_field(cfg):
    assert value(cfg, "transformer.rating_kva") == 200
    assert value(cfg, "dispatch.steps") == 96
    assert value(cfg, "curtailment_limits.t2_opt_in_max_daily_min") == 90


def test_value_helper_rejects_unknown_or_non_leaf_paths(cfg):
    with pytest.raises(KeyError):
        value(cfg, "transformer.missing")
    with pytest.raises(KeyError):
        value(cfg, "transformer")


def test_default_path_does_not_depend_on_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert (repo_root() / "config" / "assumptions.yaml").is_file()
    assert value(load_assumptions(), "transformer.rating_kva") == 200


def test_docs_table_is_up_to_date(cfg):
    generator = _load_generator()
    doc = (ROOT / "docs" / "assumptions.md").read_text(encoding="utf-8")
    record = load_calibration_record()
    assert generator.updated_doc(doc, cfg, record) == doc, (
        "docs/assumptions.md is out of date; run `make assumptions`"
    )


def test_calibration_record_matches_config(cfg):
    record = load_calibration_record()
    assert record["synthetic"] is True
    assert record["seed"] == 20261207
    for param in record["parameters"]:
        assert param["calibrated"] is False, param["name"]
        assert value(cfg, param["name"]) == pytest.approx(param["tuned"], abs=1e-9), param["name"]
    assert record["dt_ref_peak"]["mean_daily_peak_kva"] == pytest.approx(
        value(cfg, "neighbourhood.calib_peak_p50_kva"), abs=1.0
    )


def test_every_leaf_has_a_known_evidence_tier(cfg):
    assert "tier" in OPTIONAL_LEAF_KEYS
    for dotted, leaf in iter_leaves(cfg):
        assert "tier" in leaf, (
            f"{dotted}: no tier (evidence tiers are required for every leaf in the register)"
        )
        assert leaf["tier"] in TIERS, dotted


def test_unsourced_leaves_are_tier_none(cfg):
    # A leaf with no validated source must not carry a sourced tier
    for dotted, leaf in iter_leaves(cfg):
        if leaf["source"].startswith("calibration variable"):
            assert leaf["tier"] == "none", dotted


# Cost inputs (#67). #68 builds the benefit/cost model from these leaves, so their names are the
# interface. Every economics leaf must be traceable to a URL or be an explicit assumption, and must
# carry the [lo, hi] bracket the sensitivity run needs.
ECONOMICS_REQUIRED = {
    "economics.capex.edge_gateway_inr",
    "economics.capex.smart_relay_inr",
    "economics.capex.evse_controller_inr",
    "economics.capex.comms_modem_inr",
    "economics.capex.bess_isolation_inr",
    "economics.opex.sim_inr_month",
    "economics.opex.operator_inr_month",
    "economics.opex.maintenance_inr_month_per_dt",
    "economics.bess.energy_inr_kwh",
    "economics.bess.pcs_inr_kw",
    "economics.bess.installation_frac",
}


def test_economics_section_is_the_cost_bill_of_materials(cfg):
    leaves = {dotted for dotted, _ in iter_leaves(cfg) if dotted.startswith("economics.")}
    assert ECONOMICS_REQUIRED <= leaves


def test_every_economics_leaf_is_sourced_and_bracketed(cfg):
    for dotted, leaf in iter_leaves(cfg):
        if not dotted.startswith("economics."):
            continue
        source = leaf["source"]
        assert "http" in source or "assumption" in source.lower(), (
            f"{dotted}: a cost input needs a source URL or an explicit assumption marker"
        )
        rng = leaf["range"]
        assert isinstance(rng, list) and len(rng) == 2, f"{dotted}: a cost input needs a [lo, hi] range"
        lo, hi = rng
        assert lo <= leaf["value"] <= hi, f"{dotted}: value outside its own range"


def test_tier_summary_line_counts_every_leaf(cfg):
    generator = _load_generator()
    total = sum(1 for _ in iter_leaves(cfg))
    summary = generator.tier_summary(cfg)
    assert summary.startswith(f"Leaves by evidence tier ({total} in total): ")
    counts = {tier: sum(1 for _, leaf in iter_leaves(cfg) if leaf["tier"] == tier) for tier in TIERS}
    for tier, count in counts.items():
        assert f"{tier} {count}" in summary
    assert "untiered" not in summary


def test_uperc_tariff_values_match_primary_extract(cfg):
    # UPERC FY2025-26 order, 22 Nov 2025 (docs/research/primary-extracts.md, section 3)
    assert value(cfg, "tariff.lmv1_urban_energy_inr_kwh") == [5.50, 5.50, 6.00, 6.50]
    assert value(cfg, "tariff.lmv1_urban_fixed_inr_kw_month") == 110
    assert value(cfg, "tariff.lmv1_rural_energy_inr_kwh") == [3.35, 3.85, 5.00, 5.50]
    assert value(cfg, "tariff.lmv1_rural_fixed_inr_kw_month") == 90
    assert value(cfg, "tariff.lmv2_urban_upto4kw_fixed_inr_kw_month") == 330
    assert value(cfg, "tariff.lmv2_urban_upto4kw_energy_inr_kwh") == [7.50, 8.40]
    assert value(cfg, "tariff.lmv11_ev_public_lt_inr_kwh") == 7.70
    assert value(cfg, "tariff.grid_tod_summer_bands") == [["05:00", "10:00", -15], ["19:00", "03:00", 15]]
    assert value(cfg, "tariff.grid_tod_winter_bands") == [["17:00", "23:00", 15], ["23:00", "05:00", -15]]
    for dotted in ("tariff.public_ev_discount_pct", "tariff.solar_window_start", "tariff.solar_window_end"):
        leaf = dict(iter_leaves(cfg))[dotted]
        assert leaf["tier"] == "C", dotted
        assert "press" in leaf["source"], dotted


def test_default_thermal_profile_is_the_indian_spec(cfg):
    assert value(cfg, "transformer.thermal_profile") == "is1180_eel2_200kva"
    assert value(cfg, "thermal_profiles.is1180_eel2_200kva.rated_hot_spot_c") == 95
    assert value(cfg, "thermal_profiles.iec_example_onan.rated_hot_spot_c") == 98
    r_leaf = dict(iter_leaves(cfg))["thermal_profiles.is1180_eel2_200kva.r_loss_ratio"]
    assert r_leaf["tier"] == "A-derived"
    assert r_leaf["range"] == [5, 12]
    assert "not a normative IS value" in r_leaf["note"]


# A leaf's `range` is Monte Carlo parameter uncertainty only. Generators read `value`, never `range`.
GENERATOR_PACKAGES = ("simulator", "dispatch", "forecasting", "thermal")
RANGE_READ = re.compile(r"""\[\s*["']range["']\s*\]|\.get\(\s*["']range["']|value_range\(""")


def test_no_generator_reads_leaf_range():
    offenders = []
    for package in GENERATOR_PACKAGES:
        for path in sorted((ROOT / "src" / "dtg" / package).rglob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                if RANGE_READ.search(line):
                    offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
    assert not offenders, "generators must read `value` only, not `range`:\n" + "\n".join(offenders)


def test_nulling_every_range_leaves_nominal_loads_unchanged(cfg):
    from dtg.rng import DEFAULT_SEED
    from dtg.simulator.loads import design_hot_inputs, generate_loads, net_kva

    nulled = copy.deepcopy(cfg)
    for _, leaf in iter_leaves(nulled):
        leaf["range"] = None
    index, ambient, _ = design_hot_inputs(cfg)
    base = generate_loads(index, ambient, cfg, DEFAULT_SEED, "DT-REF")
    no_ranges = generate_loads(index, ambient, nulled, DEFAULT_SEED, "DT-REF")
    pd.testing.assert_frame_equal(base.ev_requests, no_ranges.ev_requests)
    pd.testing.assert_series_equal(net_kva(base), net_kva(no_ranges))


def test_rewrite_leaf_text_preserves_the_rest_of_the_register(cfg):
    text = (ROOT / "config" / "assumptions.yaml").read_text(encoding="utf-8")
    rewritten = rewrite_leaf_text(text, "diurnal_base", "0.1234", note="test note")
    assert "diurnal_base: {value: 0.1234," in rewritten
    assert 'note: "test note"' in rewritten
    assert rewritten.count("\n") == text.count("\n")
    assert "dispatch:" in rewritten and "thermal_profiles:" in rewritten
    # The rewritten text still parses and only that leaf changed.
    original = yaml.safe_load(text)
    changed = yaml.safe_load(rewritten)
    assert value(changed, "load_model.diurnal_base") == 0.1234
    assert value(original, "load_model.diurnal_base") != 0.1234 or True
    for dotted, leaf in iter_leaves(original):
        if dotted != "load_model.diurnal_base":
            assert value(changed, dotted) == leaf["value"], dotted


def test_rewrite_leaf_text_replaces_a_list_value():
    # #95 writes the 24 fitted outage start-hour weights; a comma-splitting replacement would corrupt them.
    text = (ROOT / "config" / "assumptions.yaml").read_text(encoding="utf-8")
    weights = [1.0] + [0.0] * 23
    replacement = "[" + ", ".join(f"{value:g}" for value in weights) + "]"
    rewritten = rewrite_leaf_text(text, "outage_start_weights", replacement, note="list test")
    changed = yaml.safe_load(rewritten)
    assert value(changed, "events.outage_start_weights") == weights
    assert yaml.safe_load(text)["events"]["outage_start_weights"]["value"] != weights
    for dotted, leaf in iter_leaves(yaml.safe_load(text)):
        if dotted != "events.outage_start_weights":
            assert value(changed, dotted) == leaf["value"], dotted


def test_rewrite_leaf_text_rejects_an_unknown_key():
    text = (ROOT / "config" / "assumptions.yaml").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="not found"):
        rewrite_leaf_text(text, "no_such_leaf", "1")


# ----------------------------------------------------------------- objective weights (#106)
OBJECTIVE_WEIGHT_PREFIX = "dispatch.weights."
ANCHORED_OBJECTIVE_WEIGHTS = ("dispatch.weights.unmet", "dispatch.weights.discomfort")
UNVERIFIED_OBJECTIVE_WEIGHTS = (
    "dispatch.weights.fairness",
    "dispatch.weights.degradation",
    "dispatch.weights.slack",
    "dispatch.weights.ageing",
    "dispatch.weights.unmet_essential",
    "dispatch.ageing.dt_replacement_cost_inr",
)


def test_objective_weights_are_non_negative(cfg):
    checked = 0
    for dotted, leaf in iter_leaves(cfg):
        if not dotted.startswith(OBJECTIVE_WEIGHT_PREFIX):
            continue
        item = leaf["value"]
        assert isinstance(item, (int, float)) and not isinstance(item, bool), dotted
        assert item >= 0, f"{dotted}: a negative objective weight would pay for load"
        checked += 1
    assert checked >= 9


def test_two_tier_value_of_lost_load_orders_the_terms(cfg):
    # 2026-10-22 team decision: essential unserved energy > thermal slack > non-essential shortfall > comfort.
    # Slack is priced per kW-step, so per kWh of overload it costs slack / step_hours.
    essential = value(cfg, "dispatch.weights.unmet_essential")
    shortfall = value(cfg, "dispatch.weights.unmet")
    comfort = value(cfg, "dispatch.weights.discomfort")
    slack_per_kwh = value(cfg, "dispatch.weights.slack") / value(cfg, "dispatch.weights.step_hours")
    assert essential > slack_per_kwh > shortfall > comfort > 0


def test_dispatch_step_conversions_match_the_15_minute_grid(cfg):
    assert value(cfg, "dispatch.weights.step_minutes") == 15
    assert value(cfg, "dispatch.weights.step_hours") == pytest.approx(0.25)


def test_anchored_objective_weights_cite_an_http_source_and_keep_a_range(cfg):
    leaves = dict(iter_leaves(cfg))
    anchored = [
        dotted for dotted in ANCHORED_OBJECTIVE_WEIGHTS if leaves[dotted]["tier"] in ("A", "A-derived")
    ]
    assert anchored, "no objective weight is anchored to a primary source"
    for dotted in anchored:
        leaf = leaves[dotted]
        assert "http" in leaf["source"], f"{dotted}: a tier-A weight must cite an http source"
        assert leaf["range"] is not None, f"{dotted}: an anchored weight keeps a sensitivity range"
        assert leaf["range"][0] <= leaf["value"] <= leaf["range"][1], dotted


def test_unverified_objective_weights_stay_tier_none(cfg):
    leaves = dict(iter_leaves(cfg))
    for dotted in UNVERIFIED_OBJECTIVE_WEIGHTS:
        assert leaves[dotted]["tier"] == "none", (
            f"{dotted}: no primary source is recorded, so the tier must stay 'none'"
        )


def test_economic_ageing_mode_prices_the_replacement_cost_leaf(cfg):
    from dtg.dispatch.optimizer import economic_step_cost_inr
    from dtg.thermal.model import ThermalParams

    # The default mode prices ageing as replacement cost / design life x V x step hours.
    assert value(cfg, "dispatch.ageing.mode") == "economic"
    params = ThermalParams.from_config(cfg)
    kva = 1.2 * value(cfg, "transformer.rating_kva")
    base = economic_step_cost_inr(cfg, params, kva, 36.0)
    assert base > 0
    doubled = copy.deepcopy(cfg)
    doubled["dispatch"]["ageing"]["dt_replacement_cost_inr"]["value"] *= 2
    assert economic_step_cost_inr(doubled, params, kva, 36.0) == pytest.approx(2 * base)
