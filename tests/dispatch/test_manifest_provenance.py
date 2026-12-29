"""The run manifest names the controller variant and the quantile it planned/held headroom on (#55).

The class name alone ("dt_guardian") cannot distinguish DT Guardian from its ablations, so a saved
run could not be traced back to the configuration that produced it. These fields make
``results/``-style artefacts self-describing.
"""

import pytest

from dtg.simulator.run import run_scenario


def _spec(controller_name):
    return {
        "name": "manifest_provenance",
        "description": "manifest wiring check, one synthetic day",
        "variant": "DT-REF",
        "seed": 20261207,
        "days": {"synthetic": {"tmax": 44, "tmin": 30, "n": 1}},
        "controller": {"name": controller_name, "params": {}},
        "forecaster": {"name": "oracle"},
        "bess_kwh": 0,
        "events": {"overrides": {"disable": ["outages", "comms", "meter", "timeouts"]}},
        "headroom_every_steps": 4,
    }


def test_no_control_manifest_records_the_label_and_no_headroom():
    result = run_scenario(_spec("no_control"), write=False)
    assert result.manifest["controller"] == "no_control"
    assert result.manifest["controller_label"] == "no_control"
    assert result.manifest["controller_params"] == {}
    assert result.manifest["headroom_quantile"] is None


@pytest.mark.slow
def test_ablation_manifest_records_resolved_params_and_headroom_quantile():
    result = run_scenario(_spec("dtg_no_uncertainty"), write=False)
    assert result.manifest["controller"] == "dt_guardian"
    assert result.manifest["controller_label"] == "dtg_no_uncertainty"
    assert result.manifest["controller_params"] == {"use_quantile": 0.5}
    assert result.manifest["headroom_quantile"] == pytest.approx(0.5)
