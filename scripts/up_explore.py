"""Look at the Bareilly smart meters (development city). Kaggle only.

Mathura is the sealed test city: only its rows and dates are counted, no reading is printed.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd


def main(root: Path = Path("/kaggle/input")) -> None:
    files = sorted(f for f in root.rglob("*.csv") if f.name.startswith(("CEEW", "SM Cleaned")))
    pd.set_option("display.width", 200, "display.max_columns", 30)
    parts = []
    for f in files:
        head = pd.read_csv(f, nrows=3)
        city = "Bareilly" if "Bareilly" in f.name or " BR" in f.name else "Mathura"
        print("\n==", f.name, "|", city, "|", list(head.columns))
        if "Aggregated" in f.name:
            continue
        if city == "Mathura":
            t = pd.read_csv(f, usecols=[c for c in head.columns if "imestamp" in c or "meter" in c.lower()])
            stamp = pd.to_datetime(
                t.iloc[:, 0] if "imestamp" in t.columns[0] else t.iloc[:, 1], errors="coerce"
            )
            print(len(t), "rows", stamp.min(), "to", stamp.max())
            continue
        print(head.to_string())
        df = pd.read_csv(f)
        df.columns = [c.strip() for c in df.columns]
        time = next(c for c in df if "imestamp" in c)
        df[time] = pd.to_datetime(df[time], errors="coerce")
        print(
            len(df), "rows", df[time].min(), "to", df[time].max(), "| bad stamps", int(df[time].isna().sum())
        )
        print(df.describe().T.round(3).to_string())
        parts.append(df.rename(columns={time: "t"}))
    df = pd.concat(parts)
    kwh = next(c for c in df if "kwh" in c.lower())
    volt = next(c for c in df if "volt" in c.lower())
    meter = next(c for c in df if "meter" in c.lower())
    print(
        "\nALL BAREILLY",
        len(df),
        "rows,",
        df[meter].nunique(),
        "meters, repeats",
        int(df.duplicated([meter, "t"]).sum()),
    )
    month = df.t.dt.to_period("M")
    g = df.groupby(month)
    table = {"meters": g[meter].nunique(), "rows": g.size(), "kwh_mean": g[kwh].mean()}
    table |= {"volt_mean": g[volt].mean(), "volt_zero": g[volt].apply(lambda v: (v < 50).mean())}
    print(pd.DataFrame(table).round(4).to_string())
    per = df.groupby(meter)[kwh].agg(["count", "mean", "max"])
    print(per.describe().round(4).to_string())
    print("by hour", df.groupby(df.t.dt.hour)[kwh].mean().round(4).to_dict())
    step = df.sort_values([meter, "t"]).groupby(meter).t.diff().dt.total_seconds().div(60)
    print("minutes between readings", step.value_counts().head(8).to_dict())
    n = df.groupby(df.t.dt.floor("15min"))[meter].nunique()
    print("meters reporting per 15 min", n.describe().round(1).to_dict())


if __name__ == "__main__":
    main()
