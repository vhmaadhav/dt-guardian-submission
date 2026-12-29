"""Controller registry (#54, #55): names resolve, ablations change the plan, baselines run in the runner."""

import copy

import numpy as np
import pandas as pd
import pytest
from crafted_world import INDEX, crafted

import dtg.simulator.run as run_module
from dtg.config import load_assumptions, value
from dtg.dispatch.assets import ControlLevel
from dtg.dispatch.baselines import NoControl
from dtg.dispatch.optimizer import DTGuardian
from dtg.dispatch.registry import REGISTRY, build_controller, resolve_controller
from dtg.dispatch.types import ActionKind, Observation, Signals
from dtg.forecasting.base import QuantileForecast
from dtg.simulator.run import run_scenario
from dtg.thermal.model import ThermalCriterion, ThermalParams, steady_state

EXPECTED_NAMES = {
    "no_control",
    "reserve_only",
    "reserve_flex",
    "dt_guardian",
    "fixed_threshold",
    "tariff_dr",
    "battery_only",
    "rotation",
    "max_min",
    "oracle",
    "dtg_no_uncertainty",
    "dtg_no_fairness",
    "stochastic_mpc",
}


@pytest.fixture
def cfg():
    return copy.deepcopy(load_assumptions())


def _build(name, cfg, options=None):
    loadset, plant = crafted()
    params = ThermalParams.from_config(cfg)
    criterion = ThermalCriterion.from_config(cfg)
    return build_controller(
        name,
        options,
        cfg=cfg,
        plant=plant,
        loadset=loadset,
        thermal=params,
        criterion=criterion,
        ambient_fc=pd.Series(38.0, index=INDEX),
    )


def test_registry_names_are_the_documented_set():
    assert set(REGISTRY) == EXPECTED_NAMES


@pytest.mark.parametrize("name", sorted(EXPECTED_NAMES))
def test_every_registry_name_builds_a_controller(name, cfg):
    controller = _build(name, cfg)
    expected = "dt_guardian" if name in {"oracle", "dtg_no_uncertainty", "dtg_no_fairness"} else name
    assert controller.name == expected


def test_unknown_names_are_rejected(cfg):
    with pytest.raises(ValueError, match="unknown controller"):
        resolve_controller("dt_guardian_v2")
    with pytest.raises(ValueError, match="unknown controller"):
        _build("dt_guardian_v2", cfg)


def test_no_control_takes_no_params(cfg):
    with pytest.raises(ValueError, match="no_control takes no params"):
        _build("no_control", cfg, {"use_quantile": 0.5})


def test_oracle_entry_forces_the_oracle_forecaster():
    assert resolve_controller("oracle").forecaster == "oracle"
    assert resolve_controller("oracle").factory is DTGuardian
    for name in EXPECTED_NAMES - {"oracle"}:
        assert resolve_controller(name).forecaster is None


def test_ablation_entries_set_their_option(cfg):
    default = _build("dt_guardian", cfg)
    assert default.use_quantile == pytest.approx(0.9)
    assert default.fairness_weight == pytest.approx(value(cfg, "dispatch.weights.fairness"))
    assert _build("dtg_no_uncertainty", cfg).use_quantile == pytest.approx(0.5)
    assert _build("dtg_no_fairness", cfg).fairness_weight == 0.0
    assert default.headroom_quantile == pytest.approx(0.9)
    assert _build("dtg_no_uncertainty", cfg).headroom_quantile == pytest.approx(0.5)
    # Scenario params override the entry defaults.
    assert _build("dtg_no_fairness", cfg, {"fairness_weight": 0.5}).fairness_weight == 0.5


def _solve_day(controller, cfg, loadset, plant, kva, cap, burden=None, p90_factor=1.6):
    """Solve DT Guardian directly (no thermal loop) over the crafted day. Returns the plans by step."""
    flex = {f.id: f for f in loadset.flex_loads if f.control is ControlLevel.OPT_IN and f.consent}
    for key, minutes in (burden or {}).items():
        controller.burden.add(INDEX[0] - pd.Timedelta(hours=1), key, minutes, 0.0)
    obs = Observation(
        t=INDEX[0],
        dt_kva=float(kva[0]),
        ambient_c=38.0,
        thermal=steady_state(180.0, 38.0, ThermalParams.from_config(cfg)),
        bess_soc=None,
        endpoint_online={key: True for key in flex},
    )
    forecast = QuantileForecast(INDEX, {0.1: 0.9 * kva, 0.5: kva, 0.9: p90_factor * kva})
    signals = Signals(
        tod_price=np.full(96, 7.0), supply_available=np.ones(96, dtype=bool), pv_fc_kw=np.zeros(96)
    )
    plans, _, _ = controller.solve(obs, forecast, cap, flex, signals)
    return plans


def _curtailed(plans, t=None):
    steps = [t] if t is not None else list(plans)
    return [a.load_id for step in steps for a in plans[step] if a.kind is ActionKind.CURTAIL]


def test_use_quantile_ablation_changes_the_plan(cfg):
    loadset, plant = crafted()
    kva = loadset.totals().dt_kva.to_numpy()
    cap = 1.3 * kva  # p90 (1.6 kva) must be cut back to the cap; p50 (kva) is already under it
    p90_plan = _solve_day(_build("dt_guardian", cfg), cfg, loadset, plant, kva, cap)
    p50_plan = _solve_day(_build("dtg_no_uncertainty", cfg), cfg, loadset, plant, kva, cap)
    assert _curtailed(p90_plan), "planning on p90 should curtail over the day"
    assert not _curtailed(p50_plan), "planning on p50 needs no curtailment here"


