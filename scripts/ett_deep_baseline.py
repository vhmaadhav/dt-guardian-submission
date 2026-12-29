"""Deep baseline for ETT-small OT: a small LSTM, standard ETT protocol (#123). KAGGLE ONLY.

This script is never run on the laptop (rule: deep training goes to Kaggle). It is committed so the
Kaggle command is reproducible from a clean commit. The laptop test suite only covers the windowing helper.

Protocol (Informer-style, multivariate, hourly):
- inputs: 96 h of [OT, HUFL, HULL, MUFL, MULL, LUFL, LULL], standardised with training mean and std;
- target: OT for the next 24 h (direct multi-step forecast);
- split: the Informer 12/4/4-month chronological split; the val and test windows take their input context
  from the preceding rows (as the Informer loader does), but every target lies inside its own split;
- model: 2-layer LSTM (hidden 64) with a linear head, Adam 1e-3, batch 128, at most 20 epochs,
  early stop on val MSE (patience 3), torch seed 0;
- metrics: MSE/MAE in standardised units (Informer convention) and MAE/RMSE in degC after inverse scaling.

Task difference: the physics model in ett_thermal_fit.py is a free run that receives no OT after training.
This LSTM sees the last 96 h of observed OT at every forecast origin. The two numbers are not comparable as
a ranking. Only the 24 h-ahead numbers are reported here.

Usage (Kaggle custom job; only /kaggle/working/out survives):
    python scripts/ett_deep_baseline.py --file ETTh1 --out /kaggle/working/out/ett/ETTh1-deep
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from dtg.thermal import ett

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw" / "ett"
MANIFEST = ROOT / "data" / "ett" / "manifest.json"
SEQ_LEN, PRED_LEN = 96, 24
FEATURES = ("OT", *ett.LOAD_COLS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--file", default="ETTh1", choices=["ETTh1", "ETTh2", "ETTm1", "ETTm2"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=20)
    args = parser.parse_args(argv)

    try:
        import torch
        from torch import nn
    except ImportError:
        print(
            "torch is not installed in this environment; this script is for the Kaggle kernel",
            file=sys.stderr,
        )
        return 2

    name = f"{args.file}.csv"
    ett.verify_manifest(RAW_DIR, [name], MANIFEST)
    df = ett.load_ett(RAW_DIR / name)
    spd = round(1440 / ett.step_minutes(df))
    splits = ett.split_slices(len(df), spd)
    values = df[list(FEATURES)].to_numpy(dtype=float)
    tr = splits["train"]
    mean, std = values[tr].mean(axis=0), values[tr].std(axis=0)
    scaled = (values - mean) / std  # training statistics only

    def windows(sl: slice):
        start = max(sl.start - SEQ_LEN, 0)  # context rows may come from the preceding split
        return ett.make_windows(scaled, 0, SEQ_LEN, PRED_LEN, start, sl.stop)

    x_tr, y_tr = windows(tr)
    x_va, y_va = windows(splits["val"])
    x_te, y_te = windows(splits["test"])

    torch.manual_seed(0)
    np.random.seed(0)

    class Lstm(nn.Module):
        def __init__(self, n_in: int, hidden: int = 64):
            super().__init__()
            self.lstm = nn.LSTM(n_in, hidden, num_layers=2, batch_first=True)
            self.head = nn.Linear(hidden, PRED_LEN)

        def forward(self, x):
            out, _ = self.lstm(x)
            return self.head(out[:, -1, :])

    model = Lstm(len(FEATURES))
    opt = torch.optim.Adam(model.parameters(), lr=1e-3)
    loss_fn = nn.MSELoss()

    def to_t(a):
        return torch.tensor(a, dtype=torch.float32)

    xtr, ytr, xva, yva = to_t(x_tr), to_t(y_tr), to_t(x_va), to_t(y_va)

    best, best_state, bad, history = float("inf"), None, 0, []
    for _ in range(args.epochs):
        model.train()
        perm = torch.randperm(len(xtr))
        for i in range(0, len(xtr), 128):
            idx = perm[i : i + 128]
            opt.zero_grad()
            loss = loss_fn(model(xtr[idx]), ytr[idx])
            loss.backward()
            opt.step()
        model.eval()
        with torch.no_grad():
            val_mse = float(loss_fn(model(xva), yva))
        history.append(val_mse)
        if val_mse < best:
            best, bad = val_mse, 0
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        else:
            bad += 1
            if bad >= 3:
                break
    model.load_state_dict(best_state)
    model.eval()
    with torch.no_grad():
        pred = model(to_t(x_te)).numpy()

    ot_mean, ot_std = mean[0], std[0]
    y_c = y_te * ot_std + ot_mean
    p_c = pred * ot_std + ot_mean
    std_mse = float(np.mean((pred - y_te) ** 2))
    std_mae = float(np.mean(np.abs(pred - y_te)))
    result = {
        "file": name,
        "horizon_h": PRED_LEN,
        "seq_len_h": SEQ_LEN,
        "epochs_run": len(history),
        "best_val_mse_std": best,
        "test_mse_std": std_mse,
        "test_mae_std": std_mae,
        "test_mae_c": float(np.mean(np.abs(p_c - y_c))),
        "test_rmse_c": float(np.sqrt(np.mean((p_c - y_c) ** 2))),
        "n_test_windows": int(len(x_te)),
        "features": list(FEATURES),
        "torch": torch.__version__,
        "protocol": "Informer-style 12/4/4-month split; LSTM 2x64; seed 0; not run locally",
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "deep_baseline.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
