# Benefit/cost model by DT loading segment

Status: issue **#68**. The model is [`src/dtg/experiments/economics.py`](../src/dtg/experiments/economics.py),
the generator is [`scripts/economics_report.py`](../scripts/economics_report.py), and the generated
table is [`results/economics.md`](../results/economics.md) with the flat
[`economics.csv`](../results/economics.csv) and the audit
[`economics_manifest.json`](../results/economics_manifest.json). Run `make economics`.

This is the economics slide's **table**, not a business case. It prices **Core** and **Resilience**
separately, per DT loading segment, using only the cost leaves in
[`config/assumptions.yaml`](../config/assumptions.yaml) and the committed result tables in
[`results/`](../results/). Every missing input is `n/a` with a reason. No payback, IRR,
market-size or observed-reliability claim is made.

> **SYNTHETIC.** The loads, outages and forecast errors behind the committed results are scenario
> inputs, not field measurements. The 80/90 % loading bands are a **press report** of a CEA advisory
> whose primary PDF is not in this repository; they are scenario labels, not verified regulation.
> The cost inputs are public tender/list prices and project assumptions from #67, not quotations.

## What the model does and does not do

It does:

1. Classify a DT by its **no-control peak loading** and assign one of four segments.
2. Annualise the Core and Resilience costs from the `economics.*` / `economics.bess.*` leaves,
   with the leaf `range` values producing low/point/high.
3. Compute each benefit that the committed results support, with a named formula and an exact source
   row, and return NaN with a reason where they do not.
4. Report a separate Core net, a separate Resilience net and a total known-lines-only net, plus two
   break-even metrics: the verified-flex price that closes the Core gap, and the number of committed
   6-hour outage days per year that covers the Resilience floor.
5. Record in the manifest every leaf, source file hash, source-row selector, formula, finance
   parameter and package version used.

It does not:

- decide whether a verified-flexibility payment, a tariff or a market exists;
- claim that the simulated EENS difference is an observed reliability benefit;
- price software/SaaS, DISCOM/HES integration, BESS O&M, insurance, replacement, critical-bus
  wiring or the transformer itself;
- compute a payback, IRR, NPV, benefit-cost ratio or market size;
- use the 80/90 % bands as if they were a regulation.

## Segments: peak, not mean

The segment is the **no-control peak pu** of the paired run. Peak is used for three reasons: the
reinforcement trigger and the thermal constraint are peak phenomena; a 15-minute excursion can
overload a transformer even when the daily mean is low; and `peak_pu` is the only loading metric
carried by every committed result file (the timeseries needed for a mean is not committed).

| Segment | Band | Role | Committed anchor |
|---|---|---|---|
| Below watchlist | `peak < 0.80 pu` | Analytics only; the sweep's own rule says do not deploy. | `participation_sweep.csv`, loading group, `lightly_loaded` (DT-LIGHT, 0.678 pu). |
| Approaching | `0.80 <= peak <= 0.90 pu` | Prime territory: forecasting, managed flexibility, better augmentation timing. | **None.** No committed scenario in the band. |
| Bridge | `peak > 0.90 pu` | Interim risk-reduction bridge while reinforcement proceeds. | `participation_sweep.csv`, loading group, `overloaded_1p5` (1.548 pu) for Core; `headline.csv`, `outage_6h_30kwh_busbar` for Resilience. |
| Post-reinforcement | `peak < 0.80 pu` after a reinforcement | The same node keeps EV/pump scheduling, DER flexibility and verified DR. | **None.** A state, not a band; no committed reinforced scenario. |

Boundaries are deliberate: exactly 0.80 pu is **approaching**, not below; exactly 0.90 pu is
**approaching**, because the reported CEA rule is `> 90 %`; only a strict exceedance is a bridge. A
DT that has been reinforced is classified as post-reinforcement only once its peak is back below
0.80 pu. A reinforced DT still at 0.85 or 1.0 pu is classified by its loading, because the loading
is what constrains it. `classify_segment` takes the flag; the committed files do not carry it.

### The CEA caveat

The 80 % / 90 % thresholds come from a **6 July 2026 CEA advisory as reported in the press**. The
primary PDF is not retrievable in this repo (see the research extracts). They are therefore used as **scenario bands**, never as a compliance
threshold, a statutory trigger or a verified regulation. The deck must say "reported" if it shows
them.

