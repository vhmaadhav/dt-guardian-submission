# What changed when solar fell?

**Internal review only.** These are 15-minute simulations with synthetic demand, equipment and interruptions. The [results tables](results.md) follow the [preselected protocol](PROTOCOL.md). Weather data by [Open-Meteo](https://open-meteo.com/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The simulator interpolates Lucknow ERA5 inputs and models PV output.

On 7 May 2024, from 15:00 to 16:00 IST, served demand under the local rule barely changed, from 121.59 to 121.34 kW. PV fell from 63.01 to 15.21 kW and net grid draw rose from 58.58 to 106.13 kW. Loading reached 121.60 kVA, below the transformer’s 200 kVA rating. The separate outage starting at 17:30 was imposed. See [traces](traces.json), `re_cloud_ramp`, `reserve_flex`, indices 60 and 64.

## Findings and limits

- Both local and tariff schedules met every pump target in all eight controlled runs. Varying solar produced **zero additional pump-hours recovered**, with or without the imposed outage. This one case has no room to improve on that measure. It cannot rule out benefits elsewhere.
- Both profiles had 836.30 kWh of potential solar. Smoothing reduced the largest 15-minute change from 12.19 to 8.39 kW. Disconnection left 10.75 kWh unavailable with variable solar and 14.75 kWh with smooth solar. With uninterrupted supply both generated 836.30 kWh. The local rule used 10.35 kWh more PV on site than tariff timing with variable solar and 1.54 kWh more with smooth solar. That secondary difference measures local PV use only.
- With variable solar and the imposed cut, tariff timing and the local rule each left 7.77 kWh of critical demand unserved and ended at 95% charge. Local scheduling raised peak loading by 5.92 kVA and the price proxy by ₹68.10. It lowered modelled transformer copper loss by 0.10 kWh. Differences use unrounded rows.
- On each original day, tariff timing and local scheduling both recovered all missed pump runtime relative to simple recharge, 7 hours on 7 May and 5 on 29 June. The three recharge policies tied on critical shortfall within each case. The optimiser had a lower peak, more critical shortfall and lower closing charge on both days. Changing PV capacity, topology, initial charge and interruptions prevents attributing between-day differences to weather.
- All 20 vehicle sessions in each one-day run extended past the horizon. The EV completion and unmet energy fields are unscored. No pump overrun or normal-criterion excess occurred, although some peaks exceeded nameplate. The model tests 120 °C hot spot, 105 °C top oil and 1.5 times rated current. These simulation thresholds cannot certify safety or water delivery.

## How to read the evidence

[summary.json](summary.json) has unrounded `paired` and `original` rows. Recharge is `reserve_only`. Tariff timing adds `tariff_dr` to the same recharge rule. Local scheduling is `reserve_flex`. The separate optimiser is `dt_guardian`.

All 1,152 original and 768 controlled steps passed the current-supply and future-mask checks. The original optimiser has access to future PV, a simulated ambient forecast and same-day load information during cold start. In the controlled runs, both rules receive only current measurements and public tariffs. A connected EV request includes its declared parking windows and deadline. This assumes the driver supplies those terms. Hidden requests and future observations are removed. The restricted variable replay matched the original rule traces. No decision used `fallback_greedy` or `hold_last`. A baseline’s generic `optimal` label conveys no solver guarantee.

Timestamps mark interval starts. `demand_kw` is served load before storage or PV. Subtract battery power (positive on discharge) and connected PV to get `net_kw`, signed transformer real power. `loading_kva` includes reactive power. `soc` is the end-of-interval fraction. `pump_kw` sums realised pump power. Potential PV is available separately. Copper losses exclude no-load and feeder losses. Price estimates use a tariff proxy and differ with delivered service and end charge.

PV self-consumption subtracts export from simulated generation. Flexible demand from 09:00 to 16:00 IST is a separate clock-window metric. The unmodified [raw CSV](raw/intermittency.csv) and raw Markdown preserve the legacy sum `renewable_aligned_kwh` for provenance only. It can count energy twice. Exclude it from claims and emissions estimates.

## Reproduction

From the project root with the project’s Python 3.12 dependencies, check the stored evidence without Git, external calls or a fresh solve.

```sh
PYTHONPATH=src .venv/bin/python scripts/review_solar.py --verify
```

To regenerate in a separate Git checkout, run the following commands in order. They replace the review copy. The first invokes the original evaluator with a passive trace recorder.

```sh
PYTHONPATH=src .venv/bin/python scripts/review_solar.py --original --out outputs/intermittency_review
PYTHONPATH=src .venv/bin/python scripts/review_solar.py --paired
PYTHONPATH=src .venv/bin/python scripts/review_solar.py --assemble --out outputs/intermittency_review
```

The [manifest](manifest.json) binds input, code, raw and derived files. The [original Windows manifest](raw/manifest.json) names temporary Git snapshot `ddc7573`. Its source was the archive of `1a3e314318314340ccc0f1ada46f28f367654251` with only the line-ending fix to `scripts/eval_intermittency.py` from `b243785` and [the original recorder](raw/capture-v1.py.txt) as `scripts/review_solar.py`. The fix writes LF consistently for checksum verification. Rebuilding does not require the temporary Git object. Raw timing and platform metadata may change. The paired snapshot records the working tree and its script digest. No sealed evaluation entered this study.
