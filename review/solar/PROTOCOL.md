# Controlled solar test • internal review

Selected before running or inspecting the new experiment on 27 December 2026 at source revision `1a3e314318314340ccc0f1ada46f28f367654251`. This is a single synthetic neighbourhood day with Lucknow weather reanalysis. The archived case descriptions and prior project findings are known. No sealed cases enter this test.

## Question and outcome

Does variable solar give the local scheduling rule a larger advantage over tariff timing on missing pump runtime? Select `re_cloud_ramp` for its afternoon decline on 7 May 2024. Compare `reserve_tariff` (tariff timing plus maximum recharge) with `reserve_flex` (local scheduling with reserve). For each PV input, compute tariff minus local pump shortfall in hours. Subtract the smooth gap from the variable gap. A positive contrast means more hours recovered with variable PV. Report either sign or zero, every cell and the same contrast in a separate all-day grid-on sensitivity. No threshold search, pooling, significance tests or water-delivery inference.

## Eight rule runs

- Primary case uses the imposed 17:30–21:30 IST interruption. Grid-on removes only that interruption. Within each group freeze the original seed 20261207, 96 quarter-hours, ambient weather, synthetic demand, asset constraints, transformer model and rating, initial battery charge, 30 kWh / 15 kW LV battery, 200 kWp PV limit and event schedule. No new import interlock is introduced. Record realised thermal excesses.
- Variable input is the simulator's AC PV potential. Smooth it offline with a centred 17-sample moving average (two hours on each side), zero outside the original daylight support. Normalise the resulting trace to equal daily potential energy, redistributing any clipped excess within the daylight support under the inverter limit. Check non-negativity, support, the energy integral and the maximum ramp. Supply loss disconnects PV in the model. Report connected generation and unused potential separately because equal potential need not yield equal connected energy. Use the identical two PV profiles in the grid-on test. This experimental input is never a forecast.
- Check that every future supply flag is true and current supply is accurate. Restrict each rule's planning inputs to current observations, public clock/tariff information and currently connected requests with their declared deadlines. Remove future weather, demand and PV from the planning horizon. Neither rule needs those predictions. The transformer meter lags by one interval. Record realised pump power rather than counting commands.
- Report critical and EV deficits, truncated EV sessions, extra pumping, peak kVA, hot spot, normal-criterion minutes, end charge, energy price proxy, modelled transformer copper losses, local PV use and flexible energy at 09:00–16:00 separately. Never add the latter two. These runs do not identify a cause of outages, measure emissions or validate field safety.

## Separate scenario reproductions

Retain the original six policies on each of the two unmodified scenarios via `scripts/eval_intermittency.py`. Check future supply flags during the run. Count `fallback_greedy` and `hold_last` decisions separately from `thermal_unverified`, cached decisions and no-supply intervals. Optimiser access to weather and load information in the original simulator makes this distinct from the restricted rule comparison. Compare within each case only. The monsoon case changes the weather date, equipment, initial charge and interruptions.

All new outputs remain separate from archival evidence. Team review of the manifest, methods and eligibility is required before promotion.
