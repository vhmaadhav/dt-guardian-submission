"""Deterministic pump requests. Only E receives an issued forecast, never realised future supply."""

from collections.abc import Sequence

from dtg.dispatch.registry import WATER_POLICIES
from dtg.simulator.water import WaterState


def request_order(
    arm: str, slot: int, state: WaterState, spare: int, future_slots: Sequence[int]
) -> list[int]:
    """Return requested lane IDs. Inflow starts after collection. Pump-hours advance on realisation."""
    if arm not in WATER_POLICIES:
        raise ValueError(f"unknown service arm {arm}")
    if not 20 <= slot < 88:
        return []
    queue = []
    for i, times in enumerate(state.times):
        stock = max(0.0, state.stock[i] - (state.size if slot in times else 0))
        remaining = 16 - round(4 * state.runtime[i])
        if remaining <= 0 or stock + 0.25 > state.capacity:
            continue
        if arm == "A":
            start = 20 if i < 2 else 72
            if start <= slot < start + 16:
                queue.append((0, 0, i))
            continue
        if arm == "B":
            if slot >= 36:
                queue.append((0, 0, i))
            continue
        # Cover the next announced draw or restore opening stock before the pump window closes.
        targets = [t for t in times if t > slot] + [88]
        needed = 0.0
        for deadline in targets:
            needed += state.size if deadline < 88 else state.initial
            if needed > stock:
                break
        deficit = min(remaining, round(4 * (needed - stock)))
        if deficit <= 0:
            continue
        slack = deadline - slot - deficit
        if stock >= state.size and not state.refilling[i] and slot not in times:
            continue
        if arm in ("E", "E_model"):
            # Hold a discretionary start for a lower-stress slot only when the issued
            # schedule still has a one-hour buffer per lane. Remain causal on outages.
            available = sum(future_slots[: deadline - slot - 1]) / 4
            slack = min(slack, available - deficit)
            if spare < 4 and slack > 4:
                continue
        queue.append((slack, -state.unmet[i], i))
    order = [i for _, _, i in sorted(queue)]
    if arm in ("D", "E", "E_model"):
        return order[:spare]
    return order