## Products and costs

### Core

```text
Core capex = edge_gateway
           + (n_opt_in_relays + n_pump_starters) * smart_relay
           + n_evse * evse_controller
           + (comms_modem if include_modem else 0)

Core annual = Core capex / core_life_years
            + 12 * (sim_inr_month + maintenance_inr_month_per_dt
                    + operator_inr_month * operator_fte_per_dt)
```

- **Counts.** The opt-in relay count comes from the committed loading row
  (`opt_in_circuits_n`: 27 for DT-LIGHT, 54 for the DT-REF design-hot/overloaded cases). Pump
  starters come from `neighbourhood.dt_light_pumps_count` (2) or `pumps.count` (4). EVSE retrofit
  controllers come from `ev_yard.vehicles` (20 for DT-REF; 0 for DT-LIGHT, which has no yard).
  These are scenario/deployment counts, not prices. For the two bands with no committed anchor
  (approaching and post-reinforcement), the cost row uses the DT-REF deployment scope
  (54 opt-in relays, 4 pump starters, 20 EVSE); that is a **scope assumption**, not a measured
  segment.
- **Modem.** `include_modem` is false in the report: the edge-gateway leaf already includes the
  cellular modem, and the register says never to add the standalone modem and the gateway's
  cellular part together.
- **Annualisation.** Straight-line over 10 years with **no discount rate**. The life is a scenario
  parameter, not a config leaf; it is varied with `--core-life-years` / `--bess-life-years`. This is
  a finance convention, not a sourced cost.
- **What Core does not include.** Software/SaaS, DISCOM/HES integration, cyber approval, insurance,
  financing, training and project management have no leaf and are excluded, not zero.

### Resilience

```text
Resilience capex = bess_kwh * energy_inr_kwh
                 + pcs_kw * pcs_inr_kw
                 + bess_isolation_inr
                 + installation_frac * (energy + pcs)

Resilience annual = Resilience capex / bess_life_years + BESS O&M
```

The report uses the committed `outage_6h_30kwh_busbar` configuration: **30 kWh / 15 kW**, with the
PCS rating read from the scenario's `overrides.bess.p_max_kw`. The annual figure is a **floor**:
there is no leaf for BESS O&M, fire-safety inspection, insurance, replacement reserve or
critical-bus wiring, and those are not zero. The `bess_isolation_inr` leaf covers the
isolation/transfer switch, not the critical-bus wiring.

## Benefits

### a. Verified flexibility

**Source rows.** `results/participation_sweep.csv`, loading group: `lightly_loaded` rows 14–15 for the
below-watchlist segment and `overloaded_1p5` rows 18–19 for the bridge segment. The `dt_guardian` row's
`verified_flex_kwh` (the `commercial` metric family) is used as the controller's physical flexibility;
the paired `no_control` row is approximately zero (the metric is already BAU-minus-actual).

```text
verified_flex_kwh_year = (verified_flex_kwh_run - verified_flex_kwh_no_control)
                         * 365 / run_days
verified_flex_value = verified_flex_kwh_year * grid_base_inr_kwh
                      * positive_ToD_band_fraction
```

The positive ToD band is the **15 % evening premium** in `tariff.grid_tod_summer_bands` (19:00–03:00);
the point is ₹0.975/kWh on the ₹6.50/kWh base. This is the **energy-only lower bound** on the value
of the shifted kWh. It is **not** valued at the VoLL: verified flexibility is a load-shift product,
not an outage-avoidance product, and valuing it at ₹140/kWh would turn a small energy effect into a
fictional reliability saving.

**Do not add it to the ToD delta.** The verified-flex value is the same physical energy that produces
the ToD saving; the report shows it as a **memo** line. The net uses the ToD delta only. The
verified-flex line is still useful because it is the basis for the Core break-even price.

### b. ToD shifting

```text
tod_saving = (tod_energy_cost_inr_no_control - tod_energy_cost_inr_run) * 365 / run_days
```

Negative delta in the CSV is a saving, so the model flips the sign and reports a positive saving.
Source rows are the same two pairs as (a): `lightly_loaded` lines 14–15 and `overloaded_1p5` lines
18–19 in `results/participation_sweep.csv`. The committed column is `tod_energy_cost_inr` (the
`commercial` metric family). This is a **proxy bill effect**, not a customer bill:
`tod_energy_cost_inr` is defined in [`metrics.md`](metrics.md) as a time-of-day cost proxy, and the
tariff leaf is the top domestic slab, not the cost of supply.

