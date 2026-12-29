# Prayas ESMI outage data — source, detection, fits and scaling

Issue #95. This note records the provenance and processing of the measured minute-wise voltage data
that calibrates the synthetic outage generator. The simulator stays **synthetic**: these data fit and
check it, they are not replayed into a run.

**What this is not.** ESMI is a volunteer voltage-monitoring network, not a DISCOM outage log. A 0 V
reading at one monitored plug point is a proxy for the supply seen by that consumer; it is not a
feeder or transformer outage record, and one site says nothing about the other households on the DT.

## Dataset and licence

- **Dataset**: Prayas (Energy Group), *Electricity Supply Monitoring Initiative (ESMI)* minute-wise
  voltage data, Harvard Dataverse, V2 (2021).
- **DOI / URL**: https://doi.org/10.7910/DVN/CLLZZM
  (dataset page: https://dataverse.harvard.edu/dataset.xhtml?persistentId=doi:10.7910/DVN/CLLZZM).
- **Licence**: **CC0 1.0 Universal** (public domain dedication),
  http://creativecommons.org/publicdomain/zero/1.0/. Recorded in the Dataverse metadata as
  `license.name = "CC0 1.0"`, `rightsIdentifier = "CC0-1.0"`; there is no terms-of-use field.
- **Required attribution / citation string** (as returned by Dataverse):

  > Prayas (Energy Group), Electricity Supply Monitoring Initiative (ESMI) minute-wise voltage data,
  > https://doi.org/10.7910/DVN/CLLZZM, Harvard Dataverse, V2 (2021).

  CC0 does not legally require attribution; we cite the dataset anyway, as good practice. The "About
  the initiative" PDF asks users to acknowledge the source and to share publications; this note and
  the repository do both.
- **Access**: 2026-10-22, through the Dataverse API. The **ESMI guestbook (id 251)** requires a name,
  e-mail, institution, position and an answer to custom **question 182** ("Brief dscription of the
  intended use of the downloaded data"). `scripts/fetch_esmi.py` submits exactly one response per
  file and follows the signed download URL. The response was submitted by Sachin A S on behalf of the
  DT Guardian project, with the intended use "non-commercial research validation … derive aggregate
  outage start-hour and duration statistics … only aggregate statistics committed; no site-level
  records redistributed". Nothing in the guestbook is stored in this repository.
- **Identity is not committed.** The repository is intended to go public, so the guestbook name and
  e-mail were removed from the script. Read them from the environment instead: `DTG_GUESTBOOK_NAME`
  is required and `DTG_GUESTBOOK_EMAIL` is optional (Dataverse accepts an empty e-mail);
  `DTG_GUESTBOOK_INSTITUTION` and `DTG_GUESTBOOK_POSITION` default to the project values. Without
  `DTG_GUESTBOOK_NAME` the script stops with a clear message and makes no request. The custom-question
  answer (the "why" text) stays in the script: it is the project's declaration, not personal data.
  An untracked `.env` in the repo root is a convenient place to keep the values (see
  `.env.example`).
- **Served-file checksums differ from the Dataverse metadata.** All three files match the dataset
  metadata size exactly, but the object served by the API has a different md5 (recorded in the
  committed fit as `md5_served`). The metadata checksum appears to be stale; the script warns and
  records the served hash instead of failing. Values: location file 80c4d155… vs metadata f3e785dd…,
  2014 c8db566f… vs 2e78dafc…, 2015 2a66ecae… vs f75a2dbb….

## Files and window

`scripts/fetch_esmi.py` uses two years: **2014-10-22 to 2015-12-31**, 190 sites.

| Dataverse file | id | Size | Use here |
|---|---|---|---|
| `ESMI location information.tab` | 3360848 | 57 KB | Site, district, state, category (class). |
| `ESMI minute-wise voltage data 2014.tab` | 3360846 | 15 MB | 2014-10-22 to 2014-12-31, 62 sites. |
| `ESMI minute-wise voltage data 2015.tab` | 3360855 | 205 MB | Calendar 2015, 190 sites. |
| 2016 Jan-Jun / Jul-Dec, 2017 Jan-Apr / May-Aug / Sep-Dec, 2018 Jan-May / Jun-Aug / Sep-Dec | 3360857, 3360856, 3360888, 3362275, 3362278, 3362468, 3362279, 3362276 | 142-236 MB each | **Not downloaded.** The 2014+2015 files give the per-class sample; the issue's cited 2016-19 UP figures are recorded as a different window below. The 2019 CSV files (4411478, 4411477) were not downloaded and the script does not test their
   layout. |

Why this window: the download was time-boxed at about 500 MB, so the
location file plus 2014 came first, then 2015 if needed. 2014 alone is 62 sites and only October-December;
2015 adds a full year and 190 sites (46 rural, 89 municipal, 55 urban) for about 220 MB. The 2016-18
files would add about 1.5 GB and many more UP sites, but they do not change the method, and the
largest class sample in this window is already 19,416 rural events. **Consequence:** only 31 of the
190 sites are in Uttar Pradesh, and no Lucknow site is online before 2017, so the config profiles
below are **all-India class shapes**, not UP-specific shapes. The UP-only subset is reported separately
and is why this is flagged as a team decision.

## Outage detection

The rule follows Prayas's own documentation ("A '0' voltage reading means a power outage. Missing data
should be interpreted as unavailable data and not as interruption"):

1. **0 V is an outage.** All 49.5 million known minute readings are either 0 V or at least 44 V;
   only 155 positive readings are below 50 V, so a `< 50 V` threshold would change almost nothing.
   Exact 0 V is used because it is the published definition.
2. **A missing minute is unavailable data, never an outage.** It breaks a run.
3. **A run of at least 5 consecutive 0 V minutes is one outage.** Runs of 1-4 minutes are treated as
   meter/voltage blips and dropped. This is a sensitivity choice, not a measurement: the source has
   no minimum-duration rule.
4. **A run of 24 hours or more is monitoring downtime and is excluded from the event fit.** A whole
   day or more of 0 V cannot be told apart from an unplugged monitor, and a multi-day zero block is
   not a credible distribution outage. There are 291 such runs (0.5 % of runs) at 78 sites (67
   urban, 65 municipal, 159 rural). Their minutes are still counted in the raw level below so the
   exclusion is quantified.
5. **A run that touches a missing sample or the window edge is censored.** Its start is known but its
   duration is only a lower bound. Censored runs count in the raw level and are dropped from the
   duration and start-hour fits (72 urban, 149 municipal, 122 rural).

Sensitivity to the minimum-run length (urban / municipal / rural):

| Minimum | Events | Median on the 15-min grid (min) | Share > 3 h | Events/day |
|---|---|---|---|---|
| 1 min | 7,013 / 24,052 / 32,689 | 15 / 15 / 15 | 2.3 / 4.1 / 9.6 % | 0.79 / 1.56 / 3.23 |
| 3 min | 5,560 / 20,249 / 24,769 | 15 / 15 / 15 | 2.8 / 4.9 / 12.6 % | 0.63 / 1.31 / 2.45 |
| **5 min (used)** | **4,657 / 17,073 / 19,416** | **30 / 30 / 15** | **3.4 / 5.8 / 16.1 %** | **0.53 / 1.10 / 1.92** |
| 10 min | 3,476 / 12,457 / 13,714 | 45 / 45 / 45 | 4.6 / 8.0 / 22.8 % | 0.39 / 0.81 / 1.36 |

Sensitivity to the monitoring-downtime cutoff (outage minutes per site-day):

| Cutoff | Urban | Municipal | Rural |
|---|---|---|---|
| 12 h | 23.2 | 60.8 | 146.1 |
| **24 h (used)** | **27.8** | **68.8** | **208.6** |
| none (all runs) | 53.5 | 81.5 | 252.1 |

The no-cutoff row is close to the raw level (which also includes the sub-5-minute blips): 54.1 / 82.6 /
255.4 min/day. The choice of cutoff is the largest single judgement in this note; it moves the urban
level by a factor of two and the rural level by 20 %.

## Fitted shapes

Durations are fitted with a lognormal by moment matching on the **raw** durations: the median
parameter is the measured median and sigma follows from `mean = median * exp(sigma² / 2)`. Fitting
the 15-minute-rounded values instead makes the median jump between 15 and 30 minutes whenever half the
events are one step long. The generator rounds at draw time; the table below shows both.

| Class | Sites | Events | Events/day | Raw median / mean (min) | Grid median / mean (min) | Share > 3 h | Share 1-3 h |
|---|---|---|---|---|---|---|---|
| Urban (State Capital) | 55 | 4,657 | 0.527 | 25 / 49.1 | 30 / 51.3 | 3.4 % | 28.0 % |
| Municipal (District HQ + Other Municipal Area) | 89 | 17,073 | 1.104 | 23 / 60.5 | 30 / 63.0 | 5.8 % | 26.7 % |
| Rural (Gram Panchayat) | 46 | 19,416 | 1.921 | 22 / 106.8 | 15 / 109.5 | 16.1 % | 17.8 % |

The fitted lognormal and what it predicts after the generator's 15-minute rounding (`round` to the
nearest step, minimum one step):

| Class | Lognormal median (min) | Sigma | Predicted grid median | Predicted grid mean | Predicted share > 3 h | Measured share > 3 h |
|---|---|---|---|---|---|---|
| Urban | 25 | 1.162 | 30 | 51.2 | 3.6 % | 3.4 % |
| Municipal | 23 | 1.391 | 30 | 63.3 | 5.9 % | 5.8 % |
| Rural | 22 | 1.778 | 15 | 110.4 | 10.6 % | 16.1 % |

The rural tail is the one clear fit residual: a two-parameter lognormal cannot reproduce both the
heavy 3-24 h mass and the measured median. It lands 5.5 percentage points short on the share above
3 h (the repository test allows ±10 points and reports the residual). The rural median also sits at the
50 % boundary between the 15- and 30-minute steps (50.5 % of the fitted distribution is below 22.5
minutes), so a seeded sample can land on either side; the test uses the mean and the > 3 h share for
the rural sensitivity profile.

Measured outage-time levels, minutes per observed site-day (site-day = 1,440 known minutes):

| Class | Raw level (all 0 V) | Events level (5 min-24 h) | Monitoring downtime (>= 24 h) | Blips (< 5 min) |
|---|---|---|---|---|
| Urban | 54.1 | 25.9 | 25.8 | 0.6 |
| Municipal | 82.6 | 66.8 | 12.7 | 1.2 |
| Rural | 255.4 | 205.2 | 43.6 | 3.3 |

For urban sites, half of the raw 0 V time is monitoring downtime: 21 of 55 sites have at least one
zero block of a day or longer. That is why the legacy profile below is documented with its composition
instead of being presented as a clean 2015 urban outage level.

Start-hour weights (24 values, 00-23 local time, normalised) are in the committed fit file and in
`config/assumptions.yaml`. Urban and municipal start times peak in the late morning (09:00-17:00),
with a secondary evening shoulder; rural peaks at 17:00. Night hours (00:00-05:00) carry 6-7 % of
starts in every class.

## Scaling to the FY2024-25 supply anchor

The anchor is the PIB/Ministry of Power statement that average daily supply reached **22.6 hours in
rural areas and 23.4 hours in urban areas in 2025** (PIB release PRID 2105394; recorded as tier A in
`docs/research/evidence-2026-10-21b-directions.md`). This environment could not open pib.gov.in (the
hostname resolves to a non-public address), so the figures are used as recorded in the evidence memo.

Scaling rule, stated explicitly:

- `outage_min_per_day = (24 - supply_hours) * 60`: **36 min/day** for urban and municipal areas,
  **84 min/day** for rural areas. Municipal areas have no separate PIB figure and are treated as
  urban; that is an assumption, not a measurement.
- The **shape is unchanged**: the fitted start-hour weights and duration distribution of each class
  are kept. Only the Poisson rate changes, so `rate = outage_min_per_day / E[duration after the
  15-minute rounding]`. The expected rounded duration is computed analytically, not by sampling.
- Scale factors against the raw levels: urban 0.66, municipal 0.44, rural 0.33. The urban factor is
  close to one because the raw urban level includes monitoring downtime; against the clean
  events-only level (25.9 min/day) the scaled urban profile is *milder* than the anchor, and the
  factor would be 1.39. That sensitivity is a team decision, not hidden here.

What the rule assumes: improvements since 2015-18 reduced how **often** supply fails, not the
**duration distribution of an outage that still happens**. It also assumes a national average daily
supply-hours figure is a fair anchor for a Lucknow urban DT. Neither assumption is tested by the data;
both are stated in `config/assumptions.yaml` and in the scenario descriptions.

The generator cannot represent sub-15-minute events (they round up to 15 minutes) or multi-day
outages (the 24 h-or-longer blocks are monitoring downtime). The Poisson rate is therefore a
**model-equivalent frequency**, not the measured event count: the legacy urban profile's 1.06
events/day is higher than the measured 0.53/day because the raw 54.1 min/day includes 25.8 min/day of
monitoring-downtime blocks that the generator represents as repeated shorter events. The scaled
profile's annual outage time is exact by construction; its event count is a consequence of the fitted
duration distribution.

## Profiles in config and scenarios

`config/assumptions.yaml` carries one active profile and three alternatives:

- `events.outage_profile = scaled_urban` (default) uses the four fitted `events.outage_*` leaves:
  0.704 events/day, median 25 min, sigma 1.162, fitted urban start-hour weights (36 min/day).
- `legacy_esmi` reuses the urban shape at `events.outage_legacy_rate_per_day = 1.059` (54.1 min/day).
  It is the **pre-scaling stress case**, not a current estimate, and it includes the monitoring
  downtime; see the level table.
- `scaled_rural` and `scaled_municipal` select the `outage_rural_*` and `outage_municipal_*` leaves
  (84 and 36 min/day, fitted class shapes).

`scenarios/legacy_esmi.yaml` and `scenarios/outage_rural_esmi.yaml` exercise the two alternatives; the
forced-window scenarios (`outage_2h`, `outage_4h`, `outage_6h_30kwh_busbar`) are unchanged.

## Comparison with the cited 2016-19 UP figures

The evidence memo cites UP 2016-19: rural > 240 min/day with about 90 min in 17:00-23:00, Lucknow
12 min in 17:00-23:00, and 37 % of outages longer than 3 h with 33 % in 1-3 h. This window cannot
reproduce that sample (it is 2014-15 and mostly not UP), and the memo's underlying analysis definition
is not recorded. What our detection gives:

| Cited figure (UP 2016-19) | This window, all-India classes | Comment |
|---|---|---|
| Rural > 240 min/day | Rural raw 255.4 min/day; UP-only rural 787.6 | Level matches nationally; UP rural is much worse. |
| Rural ~90 min in 17:00-23:00 | Rural 54.4 min/day in 17:00-23:00 | Same order; this window has less evening concentration. |
| Lucknow 12 min in 17:00-23:00 | Urban 6.0 min/day in 17:00-23:00 | No Lucknow site is online before 2017. |
| 37 % of outages > 3 h | Rural event share 16.1 %, urban 3.4 % | **Not reproduced.** |
| 33 % of outages 1-3 h | Rural event share 17.8 %, urban 28.0 % | **Not reproduced.** |

The 37 %/33 % pair is not an event-share statistic in this data. One candidate reconciliation: the
share of **site-days** on which the longest outage exceeds 3 h is 24.4 % rural (1.7 % urban, 5.9 %
municipal), closer to 37 % but still not equal. We report the discrepancy instead of tuning the
detector to hit the cited number; the 2016-19 files are the way to check it, at about 1.5 GB.

## UP-only subset (why it is not the config default)

| Class | UP sites | Events | Median (grid) | Share > 3 h | Raw level (min/day) |
|---|---|---|---|---|---|
| Urban | 2 | 293 | 15 | 4.4 % | 102.8 |
| Municipal | 21 | 5,462 | 45 | 7.9 % | 196.6 |
| Rural | 8 | 1,731 | 120 | 41.2 % | 787.6 |

The UP urban sample is two sites and 293 events, and no Lucknow site is online in 2014-15, so class
shapes are fitted on all 190 sites. The UP rural column shows how much worse UP rural supply is
(788 min/day of 0 V against 255 nationally); using it for a Lucknow urban DT would be wrong, but it
is the honest UP-specific number to quote if the team wants one.

## Limitations

- Proxy, not a utility log: a monitored plug point can be off while the feeder is live (or vice
  versa), and a site is one household, not a DT.
- Window: 2014-10-22 to 2015-12-31, no summer-only split, no 2016-19 data, 31 UP sites and no Lucknow.
- Monitoring downtime: 24 h-or-longer zero blocks are excluded from the event fit but included in the
  legacy level; whether they are monitoring failures or genuine multi-day outages is unknown.
- Grid resolution: the 15-minute generator cannot represent the many 5-15-minute events; the share
  above 3 h and the mean are matched better than the median or the 1-3 h share.
- Rural sigma is large (1.78, coefficient of variation 4.7), so annual outage minutes are
  high-variance; a three-day scenario is not an annual average.
- The 37 %/33 % cited figures are unverified here, and pib.gov.in / energy.prayaspune.org could not be
  opened from this environment (non-public DNS resolution). The PIB figures are used as recorded in
  the evidence memo.

## Reproducing

```bash
# network step: Dataverse guestbook, about 220 MB, cached in data/raw/ (gitignored)
python scripts/fetch_esmi.py

# offline: rewrite config/ from the committed fit and regenerate docs/assumptions.md
make fit-outages

# tests never touch the network or data/raw
pytest -q tests/simulator/test_esmi.py tests/simulator/test_outages.py
```

The committed outputs are `data/real_optional/esmi_outage_fit.json` (about 15 KB: per-class fits, levels,
rates, UP subset and sensitivity tables) and the config leaves. `scripts/fetch_esmi.py` is
deterministic; the only wall-clock value is the access date in the fit file.
