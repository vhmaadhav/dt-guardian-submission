# Solar stress test • internal review

One synthetic day per scenario. Compare within each table only. See the [protocol](PROTOCOL.md), [reading guide](README.md) and [source rows](summary.json).

## Controlled comparison on 7 May

The primary outcome is the difference in pump-hours recovered by local scheduling over tariff timing under variable PV, minus the same difference under smoothed PV.

- **Imposed interruption** gave **+0.00 pump-hours**. Both inputs have 836.30 kWh potential. Connected generation was 825.55 kWh under variable PV and 821.56 kWh under smooth PV.
- **Grid on throughout** gave **+0.00 pump-hours**. Both inputs have 836.30 kWh potential. Connected generation was 836.30 kWh under variable PV and 836.30 kWh under smooth PV.

**Neither rule missed pump runtime in any arm.** No additional pump benefit from solar variability was detectable on this day. Both rules already met the target.

[Compare the local rule under both solar profiles](smoothing.png)

## Controlled runs

| Run | Missing pump h | Critical kWh missed | Peak kVA | Hot spot °C | Over limits min | End charge % | Local PV kWh | 09–16 flex kWh | Copper kWh | Cost proxy ₹ | Fallbacks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| outage / variable / Tariff timing | 0.00 | 7.77 | 222.93 | 72.82 | 0 | 95.00 | 815.20 | 79.79 | 15.33 | 12370.23 | 0 |
| outage / variable / Local schedule | 0.00 | 7.77 | 228.85 | 73.19 | 0 | 95.00 | 825.55 | 138.99 | 15.24 | 12438.33 | 0 |
| outage / smooth / Tariff timing | 0.00 | 7.77 | 222.93 | 72.82 | 0 | 95.00 | 820.02 | 79.79 | 15.07 | 12345.05 | 0 |
| outage / smooth / Local schedule | 0.00 | 7.77 | 228.85 | 73.10 | 0 | 95.00 | 821.56 | 138.99 | 15.02 | 12473.31 | 0 |
| grid_on / variable / Tariff timing | 0.00 | 0.00 | 206.68 | 79.35 | 0 | 95.00 | 825.95 | 79.79 | 19.92 | 16330.07 | 0 |
| grid_on / variable / Local schedule | 0.00 | 0.00 | 205.39 | 79.23 | 0 | 95.00 | 836.30 | 138.99 | 19.95 | 16456.74 | 0 |
| grid_on / smooth / Tariff timing | 0.00 | 0.00 | 206.68 | 79.10 | 0 | 95.00 | 834.76 | 79.79 | 19.61 | 16276.10 | 0 |
| grid_on / smooth / Local schedule | 0.00 | 0.00 | 205.39 | 79.06 | 0 | 95.00 | 836.30 | 138.99 | 19.68 | 16462.94 | 0 |

## re_cloud_ramp

[Aligned 15-minute traces for all six policies](re_cloud_ramp.png)

| Run | Missing pump h | Critical kWh missed | Peak kVA | Hot spot °C | Over limits min | End charge % | Local PV kWh | 09–16 flex kWh | Copper kWh | Cost proxy ₹ | Fallbacks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| No control | 7.00 | 9.19 | 225.75 | 73.52 | 0 | 10.00 | 814.75 | 48.86 | 14.89 | 12013.47 | 0 |
| Battery only | 7.00 | 7.77 | 225.75 | 73.52 | 0 | 10.00 | 814.75 | 48.86 | 14.91 | 12022.19 | 0 |
| Recharge | 7.00 | 7.77 | 239.32 | 75.00 | 0 | 95.00 | 814.75 | 48.86 | 15.40 | 12225.92 | 0 |
| Tariff timing | 0.00 | 7.77 | 222.93 | 72.82 | 0 | 95.00 | 815.20 | 79.79 | 15.33 | 12370.23 | 0 |
| Local schedule | 0.00 | 7.77 | 228.85 | 73.19 | 0 | 95.00 | 825.55 | 138.99 | 15.24 | 12438.33 | 0 |
| Optimiser | 0.00 | 9.19 | 199.78 | 71.99 | 0 | 10.00 | 815.20 | 90.89 | 14.26 | 11934.62 | 0 |

## re_monsoon_low_solar

[Aligned 15-minute traces for all six policies](re_monsoon_low_solar.png)

| Run | Missing pump h | Critical kWh missed | Peak kVA | Hot spot °C | Over limits min | End charge % | Local PV kWh | 09–16 flex kWh | Copper kWh | Cost proxy ₹ | Fallbacks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| No control | 5.00 | 20.60 | 210.14 | 70.94 | 0 | 10.00 | 49.55 | 35.66 | 18.26 | 16049.04 | 0 |
| Battery only | 5.00 | 7.78 | 210.14 | 70.94 | 0 | 10.00 | 49.55 | 35.66 | 18.44 | 16127.55 | 0 |
| Recharge | 5.00 | 0.00 | 223.75 | 74.23 | 0 | 53.96 | 49.55 | 35.66 | 18.87 | 16323.45 | 0 |
| Tariff timing | 0.00 | 0.00 | 209.63 | 71.73 | 0 | 53.96 | 49.55 | 66.58 | 19.30 | 16534.89 | 0 |
| Local schedule | 0.00 | 0.00 | 212.10 | 71.73 | 0 | 53.96 | 49.55 | 125.78 | 19.47 | 16620.93 | 0 |
| Optimiser | 0.00 | 20.60 | 185.31 | 69.41 | 0 | 10.00 | 49.55 | 70.28 | 18.42 | 16136.51 | 0 |
