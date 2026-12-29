"""Optional service accounting. A unit is an hour at full pump flow, never a litre."""

from math import isfinite

import yaml

from dtg.config import repo_root


def service_config() -> dict:
    return yaml.safe_load((repo_root() / "config/water_service.yaml").read_text())


def tank_step(stock: float, capacity: float, draw: float, inflow: float) -> tuple[float, float, float]:
    """Return end inventory, unmet demand at step start and spill, in flow hours."""
    if not all(map(isfinite, (stock, capacity, draw, inflow))) or not (
        0 <= stock <= capacity and capacity > 0 and min(draw, inflow) >= 0
    ):
        raise ValueError("invalid tank state")
    served = min(stock, draw)
    raw = stock - served + inflow
    return min(capacity, raw), draw - served, max(0.0, raw - capacity)


class WaterState:
    """One lane per pump. Each object covers a contiguous run of at most one study week."""

    def __init__(self, capacity: float, cfg: dict):
        self.capacity = capacity
        self.times = cfg["collections"]
        self.size = cfg["draw_size"]
        self.initial = cfg["initial_stock"]
        tank_step(self.initial, capacity, self.size, 0)
        if len(self.times) != 4 or any(
            len(t) != 2 or any(type(x) is not int for x in t) or not 0 <= t[0] < t[1] < 96 for t in self.times
        ):
            raise ValueError("expected two ordered collections per lane")
        self.refilling = [False] * 4
        self.stock = [self.initial] * 4
        self.misses = [0] * 4
        self.unmet = [0.0] * 4
        self.runtime = [0.0] * 4
        self.windows = 0
        self.spill = 0.0
        self.pumped = 0.0

    def advance(self, slot: int, realised_hours: list[float]) -> list[float]:
        """Apply only realised pumping. Midnight resets daily runtime, never the tank."""
        if len(realised_hours) != 4 or any(not 0 <= h <= 0.25 for h in realised_hours):
            raise ValueError("one quarter-hour delivery required for each pump")
        if slot == 0:
            self.runtime = [0.0] * 4
        missing = []
        for i, hours in enumerate(realised_hours):
            due = slot in self.times[i]
            self.stock[i], short, spill = tank_step(
                self.stock[i], self.capacity, self.size if due else 0, hours
            )
            if self.stock[i] >= self.capacity:
                self.refilling[i] = False
            elif due or self.stock[i] < self.size:
                self.refilling[i] = True
            self.windows += int(due)
            self.runtime[i] += hours
            self.pumped += hours
            self.misses[i] += int(short > 1e-8)
            self.unmet[i] += short
            self.spill += spill
            missing.append(short)
        return missing

    def summary(self) -> dict:
        return {
            "windows": self.windows,
            "misses": sum(self.misses),
            "worst_lane_misses": max(self.misses),
            "unmet_h": sum(self.unmet),
            "pumped_h": self.pumped,
            "spill_h": self.spill,
            "end_stock_h": sum(self.stock),
            "end_deficit_h": sum(max(self.initial - x, 0) for x in self.stock),
            **{f"lane_{i + 1}_misses": n for i, n in enumerate(self.misses)},
        }
