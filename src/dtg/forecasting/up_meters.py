"""Loader for the CEEW smart meters of Bareilly and Mathura, Uttar Pradesh (CC0).

Source: Council on Energy, Environment and Water (Agrawal and others). Kaggle copy
``jehanbhathena/smart-meter-data-mathura-and-bareilly``. Readings every 3 minutes, 2019 to 2021.

Bareilly is for development. Mathura is the sealed test city: it is loaded only with ``open_test=True``,
which only ``scripts/up_test.py``, ``scripts/up_outage_test.py``, and ``scripts/up_replay_test.py`` pass.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

CITY_FILES = {
    "Bareilly": ("SM Cleaned Data BR2019.csv", "CEEW - Smart meter data Bareilly 202*.csv"),
    "Mathura": ("CEEW - Smart meter data Mathura 20*.csv", "SM Cleaned Data MH2021.csv"),
}


def load_homes(city: str, root: Path = Path("/kaggle/input"), open_test: bool = False) -> pd.DataFrame:
    """Average kW per home on a regular 15-minute index, one column per home, NaN while a meter is silent."""
    if city == "Mathura" and not open_test:
        raise PermissionError("Mathura is the sealed test city")
    files = sorted(f for pattern in CITY_FILES[city] for f in root.rglob(pattern))
    if not files:
        raise SystemExit(f"no {city} files under {root}")
    parts = []
    for f in files:
        df = pd.read_csv(f, usecols=["x_Timestamp", "t_kWh", "meter"])
        df["t"] = pd.to_datetime(df.x_Timestamp).dt.floor("15min")
        # kWh in 3 minutes, times 20, is average kW. A quarter hour needs at least three of its five readings.
        g = df.groupby(["t", "meter"]).t_kWh.agg(["mean", "count"])
        parts.append((g["mean"] * 20).where(g["count"] >= 3))
    wide = pd.concat(parts).groupby(level=[0, 1]).mean().unstack("meter")
    return wide.reindex(pd.date_range(wide.index[0], wide.index[-1], freq="15min"))


def load_voltage(city: str, root: Path = Path("/kaggle/input"), open_test: bool = False) -> pd.DataFrame:
    """Average phase voltage per home on a regular 3-minute index, NaN while a meter is silent."""
    if city == "Mathura" and not open_test:
        raise PermissionError("Mathura is the sealed test city")
    files = sorted(f for pattern in CITY_FILES[city] for f in root.rglob(pattern))
    if not files:
        raise SystemExit(f"no {city} files under {root}")
    cols = ["x_Timestamp", "z_Avg Voltage (Volt)", "meter"]
    parts = []
    for f in files:
        df = pd.read_csv(f, usecols=cols)
        missing = [c for c in cols if c not in df.columns]
        if missing:
            raise ValueError(f"{f.name} missing required columns: {missing}")
        df["t"] = pd.to_datetime(df["x_Timestamp"])
        parts.append(df.pivot_table(index="t", columns="meter", values="z_Avg Voltage (Volt)"))
    v = pd.concat(parts).groupby(level=0).mean().sort_index()
    grid = pd.date_range(v.index[0].floor("3min"), v.index[-1].ceil("3min"), freq="3min")
    kept = v.index.isin(grid).mean()
    if kept < 0.95:
        raise ValueError(f"{city} voltage timestamps off 3-minute grid ({100 * (1 - kept):.1f}% dropped)")
    return v.reindex(grid).astype("float32")
