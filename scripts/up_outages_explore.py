"""Power cuts in the Bareilly smart-meter record (development city). Mathura is not opened. Kaggle only.

A meter is "without power" when its 3-minute average voltage is below 50 V. That can also be a switched-off
home or a meter fault, so the script checks how often many homes go dark together.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from dtg.forecasting.up_meters import CITY_FILES


def voltage(root: Path) -> pd.DataFrame:
    """Voltage per home on a 3-minute index, NaN where the meter sent nothing."""
    parts = []
    for f in sorted(f for p in CITY_FILES["Bareilly"] for f in root.rglob(p)):
        df = pd.read_csv(f, usecols=["x_Timestamp", "z_Avg Voltage (Volt)", "meter"])
        df["t"] = pd.to_datetime(df.x_Timestamp)
        parts.append(df.pivot_table(index="t", columns="meter", values="z_Avg Voltage (Volt)"))
    v = pd.concat(parts).groupby(level=0).mean()
    return v.reindex(pd.date_range(v.index[0], v.index[-1], freq="3min")).astype("float32")


def runs(flag: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Start and length of each run of True."""
    edge = np.diff(np.concatenate([[0], flag.astype(np.int8), [0]]))
    start = np.flatnonzero(edge == 1)
    return start, np.flatnonzero(edge == -1) - start


def main() -> None:
    v = voltage(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/kaggle/input"))
    seen, dark = v.notna(), v < 50
    print("homes", v.shape[1], "| hours a day dark, by home:")
    print((24 * dark.sum() / seen.sum()).describe().round(2).to_dict())
    share = dark.sum(axis=1) / seen.sum(axis=1).where(seen.sum(axis=1) >= 15)
    print("share of time with at least x of homes dark:")
    print({x: round(float((share >= x).mean()), 4) for x in (0.1, 0.2, 0.3, 0.5, 0.7, 0.9)})
    c = dark.where(seen).astype("float32").corr().to_numpy()
    c = c[np.triu_indices(len(c), 1)]
    print(
        "do two homes go dark together? correlation:", np.nanpercentile(c, [5, 25, 50, 75, 95, 99]).round(2)
    )
    # Homes on one line should share cuts: group them by that.
    order = dark.where(seen).astype("float32").corr().fillna(0)
    left, groups = set(order.columns), []
    while left:
        seed = max(left, key=lambda m: (order.loc[m, list(left)] > 0.6).sum())
        near = [m for m in left if m == seed or order.loc[seed, m] > 0.6]
        groups.append(near)
        left -= set(near)
    print("groups of homes that go dark together (correlation above 0.6):", [len(g) for g in groups])
    for g in [g for g in groups if len(g) >= 4][:6]:
        n = seen[g].sum(axis=1)
        out = ((dark[g].sum(axis=1) / n) >= 0.7) & (n >= 3)
        start, length = runs(out.to_numpy())
        minutes = length * 3
        long = minutes >= 9
        days = (n >= 3).sum() * 3 / 1440
        print(f"\ngroup of {len(g)}: {long.sum()} cuts of 9 min or more in {days:.0f} days,"
              f" {minutes[long].sum() / 60 / days:.2f} h a day")  # fmt: skip
        print("  minutes:", np.percentile(minutes[long], [10, 50, 75, 90, 95, 99, 100]).round())
        print(
            "  over 1 h",
            (minutes >= 60).sum(),
            "over 2 h",
            (minutes >= 120).sum(),
            "over 6 h",
            (minutes >= 360).sum(),
        )
        hour = pd.Series(v.index[start[long]].hour).value_counts().sort_index()
        print("  starts by hour", hour.to_dict())
        mean = v[g].where(~dark[g]).mean(axis=1)
        usual = mean.groupby(mean.index.hour).transform("median")
        gap = (mean - usual).to_numpy()
        for back in (1, 2, 5, 10, 20):
            at = start[long] - back
            print(
                f"  volts from usual, {back * 3} min before:",
                np.nanpercentile(gap[at[at >= 0]], [10, 50, 90]).round(1),
            )
        print("  volts from usual, any time:", np.nanpercentile(gap, [10, 50, 90]).round(1))


if __name__ == "__main__":
    main()
