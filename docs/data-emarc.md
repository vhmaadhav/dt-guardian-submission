# eMARC household data — source, licence and processing

Issue #94. This note records the exact provenance of the measured household data that calibrates the
synthetic load model. The simulator stays synthetic; these files only fit and check it.

## Dataset and licence

- **Dataset**: Prayas (Energy Group), 2021, *Processed data*, Harvard Dataverse, V1.
- **DOI / URL**: https://doi.org/10.7910/DVN/YJ5SP1 (dataverse: https://dataverse.harvard.edu/dataset.xhtml?persistentId=doi:10.7910/DVN/YJ5SP1).
- **Licence**: **CC0 1.0 Universal** (public domain dedication), http://creativecommons.org/publicdomain/zero/1.0/.
  The licence is recorded in the Dataverse metadata block (`license.name = "CC0 1.0"`,
  `rightsIdentifier = "CC0-1.0"`).
- **Required attribution / citation string** (as returned by Dataverse):

  > Prayas, Energy Group, 2021, "Processed data", https://doi.org/10.7910/DVN/YJ5SP1, Harvard Dataverse, V1.

  CC0 does not legally require attribution; we cite the dataset anyway, as good practice.
- **Access**: 2026-10-21, through the Dataverse API. The eMARC guestbook (id 420) requires a name,
  e-mail, institution, position and a one-line statement of intended use; `scripts/fetch_emarc.py`
  submits exactly one response per file and then follows the signed download URL. The response was
  submitted by Sachin A S on behalf of the DT Guardian project, with the intended use "non-commercial
  research validation of a synthetic distribution-transformer load model; only aggregate statistics
  committed".
- **Identity is not committed.** The repository is intended to go public, so the guestbook name and
  e-mail were removed from the script. Read them from the environment instead: `DTG_GUESTBOOK_NAME`
  is required and `DTG_GUESTBOOK_EMAIL` is optional (Dataverse accepts an empty e-mail);
  `DTG_GUESTBOOK_INSTITUTION` and `DTG_GUESTBOOK_POSITION` default to the project values. Without
  `DTG_GUESTBOOK_NAME` the script stops with a clear message and makes no request. The guestbook
  answers (the "why" text) stay in the script: they are the project's declaration, not personal data.
  An untracked `.env` in the repo root is a convenient place to keep the values (see
  `.env.example`); export it (`set -a; . ./.env; set +a`) or pass the variables
  inline. Nothing in the guestbook is stored in this repository.

## Files

| Dataverse file | Size | Use here |
|---|---|---|
| `eMARC load blocks.csv` | 368 MB | 15-minute average whole-house load per deployment and date (96 blocks/day). Source of the diurnal shapes. |
| `Household-Deployment basic info.tab` | 14 KB | Region and household type per deployment (mainline vs appliance). |
| `eMARC daily consumption.tab` | 8.6 MB | In the Dataverse record but not used or downloaded here. |

Raw files are written to `data/raw/` (gitignored) by `scripts/fetch_emarc.py`; the committed
derivations are small:

| Committed file | Size | Content |
|---|---|---|
| `data/real_optional/emarc_household_shape.csv` | about 41 KB | Mean load per cohort x season x 15-minute block, with the number of households and household-days behind each mean. |
| `data/real_optional/emarc_pune_ac_night.csv` | about 36 KB | Daily night-mean load of the Pune-city households with air conditioners, against the ERA5 night-mean temperature at Pune (711 days). |

The eMARC load-block file covers 2018-01-01 to 2019-09-09 (265 deployments; 139 whole-house
deployments, 116 of which also have daily totals). The Dataverse description says "January 2018 to June 2020"; the processed load-block
file does not extend to 2020, and the summary uses what the file contains, without imputation.

`data/raw/openmeteo_pune_city_2018-01-01_2019-12-31.csv` (gitignored) is the ERA5 hourly temperature
used for the threshold check, downloaded from the Open-Meteo historical weather API
(https://archive-api.open-meteo.com, CC BY 4.0, accessed 2026-10-21, grid cell about 18.52 N, 73.86 E).
It is reanalysis, not a household or site measurement.

## Processing rules (implemented in `scripts/fetch_emarc.py`)

- Whole-house (`Mainline`) deployments only; appliance deployments are excluded.
- Seasons are fixed: **summer = March to June**, **winter = November to February**; other months are
  excluded. Night = 21:00-05:00, evening = 19:00-23:00 (96-block grid, block 0 starts at 00:00).
- Cohorts: Gonda, Kanpur rural, both pooled (`up`), Pune city all, Pune city with AC, Pune city without
  AC. The household type is the Dataverse `Householdtype` field.
- Every statistic is a plain mean over the available household-days: no imputation, no gap filling, no
  outlier removal, no weighting.
- Dates in the source are US month/day/year; the script parses them with an explicit format.
- Outputs are sorted and rounded (4 decimals for kW) so reruns are byte-stable.

## Reproducing

```
python scripts/fetch_emarc.py             # uses cached data/raw files if present
python scripts/fetch_emarc.py --refetch   # downloads again (guestbook, 368 MB)
```

The fitting step and the comparison artefact read only the committed summaries, so `make calibrate`
and `make compare-loads` work offline.

## Limitations

- The Uttar Pradesh households are rural and, as Prayas notes in its review of the data, their load
  pattern is affected by power cuts. They are a shape and order-of-magnitude check, not a Lucknow
  feeder measurement.
- No Uttar Pradesh household in the file is recorded as owning an air conditioner, so the AC response
  is measured on the Pune-city AC cohort (15 households) and the AC/cooler *shares* come from the
  CLASP/BEE 2024 survey instead.
- The 15-minute block averages are already aggregated per deployment per day; sub-15-minute behaviour
  and per-appliance shares are not available in this processed file.
- The Dataverse file is a 2021 processed release. The underlying minute data are available from Prayas
  on request ("Please contact us in case detailed data is required"); we did not request it.
