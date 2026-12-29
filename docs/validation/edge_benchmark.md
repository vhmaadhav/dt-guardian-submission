# Single-Core Edge Runtime Benchmark

> **SYNTHETIC scenario benchmark (`scenarios/demo_hot_day_replay.yaml`), single-core pinned x86_64 host measurement — NOT physical Raspberry Pi / ARM edge hardware.**

Measures closed-loop per-step control execution (`begin_step` + `plan_with`: thermal headroom, forecast query, rolling 96-step HiGHS MILP / fail-safe cascade) across one 24-hour day (96 x 15-minute control intervals, 900 s step budget).

## Environment

- **Host CPU:** `AMD Ryzen AI 7 350 w/ Radeon 860M` (x86_64)
- **CPU affinity / threads:** `1` core(s) visible (`OMP_NUM_THREADS=1`)
- **Python / controller:** `3.12.15` / `dt_guardian`
- **Scenario / steps:** `scenarios/demo_hot_day_replay.yaml` (`96` steps)

## Measured Runtime & Memory

| Metric | Measured value | Notes |
|---|---:|---|
| Total 24 h closed-loop runtime | **52.43 s** | Includes plant + thermal updates |
| Per-step control latency (min) | **0.004 s** | `begin_step + plan_with` |
| Per-step control latency (median / p50) | **0.583 s** | `<< 900 s` interval |
| Per-step control latency (p95) | **0.908 s** | `<< 900 s` interval |
| Per-step control latency (max) | **0.997 s** | **902.7x** margin under 900 s |
| Peak process RSS memory | **361.2 MB** | Fits in 512 MB–1 GB gateway RAM |
| Essential EENS (verification) | **7.75 kWh** | Matches `build_immersive_runs.py` (`7.75 kWh`) |

## Solver Status Breakdown

| Solver status | Steps | Share |
|---|---:|---:|
| `no_supply` | 16 | 16.7% |
| `optimal` | 80 | 83.3% |

## Scope & Hardware Caveat

- This benchmark runs on a single pinned x86_64 CPU core rather than physical ARM Cortex-A edge hardware; ARM single-core throughput is typically slower and remains to be measured on target gateway hardware in Gate 0/1 field validation.
- Even allowing a conservative 5x–10x slowdown on an industrial ARM SoC, the measured worst-case step (`0.997 s`) remains well inside the 900 s (15-minute) control step, with deterministic greedy and `hold_last` fallbacks guarding against any solver overrun.