### c. Loss reduction

The model checks for a committed loss column (`losses_kwh`, or a run-mean `losses_kw`). The network
proxy does **not** write a loss metric into the committed result tables, so the value is:

```text
n/a — no committed loss measurement
```

That is not zero. It is not computed. If a future run writes `losses_kwh`, the formula is
`(losses_kwh_no_control - losses_kwh_run) * 365 / run_days * grid_base_inr_kwh`; the module has a
test for that path.

### d. Avoided failure / maintenance

There is no sourced avoided-failure rate. The model exposes `--failure-value` as a **user-supplied
scenario parameter**, tier `none`, with **no default**: the report shows
`n/a — no sourced avoided-failure rate (tier none; no default claim)`. The deck must not put a number
on this line unless the team supplies one and labels it an assumption.

### e. Deferral

The rule is:

- **above the augmentation threshold (`peak > 0.90 pu`)**: deferral value is **exactly 0**. The
  reinforcement is required anyway, so the controller cannot defer it.
- **post-reinforcement**: deferral is **exactly 0** — the augmentation has already happened, so
  there is no remaining deferral to count.
- **at or below the threshold, not yet reinforced (below watchlist / approaching)**: deferral is the
  only place it could count, but the repo has no validated 200 kVA installed cost
  (`dispatch.ageing.dt_replacement_cost_inr` is tier `none`) and no deferral horizon leaf. The default
  is `n/a — no validated augmentation cost or deferral horizon`. A user may supply
  `--deferral-value` (tier `none`) and the table will show it.

The source quality is stated in [`objective-weights.md`](objective-weights.md) §4: the UPERC Cost
Data Book prices material and consumer charges, not a DISCOM's installed replacement; no deferral
period is sourced.

### f. Resilience / reliability

The committed pair is `results/headline.csv`, `outage_6h_30kwh_busbar`:
`no_control` essential EENS **121.15 kWh** vs `dt_guardian` **56.67 kWh** over the 3-day run, and
total unserved **2,167.88** vs **2,086.66 kWh**.

```text
essential_avoided = (EENS_no_control - EENS_run) * 365 / run_days
nonessential_avoided = ((total_no_control - EENS_no_control)
                       - (total_run - EENS_run)) * 365 / run_days
Resilience value = essential_avoided * dispatch.weights.unmet
                 + nonessential_avoided * dispatch.weights.discomfort
```

**The two-tier reading.** Essential unserved energy is valued at `dispatch.weights.unmet` (the CEA
illustrative VoLL, ₹140/kWh). Non-essential unserved energy is valued at
`dispatch.weights.discomfort` (the UPERC SoP urban shortfall compensation, ₹20/kWh), the only other
reliability-adjacent leaf in the register. The repo has one explicit VoLL leaf; this two-tier reading
is a **team decision**, not a settled parameter.

**What this number is not.** The paired `no_control` run **also carries the 30 kWh battery**; it
simply does not manage it (no automatic recharge between outages). The EENS difference is therefore
the value of **managed storage**, not a no-battery counterfactual and not a BESS payback. A
no-battery comparison would need the uncommitted `outage_2h_nobess` run or a new scenario.

**Annualisation.** The committed scenario forces a 6-hour outage every day. Annualising that as if
it repeated 365 days gives the table's `resilience_value_inr_year`; it is a **stress-case bound**, not
an expected annual reliability benefit. The decision-relevant companion is
`break_even_outage_days_per_year`: the number of 6-hour outage days per year at which the Resilience
floor is covered (18.6 at the point values). The deck should quote the break-even frequency, not the
stress-case annual total, as the reliability claim.

## The committed result

These are the point values from `results/economics.md` (10-year straight-line capex, no discount):

| Segment | Core ₹/yr | ToD saving ₹/yr | Core net ₹/yr | Resilience floor ₹/yr | Avoided-EENS value ₹/yr (stress) | Break-even flex ₹/kWh | Break-even outage days/yr |
|---|---:|---:|---:|---:|---:|---:|---:|
| Below watchlist | 41,188 | 9,217 | −31,971 | 58,038 | 1,138,996 | 16.71 | 18.6 |
| Approaching | 96,588 | n/a | n/a | 58,038 | 1,138,996 | n/a | 18.6 |
| Bridge (> 90 %) | 96,588 | 51,162 | −45,426 | 58,038 | 1,138,996 | 2.18 | 18.6 |
| Post-reinforcement | 96,588 | n/a | n/a | 58,038 | 1,138,996 | n/a | 18.6 |

