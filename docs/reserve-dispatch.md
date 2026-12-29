# Reserve dispatch when the next interruption is unknown

[Simulation results](../results/reserve/summary.md) · [Individual runs](../results/reserve/samples.csv) · [Paired differences](../results/reserve/paired.csv) · [Archived draws](../results/reserve/replay.csv)

The battery can protect the clinic and telecom loads without knowing the next outage.
The harder decision is when to run the pumps and chargers. A vehicle left waiting for
cheap electricity may be disconnected by an outage before its driver returns.

## What changed

`reserve_flex` is an opt-in, solver-free policy in the [controller registry](../src/dtg/dispatch/registry.py).
Use `make sim SCENARIO=reserve_flex` to try a three-day legacy transformer with two
interruptions per day separated by half an hour. The [example](../scenarios/reserve_flex.yaml)
is separate from the evaluation set. Existing scenarios retain their selected controllers.

At each supplied 15-minute step, the [local policy](../src/dtg/dispatch/reserve.py) does the following.

1. It uses the current thermal state and ambient temperature to recompute the load the transformer
   could hold for the configured interval, normally one hour. On heat-alert steps the configured
   margin reduces that limit. The estimate of other demand uses the previous meter reading less
   the previous dispatch in apparent power.
2. It charges the battery up to the available margin and the battery's power and energy limits.
   It never spends outage reserve on grid-connected peak shaving. During supply loss the simulated
   plant automatically serves the critical bus.
3. For every connected, consenting, directly controlled charger and pump, it computes the energy
   that cannot fit into the remaining parking or operating window after this step. That work has
   first claim on the remaining margin. Least slack goes first. Shortages trigger an escalation.
4. Optional pumping starts in the solar tariff window and can continue afterward. Optional charging
   uses available slots, including extra daytime parking. Normally the policy aims to stay below
   nameplate load. For one day after an observed interruption it uses available thermal margin
   to serve requests earlier. This one-day choice is a heuristic. The policy never curtails AC.

The original optimizer also gets two fallback fixes. The first fallback accounts for EVs that
restart after deferral, including partially charged vehicles and lost links. The second fallback
limits a pump to its scheduled draw, authorized hours and remaining daily service. These changes
do not retrospectively modify the archived scores or identify the cause of a historical breach.

## What the comparisons establish

- **Reliability.** In the six-hour stress case the original controller, the new policy and a
  battery kept at maximum reserve all leave about 56.67 kWh unserved. Charging whenever supply
  is available also matches the archived optimizer on all 40 original draws. Those draws share
  the same interruption schedule. A lower shortfall than the peak-shaving battery alone cannot
  establish that an optimizer or a forecast was necessary.
- **Flexible service.** In the twelve clustered-outage worlds, the new policy reduced mean unmet
  EV energy by 30.69 kWh and mean pump shortfall by 19.17 pump-hours per three-day world compared
  with tariff scheduling plus maximum reserve. Its mean peak was 7.20 kVA higher. Both policies
  achieved the same minimum critical shortfall. The [paired table](../results/reserve/paired.csv)
  includes the other comparators, intervals and worst cases.
- **Thermal stress.** The original [archived legacy row](../results/headline.csv) peaked at
  120.81 °C. The new policy measured 114.74 °C with all 40 fully observed EV sessions and all pump
  hours served. The archived run used quantile forecasting and different information, so use the
  new paired grid for controlled comparisons. Against tariff scheduling on the twelve new legacy
  cases, the local policy reduced peak kVA in all twelve but missed more EV energy in five.
  Six cases still exceeded 120 °C. Even eliminating all EV and pump demand leaves five over
  the limit. The sixth, `legacy_11`, remains unresolved at 120.04 °C.
- **Failure modes.** No world had a local-policy pump shortfall. A failed link let a pump resume
  its default schedule, adding one pump-hour in the communications stress case. Thermal safety can
  still fail during a sudden load ramp, after restoration, on stale meter data or in reverse flow.
  The policy uses approximate scalar subtraction and does not enforce a voltage or ageing budget.

## Paired design and checks

The [study](../src/dtg/experiments/reserve_study.py) compares four policies. The original
`battery_only` peak shaver, `reserve_only` maximum recharge, a combination of `tariff_dr` and
`reserve_only` called `reserve_tariff`, and `reserve_flex` share the same realized world.
A fingerprint covers demand, reactive power, equipment, available supply, weather, PV, meter
faults, link losses and configuration. Each policy starts with a fresh plant. The original MILP
is outside this comparison because it reads scripted future loads and supply in its native run.

