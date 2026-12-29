"""Reproduce the worked example in IEC 60076-7 Annex C (IS 2026 (Part 7):2009, Annex C).

Source: IS 2026 (Part 7):2009 = IEC 60076-7:2005, Annex C. Tables C.1 (input) and C.2 (output) are
transcribed into ``fixtures/iec_annex_c.csv`` for testing only; see ``fixtures/README.md``.

Example parameters (Annex C, clause 1): dtheta_or = 45 K, dtheta_hr = 35 K, tau_o = 150 min,
tau_w = 7 min, R = 8, x = 0.8, y = 1.3, k11 = 0.5, k21 = 2.0, k22 = 2.0, thermally upgraded paper.
The rated hot spot is 30 + 45 + 35 = 110 degC at 30 degC ambient. Time step 3 min (clause 2).
Initial conditions (clause 3): steady state at the first sample, loss of life zero.

Two conventions of the standard's scheme are reproduced here, because the reference values depend on them:

* Table C.1 row n gives the load and ambient for the interval that ends at t_n. The standard's
  equations (C.6) to (C.9) at step n use K(n) and theta_a(n). So ``simulate`` is fed rows 1 to 40, and
  its initial state is the steady state at row 0.
* The standard advances the equations with one explicit (forward Euler) step of 3 min per interval. A
  finer sub-step gives a different answer (see the report on #16). So the test uses ``substep_min=3``.

The hot spot is compared at every step. The tolerance is 0.1 K. Table C.2 is printed to 0.1 K, so its own
rounding error is up to 0.05 K; the measured max error is 0.050 K, so 0.1 K leaves a 2x margin.

Loss of life is integrated with the hot spot at the end of each sub-step (IEC 60076-7 eq. C.13), the same
convention as the table. It is compared at every step, within 1 min (Table C.2 is printed in whole minutes,
so its own rounding is 0.5 min), and at the final step within 5 %. See ``docs/thermal-method.md``,
Reference example.
"""

import csv
from pathlib import Path

import numpy as np
import pytest

from dtg.thermal.model import ThermalParams, simulate, steady_state

FIXTURE = Path(__file__).parent / "fixtures" / "iec_annex_c.csv"
HOT_SPOT_TOL_K = 0.1  # measured max error 0.050 K (Table C.2 rounding bound); 2x margin
LOL_REL_TOL = 0.05
LOL_STEP_TOL_MIN = 1.0
DT_MIN = 3.0
SUBSTEP_MIN = 3.0  # the standard's own explicit step; see the module docstring


@pytest.fixture(scope="module")
def annex_c():
    with FIXTURE.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    cols = {name: np.array([float(r[name]) for r in rows]) for name in rows[0]}
    assert cols["step"].tolist() == list(range(41))
    return cols


@pytest.fixture(scope="module")
def annex_c_params():
    return ThermalParams(
        rated_kva=1.0,  # load factor K is passed directly as kva
        cooling="ONAN",
        delta_theta_or_k=45.0,
        delta_theta_hr_k=35.0,
        r_loss_ratio=8.0,
        x_oil_exp=0.8,
        y_winding_exp=1.3,
        k11=0.5,
        k21=2.0,
        k22=2.0,
        tau_o_min=150.0,
        tau_w_min=7.0,
        paper="upgraded",
    )


def test_annex_c_rated_hot_spot_is_110c_at_30c(annex_c_params):
    state = steady_state(1.0, 30.0, annex_c_params)
    assert state.hot_spot_c == pytest.approx(110.0, abs=1e-9)


def test_annex_c_initial_conditions_match_clause_3(annex_c, annex_c_params):
    init = steady_state(annex_c["load_factor"][0], annex_c["ambient_c"][0], annex_c_params)
    # Clause 3 gives 63.9 degC, dtheta_h1 = 53.2 K, dtheta_h2 = 26.6 K, hot spot 90.5 degC (Table C.2).
    assert init.top_oil_c == pytest.approx(63.9, abs=0.05)
    assert init.dtheta_h1 == pytest.approx(53.2, abs=0.05)
    assert init.dtheta_h2 == pytest.approx(26.6, abs=0.05)
    assert init.hot_spot_c == pytest.approx(annex_c["hot_spot_ref_c"][0], abs=0.05)


def test_annex_c_hot_spot_matches_table_c2_every_step(annex_c, annex_c_params):
    init = steady_state(annex_c["load_factor"][0], annex_c["ambient_c"][0], annex_c_params)
    df = simulate(
        annex_c["load_factor"][1:],
        annex_c["ambient_c"][1:],
        annex_c_params,
        init=init,
        dt_min=DT_MIN,
        substep_min=SUBSTEP_MIN,
    )
    model = df["hot_spot_c"].to_numpy()
    reference = annex_c["hot_spot_ref_c"][1:]
    max_abs_error = float(np.max(np.abs(model - reference)))
    print(f"Annex C hot spot: max abs error {max_abs_error:.3f} K over {len(model)} steps")
    assert max_abs_error <= HOT_SPOT_TOL_K


def test_annex_c_final_loss_of_life_within_5_percent(annex_c, annex_c_params):
    init = steady_state(annex_c["load_factor"][0], annex_c["ambient_c"][0], annex_c_params)
    df = simulate(
        annex_c["load_factor"][1:],
        annex_c["ambient_c"][1:],
        annex_c_params,
        init=init,
        dt_min=DT_MIN,
        substep_min=SUBSTEP_MIN,
    )
    model_min = float(df["loss_of_life_h"].iloc[-1]) * 60.0
    reference_min = float(annex_c["lol_ref_min"][-1])
    rel_error = abs(model_min - reference_min) / reference_min
    print(
        f"Annex C loss of life: model {model_min:.1f} min, table {reference_min:.0f} min, rel {rel_error:.4%}"
    )
    assert reference_min == pytest.approx(8851.0)
    assert rel_error <= LOL_REL_TOL


def test_annex_c_loss_of_life_matches_table_c2_every_step(annex_c, annex_c_params):
    init = steady_state(annex_c["load_factor"][0], annex_c["ambient_c"][0], annex_c_params)
    df = simulate(
        annex_c["load_factor"][1:],
        annex_c["ambient_c"][1:],
        annex_c_params,
        init=init,
        dt_min=DT_MIN,
        substep_min=SUBSTEP_MIN,
    )
    model_min = df["loss_of_life_h"].to_numpy() * 60.0
    reference_min = annex_c["lol_ref_min"][1:]
    max_abs_error = float(np.max(np.abs(model_min - reference_min)))
    print(f"Annex C loss of life: max abs error {max_abs_error:.2f} min over {len(model_min)} steps")
    assert max_abs_error <= LOL_STEP_TOL_MIN
