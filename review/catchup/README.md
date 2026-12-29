# Does this site need charger control?

A pump counter alone met the runtime target in **every** clustered case. For a water-only site, try the inexpensive counter first. At a mixed site, test whether controlling chargers actually reduces missed departures or binding transformer peaks enough to pay for the extra equipment. A peak below another policy's peak can still exceed the 200 kVA rating.

## Same 12 three-day simulations, 15-minute steps

The two counters let each pump run from 05:00 until it accumulates four powered hours or reaches 22:00. They keep the same battery rule. One keeps the tariff charger schedule. The other removes all charger commands so the yard charges as it would under simple recharge. All future cuts are hidden. Every row is a mean per case.

| Control | Missed pump-hours | Unmet EV kWh | Completed EV requests | Peak kVA | Energy proxy ₹ |
|---|---:|---:|---:|---:|---:|
| Fixed tariff window | 19.17 | 32.29 | 51.46% | 222.63 | 51,073.38 |
| Counter with tariff EV | 0 | 32.29 | 51.46% | 222.63 | 51,534.34 |
| Counter with default EV | 0 | 2.76 | 94.58% | 232.16 | 51,993.89 |
| Local scheduling | 0 | 1.59 | 97.29% | 229.84 | 52,041.94 |

* With default chargers the counter missed 26 of 480 eligible EV targets. Local scheduling missed 13. Compared with this counter, local scheduling reduced peak by 2.32 kVA on average (eight wins, four ties) and unmet charging by 1.16 kWh (four wins, eight ties). The energy proxy rose ₹48.05 on average, higher in 11 cases. The comparison cannot isolate the value of the meter from the change in charging schedule.
* With tariff chargers the counter held peak 7.20 kVA below local scheduling, but left 30.69 kWh more unmet charging. A lower tariff proxy partly reflects delivering less service.
* All four arms ended at 28.50 kWh and left 47.80 kWh of critical demand unmet on average. All used 339.91 kWh of PV locally. Zero extra pump runtime, zero minutes above the combined thermal criterion. Peaks with default chargers exceeded nameplate in 12/12 cases versus 11/12 with local scheduling. The model does not certify safety. Each arm scored 40 complete EV sessions per case and excluded 20 partial sessions. Pump runtime is a proxy, with no verified flow or time of collection.

## Audit

The [first protocol](PROTOCOL.md) and [extension](EXTENSION.md) follow the original archive review. These exploratory comparisons reuse known worlds. They are not holdout estimates. Same-host input fingerprints match across all four arms. Trace audits ran inside the simulator. All numeric metrics from the two rerun archive arms agree within 1e-7. Platform-specific input hashes differ from the historical Linux archive, as explained in [the reconstruction note](../reserve/EVIDENCE.md). Windows Python 3.12.10, NumPy 2.5.4 and pandas 3.0.6. File hashes use LF line endings.

Run `python -S scripts/review_catchup.py` then `python -S scripts/review_unmanaged.py` from the repository root with Python 3.12. They verify the two stored CSVs without dependencies. To recompute all 48 cells in a separate engineering checkout with the simulator installed, use those commands in that order without `-S`, adding `--write` to each. The second needs the completed first table and manifest.