The Resilience value is identical across segments because the committed outage pair depends on the
outage schedule and the critical load, not on the DT loading band; the Core columns are the
segment-specific ones. The paired `no_control` run also carries the 30 kWh battery, so the EENS
difference is the value of **managed storage**, not a no-battery counterfactual.

**Reading.** Core does not recover on the ToD delta alone in either anchored segment. At the bridge
the gap is ₹45,426/yr, which a verified-flex payment of ₹2.18/kWh would close; at the lightly loaded
DT the required price is ₹16.71/kWh, consistent with the sweep's independent **do not deploy**. The Resilience
net is positive under the stress-case annualisation but is dominated by the assumption that the
6-hour outage repeats daily; the 18.6 outage-days/year break-even is the honest frequency test. The
Resilience cost is a floor because BESS O&M is unpriced.

The low/high brackets are the leaves' own ranges. Low net pairs low benefits with high costs; high
net the reverse. This is a scenario bracket, not a statistical confidence interval.

## Sensitivity

- Every price uses the leaf's `range` endpoints: all-low for the low bound, all-high for the high
  bound. The point uses `value`.
- The resilience EENS value uses the `dispatch.weights.unmet` range [20, 280] and the
  `dispatch.weights.discomfort` range [10, 20].
- The ToD delta and verified-flex energy have no leaf range (they are committed measurements), so
  their low/point/high are equal.
- Asset lives are held fixed in the base table; vary them with `--core-life-years` and
  `--bess-life-years` for a finance sensitivity. They are not leaves.
- The `break_even_flex_inr_kwh` and `break_even_outage_days_per_year` are point-value metrics; they
  are `n/a` when the gap is already covered or the benefit is zero.

## What is `n/a` and why

| Line | Why |
|---|---|
| Approaching / post-reinforcement core benefits | No committed scenario in 0.80–0.90 pu and no reinforced run. An interpolation is not evidence. |
| Loss reduction | The committed tables carry no loss measurement; the network proxy does not write one. Not zero. |
| Avoided failure / maintenance | No sourced avoided-failure rate. Only a user-supplied tier-`none` parameter, no default. |
| Deferral | Above 0.90 pu and after reinforcement it is **0 by rule**. Below 0.90 pu and not reinforced, it is `n/a` by default because there is no validated augmentation cost or deferral horizon (`dt_replacement_cost_inr` is tier `none`). |
| BESS O&M / insurance / replacement | No leaf. The Resilience annual figure is a floor. |
| Critical-bus wiring / approved design | No leaf. |
| Software / DISCOM integration | No leaf. |

## What is not included

Software/SaaS licence; DISCOM/HES integration, MDMS work, cyber approvals; BESS O&M, fire-safety
inspection, insurance and replacement reserve; critical-bus wiring and the approved electrical
design; technical-loss reduction; avoided failure/maintenance; deferral below the threshold; GST,
basic customs duty, financing, project management and training; the DT itself and LV service
connections; any resident compensation or bill credit. None is zero; each is unpriced or
unsupported.

## What the model cannot answer

1. Is any of these value streams actually purchasable? There is no tariff, market or settlement rule
   for distribution-level flexibility in the committed evidence.
2. What is the settlement-grade baseline? `verified_flex_kwh` is a research proxy, not a settlement
   metric.
3. What is the annual outage frequency? The committed pair is a 6-hour **daily** stress case; the
   break-even frequency is the usable output, not the stress-case annual total.
4. What are BESS O&M, insurance and replacement costs? No public rate was found; the Resilience cost
   is a floor.
5. What is the loss reduction or the avoided-failure rate? Neither is measured or sourced.
6. What is the willingness to pay, the resident bill impact, or the software/integration cost? None is
   in the register.
7. What is the payback, IRR or benefit-cost ratio? Not computed: no discount rate, no benefit
   certainty, and the asset life is a scenario parameter.
