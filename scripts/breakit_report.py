"""Generate the break-it evidence table for issue #59.

SYNTHETIC. Every row comes from ``dtg.experiments.breakit``: a synthetic scenario run or one
controller call on the synthetic neighbourhood. Nothing here is field data.

Run from the repository root::

    PYTHONPATH=src .venv/bin/python scripts/breakit_report.py
    make breakit

The output ``docs/validation/break_it.md`` is generated, never hand-written. A failed expectation
is written into the table and the script exits non-zero, so the artefact still shows what broke.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from dtg.experiments.breakit import CASES, Case, CaseObservation, Result, run_case

FAMILY_TITLES = {
    "thermal": "Thermal extremes (40-48 degC design days)",
    "demand_shock": "Demand and forecast shocks",
    "optimiser_failure": "Optimiser failures",
    "battery_limit": "Battery limits and critical bus",
}

GAPS = (
    "PV-forecast error has no scenario knob in the runner. The bad-forecast case stresses the "
    "supported ambient-forecast bias (`ambient_forecast.bias_c`) only; a broken PV forecast is "
    "not wired through `run_scenario`.",
    "Thermal verification checks the planned profile against the *forecast* ambient. The case "
    "table reports the same planned profile re-checked against the actual ambient, but the control "
    "loop itself has no actual-ambient feedback in a single planning step.",
    "Cases are single design days or one planning step, not Monte Carlo realisations. A pass "
    "means the documented behaviour held in this stress, not a probability of failure.",
    "The battery model is a simulator with no protection-relay, PCS or thermal-runaway dynamics. "
    "The outage cases exercise the documented SoC and critical-bus rules only.",
    "T1 emergency curtailment (`EMERGENCY_LIMITS`, <= 15 min continuous) is not exercised here. "
    "DT Guardian never targets T1 in normal mode and all break-it cases assert that.",
    "Solver runtime grows with the number of binary opt-in circuits. A 20% opt-in variant of the "
    "EV surge case hit the configured 5 s budget and returned `fallback_greedy` with a valid, "
    "logged plan; the committed case uses 10% opt-in and a 30 s test budget so it exercises normal "
    "planning. The timeout path itself is covered by the dedicated optimiser-failure cases.",
    "EV arrivals are drawn by the load generator in 19:00-22:30; the scenario config leaves "
    "`ev_yard.arrival_window` and `ev_yard.departure_window` are not read by `_ev_block`. The EV "
    "surge case therefore means all 20 vehicles present with full need at the peak, not a literal "
    "simultaneous arrival.",
)


def _number(value: Any, digits: int = 1, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return f"{value:.{digits}f}{suffix}"
    return f"{value}{suffix}"


def _evidence(case: Case, observation: CaseObservation) -> str:
    m = observation.metrics
    if case.name in {"thermal_40c", "thermal_44c"}:
        return (
            f"{_number(m['max_forecast_hot_spot_c'], 1, ' degC')} hot spot, "
            f"{_number(m['max_forecast_top_oil_c'], 1, ' degC')} top oil, "
            f"{_number(m['max_headroom_kva'], 1, ' kVA')} headroom, "
            f"{m['verify_solves']} verification solve(s)"
        )
    if case.name == "thermal_48c_scaled":
        return (
            f"uncontrolled {_number(m['baseline_max_hot_spot_c'], 1, ' degC')} hot spot; "
            f"plan {_number(m['max_forecast_hot_spot_c'], 1, ' degC')}; "
            f"{_number(m['max_headroom_kva'], 1, ' kVA')} headroom; "
            f"{', '.join(m['escalation_codes']) or 'no escalation'}"
        )
    if case.name == "ev_surge":
        return (
            f"{m['present_vehicles']}/{m['vehicles']} vehicles present with need; "
            f"+{_number(m['surge_delta_kw'], 1, ' kW')} evening peak; "
            f"{m['n_ev_actions']} EV action(s) this step; "
            f"{_number(m['max_forecast_hot_spot_c'], 1, ' degC')} hot spot"
        )
    if case.name == "bad_ambient_forecast":
        return (
            f"headroom +{_number(m['headroom_gap_kva'], 1, ' kVA')} optimistic at the peak; "
            f"forecast-check {_number(m['max_forecast_hot_spot_c'], 1, ' degC')}; "
            f"actual-ambient re-check {_number(m['max_actual_hot_spot_c'], 1, ' degC')}; "
            f"{', '.join(m['escalation_codes']) or 'no escalation'}"
        )
    if case.name == "deep_overload":
        return (
            f"uncontrolled peak {_number(m['bau_peak_pu'], 2, ' pu')}; "
            f"plan {_number(m['max_planned_kva'], 1, ' kVA')}; "
            f"{', '.join(m['escalation_codes'])}"
        )
    if case.name == "opt_outs":
        return (
            f"{m['n_load_actions']} load actions; "
            f"{_number(m['max_headroom_kva'], 1, ' kVA')} applied headroom; "
            f"{', '.join(m['escalation_codes'])}"
        )
    if case.name == "optimiser_timeout":
        return (
            f"{m['fallback_steps']}/{m['n_steps']} steps fall back; "
            f"{m['optimiser_fallback_events']} logged OPTIMISER_FALLBACK; "
            f"{m['action_events']} action(s); {m['actions_with_t0_t1']} T0/T1 action(s)"
        )
    if case.name == "solver_timeout":
        return (
            f"status {m['solver_status']}; "
            f"{', '.join(m['escalation_codes'])}; "
            f"{m['n_load_actions']} load action(s); "
            f"{'valid' if m['valid_actions'] else 'invalid'} plan"
        )
    if case.name == "infeasible_requirements":
        return (
            f"status {m['solver_status']}; unmet-requirement deficit reported: "
            f"{_number(m['deficit'])}; {', '.join(m['escalation_codes'])}"
        )
    if case.name == "second_level_fallback":
        return (
            f"status {m['solver_status']}; "
            f"direct-load cap {_number(m['direct_cap_kw'], 1, ' kW')} "
            f"(available {_number(m['direct_cap_available_kw'], 1, ' kW')} of "
            f"{_number(m['fallback_cap_pu'] * m['rated_kva'], 1, ' kW')})"
        )
    if case.name == "battery_absent_outage":
        return (
            f"{m['outage_steps']} outage steps; "
            f"{_number(m['critical_served_kw'], 1, ' kW')} served; "
            f"{_number(m['max_critical_unserved_kw'], 1, ' kW')} peak unserved"
        )
    if case.name == "battery_min_soc_outage":
        return (
            f"outage {_number(m['soc_min_observed'], 3)}-{_number(m['soc_max_observed'], 3)} SoC; "
            f"{_number(m['critical_served_kw'], 1, ' kW')} served; "
            f"{_number(m['max_critical_unserved_kw'], 1, ' kW')} peak unserved"
        )
    if case.name == "battery_near_min_outage":
        return (
            f"first step {_number(m['first_step_served_kw'], 1, ' kW')} served, then "
            f"{_number(m['later_max_served_kw'], 1, ' kW')}; "
            f"SoC >= {_number(m['soc_min_observed'], 3)}"
        )
    if case.name == "battery_reserve_clipped":
        return (
            f"reserve {_number(m['reserve_at_max_risk'], 3)}; "
            f"impossible reserve clipped to {_number(m['reserve_extreme_clipped'], 3)}; "
            f"no battery {_number(m['no_battery_reserve'], 1)}"
        )
    return "; ".join(f"{key}={value}" for key, value in m.items() if not isinstance(value, list))


def _basis(case: Case) -> str:
    return case.basis.replace("|", "\\|")


def render(results: list[Result]) -> str:
    """Render the generated Markdown table (``SYNTHETIC`` banner always included)."""
    passed = sum(result.passed for result in results)
    lines = [
        "# Break-it validation (generated)",
        "",
        "**SYNTHETIC.** Every case is a synthetic scenario run or a controller call on the synthetic "
        "neighbourhood model. No row is field data. Generated by `scripts/breakit_report.py`; do not "
        "edit by hand.",
        "",
        f"Cases: **{len(results)}**, passed: **{passed}**, failed: **{len(results) - passed}**. "
        "A failed expectation is still written to the table and makes the generator exit non-zero.",
        "",
        "| Scenario | Family | Stress | Expected mode | Observed | Evidence | Pass/fail |",
        "|---|---|---|---|---|---|---|",
    ]
    for result in results:
        case = result.case
        observed = result.observation.mode if result.observation else "run error"
        evidence = _evidence(case, result.observation) if result.observation else result.failures[0]
        status = "PASS" if result.passed else "FAIL"
        lines.append(
            f"| `{case.name}` | {FAMILY_TITLES.get(case.family, case.family)} | {case.stress} | "
            f"{case.expected} | `{observed}` | {evidence} | **{status}** |"
        )
    failures = [result for result in results if not result.passed]
    if failures:
        lines += ["", "## Failed expectations", ""]
        for result in failures:
            lines.append(f"### `{result.case.name}`")
            lines += [f"- {failure}" for failure in result.failures]
            lines.append("")

    lines += ["", "## Contract basis", ""]
    lines += ["| Scenario | Documented clause |", "|---|---|"]
    for result in results:
        lines.append(f"| `{result.case.name}` | {_basis(result.case)} |")

    lines += ["", "## Uncovered gaps", ""]
    lines += [f"- {gap}" for gap in GAPS]
    lines += [
        "",
        "Regenerate with `make breakit` (or `PYTHONPATH=src .venv/bin/python scripts/breakit_report.py`).",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("docs/validation/break_it.md"),
        help="output Markdown path (default: docs/validation/break_it.md)",
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help="skip cases marked slow (the committed table uses every case)",
    )
    args = parser.parse_args()

    results: list[Result] = []
    failed = False
    for case in CASES:
        if args.fast and case.slow:
            continue
        try:
            results.append(run_case(case))
        except Exception as exc:  # a crash is an observed failure, not a missing row
            failed = True
            results.append(
                Result(case, None, [f"case raised {type(exc).__name__}: {exc}"])  # type: ignore[arg-type]
            )
    failed = failed or any(not result.passed for result in results)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(results), encoding="utf-8")
    print(f"wrote {args.out} ({len(results)} cases, {sum(r.passed for r in results)} passed)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
