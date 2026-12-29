# UX wireframes (static, synthetic)

Supporting design artefacts — UX wireframes for Schneider Challenge 03. All numbers are example outputs, not field data.

- `community-member.svg` / `.png`: phone screen, 390×844, for an opt-in resident (savings, critical-bus status, fair-rotation log, urgent override).
- `field-operator.svg` / `.png`: console, 1280×800, for the local SHG / cooperative operator (edge health, failsafe, fairness, BESS, DT loading, actions).

Config basis (`config/assumptions.yaml`): 195 low-income households (scenario class, not feeder total), 4 pumps at 3.7 kW, critical bus = clinic 5 kW + telecom 3 kW (T0), 200 kVA DT, 30 kWh BESS (scenario; default 0). Limits: top-oil 105 °C, hot-spot 120 °C (IEC normal); PSPCL rated hot-spot 95 °C.

## Widget to backend signal

- Solar-window savings, kWh shifted: dispatch shifts plus `solar_window_start/end` (press-reported, tier C). No dedicated metric yet.
- Critical-bus status, BESS SoC: `bess_soc` in `src/dtg/schema.py`; reserve floor in `src/dtg/dispatch/battery.py` (`reserve_soc`, `heat_reserve_extra`).
- Fair-rotation log, deferrals: `BurdenTracker` in `src/dtg/dispatch/fairness.py`; `curtailment_by_load` in `src/dtg/experiments/metrics.py`.
- Jain, Gini, spread: `fairness_jain_index`, `fairness_gini_index`, `fairness_spread_min` in `metrics.py`; `indices()` in `fairness.py`.
- MILP vs fallback: `src/dtg/dispatch/failsafe.py` (`greedy`, `fallback`); `OPTIMISER_FALLBACK` in `src/dtg/dispatch/types.py`.
- DT loading, top-oil, hot-spot: `dt_kva_pu`, `top_oil_c`, `hot_spot_c` in `schema.py`; `max_hot_spot_c`, `max_top_oil_c` in `metrics.py`.
- Today's actions: `src/dtg/dispatch/optimizer.py` (no text feed yet).
- Urgent override, weekly cap: no backend signal yet; the cap of 2 per week is illustrative.
- Edge health, last sync, offline: no `src/dtg` signal found; mock values, flagged on screen.

Dashboard reference: `src/dtg/dashboard/build.py` (KPI cards, SoC chart, fallback badge).
