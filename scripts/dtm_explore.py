"""Look at the transformer-monitoring data without opening the holdout. Prints summaries only. KAGGLE ONLY."""

from __future__ import annotations

import pandas as pd

from dtg.thermal import dtm


def main() -> None:
    folder = dtm.find_data()
    for name in ("CurrentVoltage.csv", "Overview.csv"):
        raw = pd.read_csv(folder / name)
        t = pd.to_datetime(raw[dtm.TIME])
        print(name, len(raw), "rows,", t.duplicated().sum(), "repeated stamps,", t.min(), "to", t.max())
    df, (train_end, val_end) = dtm.load(folder)
    print("train ends", train_end, "| validation ends", val_end)
    train = df[df.index < train_end]
    print("rows: train", len(train), "validation", len(df) - len(train))
    pd.set_option("display.width", 200, "display.max_columns", 40)
    print(train.describe().T.round(2).to_string())
    gaps = train.index.to_series().diff().dt.total_seconds().div(60)
    print("step minutes:", gaps.describe(percentiles=[0.05, 0.5, 0.95, 0.99]).round(1).to_dict())
    print("gaps over 60 min:", int((gaps > 60).sum()), "| hours lost:", round(gaps[gaps > 60].sum() / 60))
    for c in dtm.TEMPS:
        x = train[c]
        print(
            c,
            "distinct",
            x.nunique(),
            "zeros",
            int((x == 0).sum()),
            "most common",
            x.value_counts().head(5).to_dict(),
        )
        print(
            "   largest jumps",
            x.diff().abs().nlargest(6).tolist(),
            "| unchanged steps",
            round((x.diff() == 0).mean(), 3),
        )
    kva = sum(train[v] * train[i] for v, i in zip(dtm.VOLTAGES, dtm.CURRENTS, strict=True)) / 1000
    print("kVA:", kva.describe(percentiles=[0.05, 0.5, 0.95, 0.99]).round(1).to_dict())
    train = train.assign(kva=kva, rise=train.OTI - train.ATI, wrise=train.WTI - train.OTI)
    cols = ["OTI", "WTI", "ATI", "kva", "rise", "wrise"]
    print("by month\n", train[cols].groupby(train.index.to_period("M")).mean().round(2).to_string())
    print("by hour\n", train[cols].groupby(train.index.hour).mean().round(2).to_string())
    print("correlation\n", train[cols].corr().round(2).to_string())


if __name__ == "__main__":
    main()
