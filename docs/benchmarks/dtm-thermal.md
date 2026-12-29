# Oil temperature of a real transformer, with measured ambient

**Status: holdout opened once on 2026-12-22. A passed, B passed (small effect), C failed.** Rules were committed at
`47dfcc2` before the run.

What may be said: *"Fitted to one real transformer, our oil-temperature model predicted the next 24 hours with an average
error of 0.9 °C over about three months it had never seen, given the measured load and outdoor temperature. It beat
every method we compared it with."* Say with it that the unit was lightly loaded and the hot spot was not tested.

What may not be said: that the model is validated for transformers in general, for overload, for hot-spot temperature or
ageing, or that its physical parameters are confirmed.

Follow-up to [`ett-thermal.md`](ett-thermal.md), where the top-oil model was not supported and the data had no ambient
temperature. This dataset has one.

## Data

Kaggle `sreshta140/ai-transformer-monitoring`, "Distributed Transformer Monitoring": one transformer, IoT readings about
every 15 minutes, 25 Jun 2019 to 14 Apr 2020. Used: phase voltages and currents, oil (OTI) and ambient (ATI)
temperature indicators. The publisher gives no nameplate, site or sensor accuracy. Licence field: "copyright-authors",
so only summary numbers are published here and no row is committed.

- The winding indicator (WTI) reads zero in all the data looked at. **The hot-spot estimate cannot be checked.**
- Oil readings jump to about 248 °C at times, and long gaps lose about 1100 hours of the training part.
- Temperatures are whole degrees.
- Cleaning, fixed on the unsealed part: keep oil 5 to 100 °C and ambient 5 to 50 °C, drop readings more than 8 K from
  the median of their neighbours, drop load when a phase voltage is below 100 V, fill gaps of up to 45 minutes. A gap
  fill can use a reading up to 45 minutes after an origin.

## Task

From one oil reading, predict the next 24 h of oil temperature, starting every 6 h. **Measured** load and ambient over
those 24 h are given to every method, so this tests the thermal model and not the load or weather forecast.

## Development (first 70 % of the calendar, months predicted from earlier months only)

`scripts/dtm_develop.py`, commit `088fe67`, 247 forecasts, September to December 2019:

| Method | MAE (°C) |
|---|---:|
| Boosted trees (also sees start temperature and lead time) | 1.48 |
| Regression on ambient, load, load², time of day | 1.64 |
| **Physics + sensor offset (chosen)** | **1.66** |
| Regression on ambient, load, load² | 1.68 |
| Physics + sun, free rated rise | 1.70 |
| Physics + sun + offset | 1.70 |
| Same time yesterday | 1.75 |
| Physics, no correction | 3.37 |
| Physics + sun | 3.38 |
| Start temperature held | 4.20 |

Five physics versions were compared and the best one was chosen. A sunlight term did not help. The chosen version is
the IEC 60076-7 top-oil equation with exponent 0.8, loss ratio and 35 K rated rise from the project's profile, and three
fitted numbers: effective rating, time constant, and a constant offset between the two temperature sensors.

**Known before opening the holdout:** the fitted time constant is 15 to 25 minutes. Oil in a distribution transformer
is expected to take hours (180 minutes in the standard's table). The fit follows ambient too quickly to be the
textbook mechanism.

## Rules, committed before the holdout is opened

Holdout: the last 30 % of the calendar span, from 16 Jan 2020. The chosen version is fitted once on everything before
it and scored once. Differences are averaged per day and resampled by day (10 000 draws, seed 0, 95 % interval).

- **A. "Predicts a real transformer's oil temperature 24 h ahead."** All of: at least 100 forecasts; MAE at most
  2.0 °C; and lower MAE than each of start held, same time yesterday, and both regressions, with the interval of the
  difference below zero every time.
- **B. "Load heating is visible."** Lower MAE than the same model refitted with the load removed, interval below zero.
- **C. "The physical values are right."** Converged, nothing at a bound, and a time constant of 90 to 300 minutes.

Boosted trees are reported but are not part of a rule. Each claim stands or falls alone. Whatever happens, the holdout is
spent: a later version needs new data.

## Holdout result

184 forecasts over 54 days, 19 Jan to 13 Apr 2020. `docs/validation/dtm-holdout-47dfcc2/holdout.json`.

| Method | MAE (°C) | Ours minus this [95 % interval] |
|---|---:|---|
| **Our physics + sensor offset** | 0.91 |  |
| Same model, load removed | 0.97 | -0.06 [-0.08, -0.03] |
| Boosted trees | 1.29 | -0.38 [-0.48, -0.28] |
| Regression on ambient, load, load² | 1.47 | -0.55 [-0.65, -0.45] |
| Same time yesterday | 1.49 | -0.57 [-0.80, -0.39] |
| Regression + time of day | 1.60 | -0.68 [-0.81, -0.55] |
| Start temperature held | 5.46 | -4.54 [-4.86, -4.25] |

Ours: RMSE 1.30 °C, bias +0.12 °C, 95 % of errors within 2.8 °C.

- **A passed.** The error is below 2 °C and lower than all four simple methods. It is also lower than boosted trees,
  which was not part of the rule.
- **B passed, but the effect is small.** Removing the load raises the error from 0.91 to 0.97 °C, about 6 %. Most of the
  skill comes from following the outdoor temperature.
- **C failed.** The fitted time constant is 29 minutes, outside 90 to 300. The oil sensor may sit near the tank
  wall, or the ambient sensor may be warmed by the tank. The data cannot tell which.

## Limits

- One transformer, with its three parameters fitted to that transformer. A new unit needs its own readings first.
- The load in the holdout is 17 to 99 kVA, against a fitted effective rating of 461 kVA. **It was never stressed**, and
  the project's claims are about stressed transformers.
- Hot spot and ageing are untested: the winding sensor is dead.
- Load and ambient were measured, not forecast. Real use adds the error of both forecasts.
- The simulator still uses the standard's textbook parameters. Nothing in the committed results changes.
- The holdout is spent. A later version needs new data.
