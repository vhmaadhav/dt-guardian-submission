# DT Guardian

**Which pump can run this quarter-hour, how much battery should stay in reserve for the clinic, and when should the operator call the utility?**

DT Guardian is an offline decision aid for one neighbourhood distribution transformer (DT). Every 15 minutes it ranks shared pumps and EV charging by deadline and by the transformer's thermal headroom, keeps a battery reserve for a clinic and telecom tower, and gives the operator a reason and a veto.

Prototype Round entry for the Schneider Electric Yuva Yodha Energy Tech Hackathon, Challenge 3: Grid Reliability & Renewable Intermittency. By **Maadhav V H** (lead), **Sachin A S**, **Nakul T** and **Nishanth R S**.

[**Live demo**](https://sachin0496as-dt-guardian.static.hf.space/) · [Offline demo](review/demo/index.html) · [Reviewer guide](review/README.md) · [Every claim and its source](review/claims.csv)

![DT Guardian demo: a neighbourhood behind one 200 kVA transformer, with three schedules compared](docs/images/demo.png)

> **This is a software simulation.** Weather is real Lucknow reanalysis. Loads, outages, equipment and prices are synthetic or assumed. Nothing here has been installed at a site or connected to a utility.

## Try it in two minutes

Download the repository and open `review/demo/index.html` in a browser. It needs no server, account or network. Then:

1. Press **Replay** and choose **Why** at day 1, 10:00, to see why four pumps can keep running.
2. Jump to day 3, 15:30. Supply returns for just 15 minutes and the meter still reads zero.
3. Open **Results** and compare the catch-up timers, which are the hardest baseline to beat.

## What we found

Means over 12 matched three-day simulations with clustered outages. Every schedule has the same 30 kWh battery, and none knows about future cuts.

| Schedule | Missed pump-hours | Unmet EV charging (kWh) | Peak load (kVA) | Critical shortfall (kWh) |
|---|---:|---:|---:|---:|
| Simple recharge | 13.67 | 2.76 | 241.21 | 47.80 |
| Recharge + tariff timing | 19.17 | 32.29 | 222.63 | 47.80 |
| **DT Guardian** | **0.00** | **1.59** | 229.84 | 47.80 |
| Catch-up timer, no charger control | 0.00 | 2.76 | 232.16 | 47.80 |

*Missed pump-hours* are hours short of each pump's daily running target. *Critical shortfall* is clinic and telecom demand left without power. The code calls these schedules `reserve_only`, `reserve_tariff`, `reserve_flex` and `counter_no_ev_control`.

- **Where it helps.** Against simple recharge it recovered 13.67 pump-hours and cut the peak by 11.38 kVA.
- **Where the gain is small.** A plain timer that resumes after cuts also met every pump target. Against that timer DT Guardian cut the peak by 2.32 kVA and unmet charging by 1.16 kWh, and the modelled energy cost rose by ₹48.05.
- **Where it makes no difference.** The battery reserve rule, not the scheduling, protects the clinic, so critical shortfall tied. In a one-day controlled test, variable solar gave no extra pump benefit over smooth solar.
- **Where it fails.** It missed 13 of 480 eligible EV targets, ten of them in cases with no warning. In six of twelve hotter cases, the modelled hot spot still passed 120 °C.

A separate [water study](docs/p0-service-review.md) of 5,824 simulated collections per rule found that sensing the tank level cut misses from 540 to 69. Adding a transformer meter saved one more, and failed our preset test.

**Why the headline is not our earlier optimiser.** Given outage times 24 hours ahead, it left 56.7 kWh of critical demand unserved over three simulated days with 18 hours of cuts. No control and tariff timing each left 121.1 kWh, and a peak-shaving battery left 86.5 kWh. Simple recharge, with no notice of cuts, then [matched the optimiser in all 40 archived draws](results/reserve/summary.md).

## How it works

![Power, data, operator and funding flows for one 15-minute decision](docs/images/architecture.png)

| Part | Code | Notes |
|---|---|---|
| Local scheduling rule | [`src/dtg/dispatch/reserve.py`](src/dtg/dispatch/reserve.py) | No solver or forecast. This is "DT Guardian" in the table above |
| Rolling optimiser and baselines | [`src/dtg/dispatch/`](src/dtg/dispatch/) | Earlier HiGHS controller, called `dt_guardian` in the code and older tables |
| Transformer thermal model | [`src/dtg/thermal/`](src/dtg/thermal/) | IS 2026-7 / IEC 60076-7. [Method](docs/thermal-method.md) |
| Load forecaster | [`src/dtg/forecasting/`](src/dtg/forecasting/) | Quantile LightGBM with conformal bounds. [Validation](docs/validation/forecast.md) |
| Simulator | [`src/dtg/simulator/`](src/dtg/simulator/) | Homes, solar, pumps, chargers, battery, outages and faults |
| Proposed utility interface | [`src/dtg/interface/`](src/dtg/interface/) | Message formats only. [Details](docs/interfaces.md) |

## Check the evidence

This needs Python 3.12 and nothing else. It recomputes the reported results from the stored tables and rebuilds the demo pages byte for byte.

```sh
python3.12 -I -S scripts/check_review.py
```

To run the code (Linux or macOS):

```sh
make install                      # virtual environment and dependencies
make verify                       # evidence, cost and solar checks
make test                         # fast test suite, about two minutes
make sim SCENARIO=reserve_flex    # simulate one scenario
make deck                         # slides as PDF; needs Chrome or Chromium, and Poppler
```

## Cost and next step

The prototype cost ₹0 in direct spending, excluding student time and existing AI subscriptions. For one site, our partial central estimates are ₹40,000 for four pump controls, or ₹420,000 including retrofits for 20 existing chargers. A 30 kWh battery would add ₹580,375. None of these is a supplier quote, and [the savings do not yet cover the cost](review/economics/README.md).

We propose an eight-week, read-only trial at one transformer, with the operator's existing timer in charge throughout.

## Repository

| Folder | Contents |
|---|---|
| [`review/`](review/) | Start here: demo, reviewer guide, claims register, slides and the studies behind them |
| [`src/dtg/`](src/dtg/) | Simulator, controllers, thermal model, forecaster and interfaces |
| [`results/`](results/) | Stored result tables with manifests |
| [`docs/`](docs/README.md) | Methods, assumptions, safety, economics and provenance |
| [`tests/`](tests/) | Test suite |
| [`scenarios/`](scenarios/), [`config/`](config/), [`data/`](data/) | Simulation inputs |
| [`scripts/`](scripts/README.md) | Evidence checks, report builders and calibration |

The slides and the packaged offline demo are attached to the [latest release](../../releases/latest).

## Credits and AI use

Claude Code and Codex assisted with code, analysis, writing and graphics. The [provenance log](docs/PROVENANCE.md) records this file by file, along with every dataset and library.

Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0), generated using Copernicus Climate Change Service information. Load and outage calibration uses Prayas (Energy Group) eMARC and ESMI data. Code and documentation are under the [MIT licence](LICENSE). No endorsement by Schneider Electric or any utility is implied.
