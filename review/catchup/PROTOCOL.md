# Can a run-time counter do the same job?

27 December 2026. Exploratory follow-up prompted by critical review of the existing results. The review of the outage calendar already suggests sufficient hours. Protocol written before running this additional arm. No sealed data or independent holdout.

Use all 12 clustered worlds from results/reserve/worlds.json. Repeat reserve_tariff and reserve_flex and compare every numeric score to the archive within 1e-7 absolute. On the same host run a third arm exactly as reserve_tariff, changing only the pump stop time from 10:00 to 22:00, still subject to the physical window. Each pump runs from 05:00 when powered until its actual daily counter reaches four hours. Preserve tariff EV logic, maximum recharge and the same hidden future information. Require identical within-world input fingerprints across arms.

Primary test is whether this simple timer matches local scheduling on missed pump-hours. Secondary comparisons include unmet EV energy, peak, thermal exceedance, critical energy shortfall, end charge, pumping excess, truncated EV sessions, PV use and energy charge. Means per three-day world. No tuning after seeing results. No inference about water volume or field safety.
