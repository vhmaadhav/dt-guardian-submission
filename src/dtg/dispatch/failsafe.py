"""Local fail-safe chain: slack-first EVs, pumps, least-burden AC, then safe hold."""

import numpy as np

from dtg.config import value
from dtg.dispatch.assets import ControlLevel, eligible_assets, presence_mask
from dtg.dispatch.types import ActionKind, Escalation, Plan


def greedy(controller, obs, forecast, headroom, loads, signals):
    state, eligible, bau, _, _ = controller.context(obs, forecast, loads)
    predicted = float(forecast.p90[0])
    actions = []
    # The forecast includes the original charging schedule. Replace that contribution once
    # with what will actually restart without a setpoint, including any deferred energy.
    evs = []
    for key, f in loads.items():
        if f.load_class != "ev_charger" or obs.t >= f.deadline:
            continue
        if not obs.endpoint_online.get(key, True):
            # No control or live charge telemetry. Reserve rated power while present,
            # including extra dwell, net of any charge already in the BAU forecast.
            if not presence_mask(f, forecast.index[:1])[0]:
                continue
            vehicle = key.split("/")[0]
            scheduled = controller.loadset.p_kw.at[obs.t, vehicle] if obs.t >= f.earliest else 0.0
            predicted += max(0.0, f.p_max_kw - scheduled) / f.pf
            continue
        if key not in eligible or obs.t < f.earliest:
            continue  # extra dwell only draws power with an explicit SHIFT
        default_kw = state["ev"][key]["available_kw"]
        predicted += (default_kw - bau[key][0]) / f.pf
        if default_kw > 0:
            evs.append((key, f))
    evs.sort(
        key=lambda item: (
            -float(
                (item[1].deadline - obs.t).total_seconds() / 3600
                - state["ev"][item[0]]["remaining_kwh"] / item[1].p_max_kw
            ),
            item[0],
        )
    )
    for key, f in evs:
        if predicted <= headroom[0]:
            break
        s = state["ev"][key]
        # Remaining physical charging slots, including dwell gaps and supply schedule.
        capacity = (
            float((presence_mask(f, forecast.index)[1:] & signals.supply_available[1:]).sum())
            * controller.step_hours
            * f.p_max_kw
        )
        if capacity >= s["remaining_kwh"] - 1e-8:
            relief = s["available_kw"] / f.pf
            actions.append(
                controller.make_action(
                    obs,
                    key,
                    ActionKind.SHIFT,
                    0.0,
                    -relief,
                    "thermal headroom; defer EV with deadline slack",
                    True,
                )
            )
            predicted -= relief
    for key, f in eligible.items():
        if predicted <= headroom[0]:
            break
        if f.load_class != "pump":
            continue
        remain = max(0.0, f.daily_run_h * 60 - state["pumps"][key]["run_minutes_today"])
        slots = sum(
            t.date() == obs.t.date() and f.window[0] <= t.time() < f.window[1] for t in forecast.index[1:]
        )
        if slots * 15 >= remain:
            actions.append(
                controller.make_action(
                    obs,
                    key,
                    ActionKind.SHIFT,
                    0.0,
                    -bau[key][0] / f.pf,
                    "thermal headroom; pump window has slack",
                    True,
                )
            )
            predicted -= bau[key][0] / f.pf
    # On heat-alert steps vulnerable cooling is not eligible for curtailment, as in the optimiser.
    alert_now = bool(getattr(controller, "heat_alert_active", False))
    ids = [
        key
        for key, f in eligible.items()
        if f.control is ControlLevel.OPT_IN and not (alert_now and f.vulnerable)
    ]
    burden = controller.burden.totals(obs.t, ids)
    for key in sorted(ids, key=lambda k: (burden[k][0], k)):
        if predicted <= headroom[0]:
            break
        f = eligible[key]
        c = state["curtailment"][key]
        if (
            c["curtailed_min_today"] + 15 <= f.max_curtail_daily_min
            and c["curtailed_continuous_min"] + 15 <= f.max_curtail_continuous_min
            and bau[key][0] > 0
        ):
            actions.append(
                controller.make_action(
                    obs,
                    key,
                    ActionKind.CURTAIL,
                    bau[key][0],
                    -bau[key][0] / f.pf,
                    "thermal headroom; lowest rolling comfort burden",
                )
            )
            predicted -= bau[key][0] / f.pf
    return actions, predicted


def fallback(controller, obs, forecast, headroom, loads, signals, reason):
    escalations = [Escalation(obs.t, "OPTIMISER_FALLBACK", reason)]
    if not signals.supply_available[0]:
        return Plan(obs.t, [], escalations, "fallback_greedy", 0.0)
    try:
        actions, predicted = greedy(controller, obs, forecast, headroom, loads, signals)
        status = "fallback_greedy"
    except Exception as exc:
        # Safety boundary before hold_last: any internal greedy failure (including IndexError,
        # TypeError, AttributeError) degrades to hold_last, while BaseException still propagates.
        escalations.append(Escalation(obs.t, "GREEDY_FALLBACK_ERROR", f"{type(exc).__name__}: {exc}"))
        actions = controller.safe_actions(
            controller.last_safe, obs, loads, heat_alert=bool(getattr(controller, "heat_alert_active", False))
        )
        # Conservative direct-load cap is relative to aggregate DT demand, not each appliance rating.
        eligible = eligible_assets(loads, obs.endpoint_online)
        cap = value(controller.cfg, "dispatch.fallback_cap_pu") * controller.params.rated_kva
        available = max(0.0, cap - float(forecast.p90[0]))
        actions = [
            a
            for a in actions
            if a.load_id not in eligible or eligible[a.load_id].control is not ControlLevel.DIRECT
        ]
        state = controller.plant.device_states(obs.t)
        for key, f in eligible.items():
            if f.control is ControlLevel.DIRECT:
                kw = min(f.p_max_kw, available * f.pf)
                if f.load_class == "pump":
                    # A budget is a ceiling. Do not start an idle pump or repeat work already done.
                    minutes = max(0.0, f.daily_run_h * 60 - state["pumps"][key]["run_minutes_today"])
                    scheduled = controller.loadset.p_kw.at[obs.t, key]
                    if not f.window[0] <= obs.t.time() < f.window[1]:
                        scheduled = 0.0
                    kw = min(kw, scheduled, f.p_max_kw * minutes / controller.step_minutes)
                available = max(0.0, available - kw / f.pf)
                actions.append(
                    controller.make_action(
                        obs,
                        key,
                        ActionKind.SHIFT,
                        kw,
                        0.0,
                        "hold last safe plan; conservative 0.9 pu direct-load cap",
                        False,
                    )
                )
        predicted = float(forecast.p90[0])  # conservative: do not certify this degraded plan safe
        status = "hold_last"
    if predicted > headroom[0] + 1e-6 or not np.isfinite(predicted):
        escalations.append(
            Escalation(
                obs.t,
                "INSUFFICIENT_FLEX",
                "cannot keep DT inside envelope with available flexibility — reinforcement required",
            )
        )
    return Plan(obs.t, actions, escalations, status, 0.0)
