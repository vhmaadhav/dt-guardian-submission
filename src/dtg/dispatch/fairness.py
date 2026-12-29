"""Rolling seven-day realised comfort burden; zero-burden population is included."""

from collections import deque

import numpy as np
import pandas as pd


def indices(values):
    x = np.asarray(values, dtype=float)
    if not len(x) or np.all(x == 0):
        return {"jain": 1.0, "gini": 0.0, "spread": 0.0, "worst_served": 0.0}
    if (x < 0).any():
        raise ValueError("burdens must be non-negative")
    n = len(x)
    ordered = np.sort(x)
    gini = float(np.sum((2 * np.arange(1, n + 1) - n - 1) * ordered) / (n * x.sum()))
    return {
        "jain": float(x.sum() ** 2 / (n * (x * x).sum())),
        "gini": gini,
        "spread": float(x.max() - x.min()),
        "worst_served": float(x.max()),
    }


class BurdenTracker:
    def __init__(self):
        self.records = deque()

    def add(self, t, load_id, minutes, kwh):
        self.records.append((t, load_id, minutes, kwh))

    def totals(self, t, ids):
        cutoff = t - pd.Timedelta(days=7)
        while self.records and self.records[0][0] <= cutoff:
            self.records.popleft()
        result = {key: [0.0, 0.0] for key in ids}
        for _, key, minutes, kwh in self.records:
            if key in result:
                result[key][0] += minutes
                result[key][1] += kwh
        return result

    def median(self, t, ids):
        values = self.totals(t, ids)
        return float(np.median([v[0] for v in values.values()])) if values else 0.0
