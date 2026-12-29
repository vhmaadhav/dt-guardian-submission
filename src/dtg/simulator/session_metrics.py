"""EV completion denominators require a fully observed service interval."""

from dtg.schema import STEP


def ev_summary(sessions, index):
    """Include sessions within one contiguous observation block, including departure at its end.

    The end is the end of the last 15-minute sample. Crossing an unobserved gap
    is truncation even when both timestamps lie between the first/last run dates.
    Incomplete observed sessions count as failures; truncated ones never do.
    """
    blocks = []
    start = previous = index[0]
    for t in index[1:]:
        if t - previous != STEP:
            blocks.append((start, previous + STEP))
            start = t
        previous = t
    blocks.append((start, previous + STEP))
    complete = []
    truncated = []
    for session in sessions.values():
        observed = any(start <= session["arrival"] and session["departure"] <= end for start, end in blocks)
        (complete if observed else truncated).append(session)
    met = sum(s["energy_delivered_kwh"] >= s["energy_need_kwh"] - 1e-6 for s in complete)
    return {
        "ev_eligible_sessions": len(complete),
        "ev_completed_sessions": met,
        "ev_completion_pct": 100.0 * met / len(complete) if complete else None,
        "ev_requested_kwh": sum(s["energy_need_kwh"] for s in complete),
        "ev_delivered_kwh": sum(s["energy_delivered_kwh"] for s in complete),
        "ev_truncated_sessions": len(truncated),
        "ev_truncated_requested_kwh": sum(s["energy_need_kwh"] for s in truncated),
        "ev_truncated_delivered_kwh": sum(s["energy_delivered_kwh"] for s in truncated),
    }
