# Forecast validation (generated)

**SYNTHETIC loads**, driven by committed Lucknow reanalysis. Not field validation.

| Model | Coverage | Width kVA | Pinball | MAE kVA | MAPE % |
|---|---:|---:|---:|---:|---:|
| persistence | 0.9930 | 29.585 | 1.487 | 2.954 | 1.878 |
| quantile_gbm_raw | 0.6943 | 10.284 | 0.922 | 2.476 | 1.634 |
| quantile_gbm_cqr | 0.7995 | 11.531 | 0.912 | 2.476 | 1.634 |

Training + evaluation runtime: 8.65 s.

```json
{
  "synthetic": true,
  "train_start": "2024-04-01 00:00:00+05:30",
  "train_end": "2025-04-18 23:45:00+05:30",
  "cal_start": "2025-04-19 00:00:00+05:30",
  "cal_end": "2025-05-24 23:45:00+05:30",
  "test_start": "2025-05-25 00:00:00+05:30",
  "test_end": "2025-06-30 23:45:00+05:30",
  "training_rows": 39744,
  "calibration_rows": 3456,
  "test_rows": 3552
}
```

![Forecast band](fig/forecast_week.png)

Three pooled direct LightGBM quantile models use lead time as a feature. This shares data across 96 horizons and avoids recursive error accumulation. Lag and rolling features use observations strictly before the origin. Whole target horizons stay inside their chronological split.

CQR uses finite-sample score ranks and a rolling 30-day window. Each test day is predicted before its outcomes update calibration. Time dependence means nominal coverage is not a formal guarantee.

Limitations: both summers come from the same synthetic generator; PV forecasts are perfect and EV requests are assumed booked in advance. Ambient forecasts contain configured AR(1) error. This does not establish accuracy on a real feeder. The plot is the hottest holdout week, not the 2024 heatwave used in training.

API reference: https://lightgbm.readthedocs.io/en/stable/Python-API.html

Regenerate with `.venv/bin/python scripts/eval_forecast.py`.
