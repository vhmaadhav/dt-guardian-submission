# DISCOM replay dashboard

A static HTML page that replays one simulator run of one distribution transformer. It is the DISCOM view
from the prototype spec ("Interfaces") for the demo video and screenshots. It does not
show live data or field data.

## Generate

```bash
PYTHONPATH=src python -m dtg.dashboard.build outputs/<scenario>/<run_id> -o dashboard.html
# with a baseline run (for example the no_control run of the same scenario):
PYTHONPATH=src python -m dtg.dashboard.build outputs/<scenario>/<run_id> \
    --compare outputs/<scenario>/<baseline_run_id> -o dashboard.html
```

Open `dashboard.html` in any browser. It works offline: CSS, SVG charts and the replay script are inline,
and the page references no URL, font or CDN. The same run files give a byte-identical page: there is no
generation timestamp; run identity (run id, seed, git SHA, config SHA) comes from `manifest.json`.
Generated HTML is an output; do not commit it.

Inputs read from the run directory: `timeseries.csv` (required), `events.jsonl`, `summary.json`,
`manifest.json` and `curtailment_by_load.csv`. A missing file or an empty column leaves its part of the
page empty and labelled "empty in this run". The page never shows an invented value.

## What the page shows

- **Banner.** Always visible. It is built from the run, not hard-coded. `summary.json:synthetic_loads` (or
  the `BLOCK_START` event) sets the load wording. The scenario's `days` sets the weather wording:
  synthetic design-day weather, or real Open-Meteo weather (ERA5 reanalysis), attributed in the footer.
  Example: "SIMULATED — synthetic loads; synthetic design-day weather; not field data".
- **Header.** DT id, rating and thermal profile (`manifest.json` resolved config), scenario, controller,
  forecaster, headroom quantile, run id, seed, git SHA, config SHA, period and the number of thermal
  blocks.
- **1 · DT loading.** `dt_kva` against the rating (`transformer.rating_kva`) and the applied cap
  (`headroom_kva_applied`), with the forecast p10–p90 band, forecast p50 and the simulated BAU kVA. With
  `--compare`, the baseline's `dt_kva` is overlaid, aligned by timestamp.
- **2 · Temperatures (model estimate).** Hot-spot, top-oil and ambient. The hot-spot and top-oil limit
  lines come from the run's resolved config, `thermal_criterion.<mode>_hot_spot_max_c` and
  `<mode>_top_oil_max_c`, where `<mode>` is the scenario's `criterion_mode` (default `normal`). If the
  manifest has no limit, the page omits the line and says so. Heat-alert steps are shaded.
- **3 · Flexibility.** Curtailed, shifted, EV, all controlled loads and battery kW, plus battery state of
  charge when the run has a battery.
- **4 · Critical load and supply.** Critical-bus served and unserved kW and all unserved kW. Steps with
  upstream supply unavailable are shaded grey on every chart.
- **5 · KPIs.** Cards from `summary.json`, using units from `dtg.experiments.metrics.METRICS` where the
  key is registered. The "hours above N °C" card reads N from the summary key name. Fairness (Jain, Gini,
  spread) comes from `curtailment_by_load.csv` through `metrics.fairness_from_circuits`. It shows "n/a"
  with the reason when curtailment is below `dispatch.fairness_min_curtailment_kwh`. Other numeric
  summary values are listed in a collapsed table.
- **6 · Events and why-cards.** A marker strip and a list from `events.jsonl`. Actions are grouped per
  step and show their "why" sentence, tier and realised kW. Escalations (for example `INSUFFICIENT_FLEX`),
  `OPTIMISER_FALLBACK`, outages, comms loss, meter faults, heat alerts and forecasts are listed one per
  row. Clicking a row moves the replay cursor to that step.
- **7 · Run vs baseline** (only with `--compare`). The same KPIs side by side, with run minus baseline.
- **Replay cursor** (side panel). A slider and play button move a time marker across all charts. They
  show that step's values and the events and why-cards logged at that step. The page opens at the step
  with peak `dt_kva`.

## Limits

- One DT per page. There is no fleet or map view.
- This is a replay of a finished simulation, not a live feed. The controller is not running in the page.
- Loads are synthetic; temperatures, ageing and loss of life are thermal-model estimates; weather is
  either synthetic or reanalysis, never a station measurement. Nothing here is field data, and nothing
  here shows that a failure was avoided.
- The x axis is step-indexed. Disjoint simulated days are placed side by side, and a dotted line marks
  each gap.
- Very long runs make a larger page: every step is embedded for the cursor, and the event list keeps
  every non-action event.
