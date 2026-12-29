# Distribution Transformer Copper-Loss ($I^2R$) Analysis

> **SYNTHETIC loads on real Open-Meteo Lucknow reanalysis weather.** Standalone check computed from the verified replay runs in `outputs/immersive/runs/` using the repository's committed `losses_kwh` metric definition (`src/dtg/experiments/metrics.py`). Not committed into `results/` manifests.

## Method & Formula

From `src/dtg/experiments/metrics.py:losses()` and `config/assumptions.yaml` (`thermal_profiles.is1180_200kva_eel2.p_ll_rated_w`):

$$\text{losses\_kwh} = P_{\text{LL,rated}} \sum_t K_t^2 \cdot \Delta t$$

where:
- $P_{\text{LL,rated}} = 1.9067\text{ kW}$ (`1906.7 W`, derived from PSPCL IS 1180 EEL-2 total-loss caps: `670 W` at `0.5 pu` and `2100 W` at `1.0 pu`),
- $K_t = \text{dt\_kva\_pu}$ at 15-minute step $t$ ($\Delta t = 0.25\text{ h}$),
- No-load core loss ($P_{\text{NL}} = 193.3\text{ W}$) is constant while energised and cancels across controllers.
- LV feeder $I^2R$ line losses are excluded here and remain deferred to post-hackathon OpenDSS validation.

## Results on Verified Replay Runs

| Scenario (duration) | Controller | DT Copper Loss (kWh) | Delta vs `no_control` | Peak (kVA) | Max Hot-Spot (°C) |
|---|---|---:|---:|---:|---:|
| `hot_evening` (3 days, 288 steps, no BESS) | `no_control` | 86.233 | — | 257.47 | 101.47 |
| `hot_evening` (3 days, 288 steps, no BESS) | `dt_guardian` | **83.323** | **-2.910 kWh (-3.37%)** | 226.21 | 92.12 |
| `outage_6h_30kwh_busbar` (3 days, 288 steps, 30 kWh BESS) | `no_control` | 56.417 | — | 257.47 | 101.44 |
| `outage_6h_30kwh_busbar` (3 days, 288 steps, 30 kWh BESS) | `battery_only` | 56.608 | +0.192 kWh (+0.34%) | 249.94 | 99.02 |
| `outage_6h_30kwh_busbar` (3 days, 288 steps, 30 kWh BESS) | `dt_guardian` | 56.635 | +0.218 kWh (+0.39%) | 231.17 | 93.77 |
| `demo_hot_day_replay` (1 day, 96 steps, 30 kWh BESS) | `no_control` | 19.696 | — | 207.24 | 93.93 |
| `demo_hot_day_replay` (1 day, 96 steps, 30 kWh BESS) | `dt_guardian` | 20.216 | +0.519 kWh (+2.64%) | 207.24 | 93.93 |

## Engineering Takeaway

1. **Peak flattening reduces $I^2R$ transformer losses when no BESS charging dominates (`hot_evening`):** Shifting evening EV and pump demand into solar/off-peak hours reduces squared loading $\sum K_t^2$, cutting DT copper losses by **3.37%** (`2.91 kWh` saved over 3 days) alongside a **12.1%** peak kVA drop (`257.47 → 226.21 kVA`).
2. **Outage resilience trades minimal copper-loss overhead for critical-bus continuity:** On `outage_6h_30kwh_busbar`, pre-positioning the 30 kWh battery and keeping critical loads online yields essentially flat DT copper losses (`+0.39%` / `+0.22 kWh`) while cutting essential unserved energy by **53.2%** (`121.1 → 56.7 kWh`).