The study replaces future supply with uninterrupted service, hides future PV and forecasting data
behind current observations, and removes EVs until connection. Published tariff hours remain known.
A connected driver declares the energy request and parking windows, including the evening return
for a vehicle that visits at midday. The simulation supplies thermal state directly even with a noisy
meter. These are modeling assumptions. The masking function constrains policy inputs, while the
audit uses the original unmasked plant inputs. The tested policies run in-process, with no isolation
from simulator internals.

Eight named scenarios include a heat alert, high PV, overload, missing or noisy readings, and link
loss. The meter and link cases use contiguous hot days so overnight sessions have observed departures.
A separate seed stream (`20261219`) produces twelve worlds each for the following four families.

| Family | Inputs |
|---|---|
| Legacy | No battery or outage, hottest three contiguous days, hotter asset profile |
| Sampled | Scaled urban or rural outage model, including draws with no interruption |
| Long | One 4–8 hour interruption each day |
| Clustered | Two 2–4 hour interruptions each day with a 15–60 minute recharge gap |

All four families vary synthetic loads. The three outage families use a 30 kWh, 15 kW battery,
vary the initial state of charge, and sample a three-day block of Lucknow weather from April to June
2024 or 2025. Forced events start on quarter-hour boundaries between midnight and 15:00 local time.
These are stress designs, not a frequency estimate. The [world definitions](../results/reserve/worlds.json)
record each draw. The intervals resample whole paired worlds within a family, never individual
15-minute readings. They are descriptive, with no claim of population-level significance.

The [trace audit](../src/dtg/experiments/trace_audit.py) checks action permissions and availability,
independently reconstructs EV and pump delivery, recomputes grid P/Q and battery energy, and replays
the thermal equations using a closed-form response for each Euler substep. The tests deliberately
change commands, readings, scores and checksums to verify rejection. Replaying an equation can catch
implementation errors. It cannot validate the model against real equipment.

The [battery bound](../src/dtg/experiments/reserve_bound.py) follows from the monotonicity of stored
deliverable energy. Charging to the maximum feasible state in each grid interval leaves at least
as much deliverable energy as any other action. With automatic islanding, both the energy served
and the energy remaining after an outage step increase or stay constant as starting energy rises.
The bound assumes no other restriction on recharge. It includes initial charge, efficiency losses,
power limits, partial outages and short recharge gaps. A tie tolerance of 0.0000001 kWh handles
floating-point arithmetic.

The [thermal bound](../src/dtg/experiments/reserve_report.py) is restricted to contiguous,
grid-supplied, import-only cases with no battery. The legacy model has `k21 = 1`, so the subtractive
winding response vanishes. With the same initial state, nonnegative fixed P and Q and monotone
oil and winding responses, adding pump or EV consumption can only increase temperature. The bound
drops every pump and EV requirement. It says nothing about what other interventions could achieve.

Completion excludes sessions that cross the simulation boundary. The exported scores include
their requested and delivered energy. Final battery charge and delivered work differ across
policies, so a smaller gross energy bill need not mean a saving at equal service. Energy consumed
during solar tariff hours and PV self-consumption are reported separately.

## Reproduce

Use Python 3.12 and the project dependencies. The [study manifest](../results/reserve/manifest.json)
and [replay manifest](../results/reserve/replay_manifest.json) record clean source revisions and
software versions. These commands write a fresh copy outside the archived results. Use a clean
checkout and run from the repository root.

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python -m dtg.experiments.reserve_study --workers 3 --out outputs/reserve
python -m dtg.experiments.reserve_replay --workers 1 --out outputs/reserve
python -m dtg.experiments.reserve_study --verify --out outputs/reserve
python -m dtg.experiments.reserve_report --out outputs/reserve
for file in worlds.json samples.csv paired.csv replay.csv summary.md
do
    cmp "outputs/reserve/$file" "results/reserve/$file" || exit 1
done
```

For a quick verification of the archived tables, run `python -m dtg.experiments.reserve_study --verify`
and `python -m pytest -q tests/experiments/test_reserve_report.py`. All loads, simulated faults
and customer behavior are synthetic. The [data provenance](PROVENANCE.md) covers weather and calibration.

## Single-core timing

The [timing record](../results/reserve/timing.json) covers one native run per controller on the
same 96-step synthetic day, including 16 outage intervals. Median planning CPU time was 2.15 ms
for `reserve_flex` and 279.02 ms for `dt_guardian`. Both left 7.75 kWh of critical demand unserved.
Peak loads were 212.89 and 207.24 kVA respectively. The optimizer had advance supply information.
No EV departure was fully observed. These measurements include step preparation and planning,
exclude plant actuation, and describe one Linux VM. They cannot establish hardware performance
or equivalent service. To repeat on Linux, choose an available CPU in place of 3 and run
`taskset -c 3 python -m dtg.experiments.reserve_timing --out outputs/reserve/timing.json`.