def test_fairness_ablation_changes_which_circuit_is_curtailed(cfg):
    loadset, plant = crafted()
    kva = loadset.totals().dt_kva.to_numpy()
    cap = np.full(96, 1e6)
    cap[0] = kva[0] - 1.0  # only the first step needs about 1 kW of relief
    # HH-002-AC is the cheaper circuit to curtail (1.9 kW against 2.0 kW), so without fairness it is chosen.
    burden = {"HH-002-AC": 600.0}
    fair = _curtailed(
        _solve_day(_build("dt_guardian", cfg), cfg, loadset, plant, kva, cap, burden, 1.0), INDEX[0]
    )
    unfair = _curtailed(
        _solve_day(_build("dtg_no_fairness", cfg), cfg, loadset, plant, kva, cap, burden, 1.0), INDEX[0]
    )
    assert "HH-002-AC" in unfair
    assert "HH-002-AC" not in fair  # the burdened circuit is spared
    assert "HH-003-AC" in fair


@pytest.mark.parametrize(
    "name", ["no_control", "fixed_threshold", "tariff_dr", "battery_only", "rotation", "max_min"]
)
def test_baselines_run_end_to_end_in_the_runner(name):
    spec = {
        "name": f"unit_{name}",
        "days": {"synthetic": {"tmax": 40, "tmin": 28, "n": 1}},
        "seed": 20261207,
        "controller": {"name": name},
        "forecaster": {"name": "persistence"},
        "bess_kwh": 100,
        "events": {"overrides": {"disable": ["outages", "comms", "meter", "timeouts"]}},
    }
    result = run_scenario(spec, write=False)
    assert result.manifest["controller"] == name
    assert result.manifest["n_steps"] == 96
    assert set(result.timeseries["solver_status"]) == {"optimal"}
    assert result.timeseries["headroom_kva"].isna().all()  # baselines do not compute headroom


class _HeadroomProbe:
    """Stand-in controller: reads ``use_quantile`` the way DTGuardian does and never acts."""

    name = "dt_guardian"
    needs_headroom = True

    def __init__(self, options):
        self.headroom_quantile = float(options.get("use_quantile", 0.9))

    def plan(self, obs, forecast, headroom_kva, loads, signals):
        return NoControl().plan(obs, forecast, headroom_kva, loads, signals)


def _headroom_basis(monkeypatch, options):
    """Run one crafted day and return the forecast quantile the runner built headroom from, and the run."""
    seen = []
    real_headroom = run_module.headroom

    def spy(*args, **kwargs):
        seen.append(np.asarray(args[5], dtype=float).copy())  # args[5] is the quantile array
        return real_headroom(*args, **kwargs)

    monkeypatch.setattr(run_module, "headroom", spy)
    monkeypatch.setattr(
        run_module, "build_controller", lambda name, opts, **kwargs: _HeadroomProbe(dict(opts or {}))
    )
    spec = {
        "name": "unit_headroom_basis",
        "days": {"synthetic": {"tmax": 40, "tmin": 28, "n": 1}},
        "seed": 20261207,
        "controller": {"name": "dt_guardian", "params": options},
        "forecaster": {"name": "persistence", "params": {"spread_frac": 0.1}},
        "events": {"overrides": {"disable": ["outages", "comms", "meter", "timeouts"]}},
    }
    result = run_scenario(spec, write=False)
    return seen[0], result


def test_headroom_is_built_from_the_controllers_quantile(monkeypatch):
    # Persistence with spread 0.1 gives p90 = 1.1 x p50 at every step, so the basis is identifiable.
    p90, default_run = _headroom_basis(monkeypatch, {})
    p50, ablation_run = _headroom_basis(monkeypatch, {"use_quantile": 0.5})
    assert p90.max() > 0
    assert np.allclose(p50 * 1.1, p90)
    assert default_run.manifest["headroom_quantile"] == 0.9
    assert ablation_run.manifest["headroom_quantile"] == 0.5


def test_runner_headroom_accepts_an_intermediate_tuning_quantile(monkeypatch):
    p70, run = _headroom_basis(monkeypatch, {"use_quantile": 0.7})
    np.testing.assert_allclose(p70[0], run.timeseries.fc_p50_kva.iloc[0] * 1.05)
    assert run.manifest["headroom_quantile"] == 0.7


def test_headroom_quantile_is_none_for_controllers_without_headroom():
    spec = {
        "name": "unit_no_headroom_manifest",
        "days": {"synthetic": {"tmax": 40, "tmin": 28, "n": 1}},
        "controller": {"name": "no_control"},
        "forecaster": {"name": "persistence"},
    }
    assert run_scenario(spec, write=False).manifest["headroom_quantile"] is None


def test_oracle_forecaster_mismatch_is_refused():
    spec = {
        "name": "unit_oracle_mismatch",
        "days": {"synthetic": {"tmax": 40, "tmin": 28, "n": 1}},
        "controller": {"name": "oracle"},
        "forecaster": {"name": "persistence"},
    }
    with pytest.raises(ValueError, match="runs with forecaster"):
        run_scenario(spec, write=False)