8. What is the market size? The model is per DT; it makes no market-size or scale claim.
9. Which BESS topology is the product? The committed pair is LV-busbar; the Resilience product
   specification is a critical-bus island. The outage behaviour is common, but the topology
   difference is a team decision.

## Team decisions

- **Two-tier VoLL.** Essential at `dispatch.weights.unmet` (₹140/kWh), non-essential at
  `dispatch.weights.discomfort` (₹20/kWh). The register has one explicit VoLL leaf; confirm this
  reading or supply a single VoLL for both.
- **Core endpoint scope.** Include the 20 EVSE retrofit controllers (`ev_yard.vehicles`) and 4 pump
  starters (`pumps.count`), with 2 pump starters and 0 EVSE for DT-LIGHT. Confirm; `n_evse=0` shows
  the narrower controller-plus-relays scope.
- **Finance.** 10-year straight-line, no discount rate. Confirm the life and the no-discount
  convention, or add a finance leaf.
- **CEA bands.** They are press-only. Confirm they may be shown as scenario labels on the deck.
- **Missing segments.** No committed scenario in 0.80–0.90 pu and no reinforced scenario. Decide
  whether to fund new scenarios or keep those rows `n/a`.
- **Resilience topology.** The committed EENS pair uses an LV-busbar 30 kWh battery; the product
  specification is a critical-bus island. Confirm the evidence is acceptable, or run the
  critical-bus case.
- **Failure and deferral.** They remain user-supplied only. Confirm they stay out of the default
  deck until a source exists.
- **Presentation.** The stress-case EENS annualisation is not a forecast. Confirm the deck uses the
  18.6 outage-days/year break-even rather than the ₹1.14M/yr stress total.

## Sources and exact rows

The generated page records the exact CSV lines and values:

- `results/participation_sweep.csv` lines **14–15** (`lightly_loaded`, `no_control` / `dt_guardian`) and
  **18–19** (`overloaded_1p5`) — Core anchors.
- `results/headline.csv` lines **74** and **78** (`outage_6h_30kwh_busbar`, `no_control` /
  `dt_guardian`) — Resilience anchor.
- `results/heat_resilience.csv` — reviewed, not used: both arms have 0 critical unserved kWh.

The generated manifest records each file's SHA-256, the source manifest's git SHA and whether the
file hash matches the manifest. The source manifests are
`results/participation_sweep_manifest.json`, `results/manifest.json` and
`results/heat_resilience_manifest.json`.

Cost evidence is in [`economics-inputs.md`](economics-inputs.md). The metric definitions are in
[`metrics.md`](metrics.md). The VoLL and ToD evidence is in
[`objective-weights.md`](objective-weights.md).

## Provenance rows

The rows below are not yet recorded in `docs/PROVENANCE.md`:

| Dataset / source | URL | Licence / terms | Access date | Used for |
|---|---|---|---|---|
| CEA advisory on DT/feeder loading, 6 Jul 2026 — **press-reported only** | no primary PDF retrieved | Press report, not a primary document | 2026-10-22 (repo evidence review) | 80/90 % loading **scenario bands** only; explicitly not a verified regulation |
| `src/dtg/experiments/economics.py`, `scripts/economics_report.py`, `tests/experiments/test_economics.py`, `docs/economics-method.md` | — | Project code | — | **AI-assisted:** DeepSeek Harness (deepseek-v4.1-flash) implemented the #68 benefit/cost model, its tests and its method page. The model and every number are reviewed by the team; the AI row is required by the hackathon rules. |

Existing rows for `dispatch.weights.unmet` (CEA RA Guidelines), `dispatch.weights.discomfort`
(UPERC SoP 2019), the UPERC Cost Data Book and the #67 cost inputs already cover the re-used
sources; they need not be duplicated unless the access date changes.

## Related documents

- [`economics-inputs.md`](economics-inputs.md) — cost evidence and BOM arithmetic (#67).
- [`economics.md`](economics.md) — ownership, O&M, Core vs Resilience funding (#70).
- [`pilot.md`](pilot.md) — pilot gates.
- [`metrics.md`](metrics.md) — metric definitions, including `verified_flex_kwh` and
  `essential_eens_kwh`.
- [`objective-weights.md`](objective-weights.md) — VoLL, comfort and ageing evidence.
- [`technical-contract.md`](technical-contract.md) — Core vs Resilience boundary and the deferral
  rule.
- [`results/economics.md`](../results/economics.md) — the generated table.
