# Second-life BESS sensitivity: 30 kWh critical-bus battery (#181)

> **SYNTHETIC sensitivity, not field data. Costs are sourced ranges and assumptions from config/assumptions.yaml (block bess_secondlife); no supplier quote, no measured fade, no field outage record. No payback, bankability or market claim is made.**

Compares a new stationary LFP pack with a second-life pack, both delivering the same 30 kWh usable over 10 years, both on the same system basis (DC block, PCS, isolation, installation). Costs are sourced ranges in `config/assumptions.yaml` (block `bess_secondlife`); evidence, URLs and tiers are in `docs/research/secondlife-bess.md`. Tier-C inputs (acquisition ratio, repurposing, fade, end-of-life floors, O&M) are sensitivity inputs, not headline claims.

## Headline (central)

| Arm | Capex INR | Replacements (10 yr) | PV cost INR | LCOS INR/kWh delivered | NPV of cost INR |
|---|---:|---:|---:|---:|---:|
| New LFP | 580,375 | 1 | 876,465 | 10.88 | -876,465 |
| Second-life | 677,303 | 2 | 1,401,450 | 17.02 | -1,401,450 |

Second-life minus new: PV cost 524,984 INR; LCOS 6.14 INR/kWh. Positive means second-life costs more at the sourced central inputs.

### Break-even second-life price (the finding)

The acquisition ratio is the used-pack price as a fraction of the new DC-block price per kWh. Repurposing is added on top (central and high); in the low case the ratio is taken as all-in. The all-in column is the total second-life price per nameplate kWh as a fraction of the new DC-block price, the one number a supplier can be checked against.

| Case | Break-even acquisition ratio | Repurposing INR/kWh | All-in fraction of new DC block | Sourced central ratio |
|---|---:|---:|---:|---:|
| low (cost-favourable bounds) | 0.776 | 0 | 0.776 | 0.65 |
| central (point values) | 0.276 | 3,454 | 0.542 | 0.65 |
| high (cost-unfavourable bounds) | 0.052 | 4,574 | 0.293 | 0.65 |

Verdict at the measured central throughput:
- low (cost-favourable bounds): second-life is cheaper (PV cost -86,203 INR vs new LFP). second-life breaks even when its all-in price is at or below 0.776 of the new DC-block price per nameplate kWh (acquisition ratio 0.776, repurposing 0 INR/kWh).
- central (point values): second-life is dearer (PV cost 524,984 INR vs new LFP). second-life breaks even when its all-in price is at or below 0.542 of the new DC-block price per nameplate kWh (acquisition ratio 0.276, repurposing 3,454 INR/kWh).
- high (cost-unfavourable bounds): second-life is dearer (PV cost 3,105,179 INR vs new LFP). second-life breaks even when its all-in price is at or below 0.293 of the new DC-block price per nameplate kWh (acquisition ratio 0.052, repurposing 4,574 INR/kWh).


## Low / central / high (cost bounds of the cited ranges, measured central throughput)

| Case | Arm | Nameplate kWh | Replacement every (yr) | Replacements | PV cost INR | LCOS INR/kWh | NPV of cost INR |
|---|---|---:|---:|---:|---:|---:|---:|
| low (cost-favourable bounds) | new_lfp | 30.0 | 10.0 | 0 | 301,308 | 3.76 | -301,308 |
| low (cost-favourable bounds) | second_life | 37.5 | 10.0 | 0 | 215,105 | 2.75 | -215,105 |
| central (point values) | new_lfp | 30.0 | 8.0 | 1 | 876,465 | 10.88 | -876,465 |
| central (point values) | second_life | 40.0 | 4.0 | 2 | 1,401,450 | 17.02 | -1,401,450 |
| high (cost-unfavourable bounds) | new_lfp | 30.0 | 6.7 | 1 | 1,379,005 | 17.23 | -1,379,005 |
| high (cost-unfavourable bounds) | second_life | 42.9 | 1.7 | 5 | 4,484,184 | 53.15 | -4,484,184 |

## Throughput and discount sensitivities (central cost inputs)

| Case | Arm | PV cost INR | LCOS INR/kWh | NPV of cost INR |
|---|---|---:|---:|---:|
| central, throughput: normal day, no outage | new_lfp | 876,465 | 61.13 | -876,465 |
| central, throughput: normal day, no outage | second_life | 1,401,450 | 95.61 | -1,401,450 |
| central, throughput: 1.5 cycles/day (MoP grid-scale reference) | new_lfp | 876,465 | 9.38 | -876,465 |
| central, throughput: 1.5 cycles/day (MoP grid-scale reference) | second_life | 1,401,450 | 14.68 | -1,401,450 |
| central, discount 8 % (IEG 2018 floor) | new_lfp | 914,777 | 10.47 | -914,777 |
| central, discount 8 % (IEG 2018 floor) | second_life | 1,474,071 | 16.48 | -1,474,071 |

Throughput is a separate axis, not part of the low/high cost cases. More cycles deliver more kWh against the same replacement schedule (neither arm's replacement count depends on cycles here), so LCOS falls as throughput rises; putting throughput into the high case would break the low <= central <= high ordering.

## Outage-resilience value and break-even

Committed pair `outage_6h_30kwh_busbar` (results/headline.csv, dt_guardian vs no_control, 3 days): essential EENS avoided 64.48 kWh and non-essential 16.74 kWh per run, valued at the register VoLL (140 INR/kWh essential, 20 INR/kWh non-essential). Value 1,138,996 INR per year if the 6-hour stress outage repeated every day; 3,121 INR per stress day.

This value compares dispatch management with and without the same battery. It is **not** the value of the battery itself, and it is not a payback. The break-even below is the number of such stress days per year at which the value's present value equals the present value of cost.

| Case | Arm | Break-even stress days / yr | NPV with outage value INR |
|---|---|---:|---:|
| low (cost-favourable bounds) | new_lfp | 15.6 | 6,733,554 |
| low (cost-favourable bounds) | second_life | 11.2 | 6,819,757 |
| central (point values) | new_lfp | 45.5 | 6,158,396 |
| central (point values) | second_life | 72.7 | 5,633,412 |
| high (cost-unfavourable bounds) | new_lfp | 71.5 | 5,655,857 |
| high (cost-unfavourable bounds) | second_life | 232.7 | 2,550,677 |

## Method and exclusions

- System basis: both arms carry the same PCS, isolation and installation fraction. The new arm's DC block (`economics.bess.energy_inr_kwh`, installed, incl. BMS, thermal and fire) is the price basis; no separate pack-only price enters the model ($70/kWh BNEF is a cross-check in the research note).
- Second-life price, defined once: DC-block price x acquisition ratio + repurposing. Central and high add repurposing (USD/kWh x RBI rate) to the acquisition price; low takes the ratio as all-in, so repurposing is zero there (no double count).
- Replacement interval T = min((SoH start - EoL) / fade, cycle life / cycles per year (new LFP only), second-life calendar cap). Replacements in the horizon = ceil(H / T) - 1.
- Which limit binds (central): new LFP, the SoH floor (20 pp / 2.5 pp per yr = 8 yr; the 6,000-cycle limit is 12.7 yr at 1.29 cycles/day). Second-life, the SoH floor again: 10 pp / 2.5 pp per yr = 4 yr; the 12.5-yr second-use calendar cap does not bind. So second-life needs 2 replacements in 10 yr because its fade, applied as the field LFP fade, uses up the 10 pp of headroom from 75 % to 65 % in 4 yr. That is the model's arithmetic from the sourced fade, not a bug; with fade at or below 1.0 pp/yr it would need none. The fade applied to second-life packs has no second-life source (tier C).
- Second-life nameplate = 30 kWh / SoH start, so both arms deliver the same starting usable energy.
- Throughput: measured central 1.294 cycles/day from the outage day of a one-day synthetic simulation (`results/secondlife_throughput.csv`, scripts/secondlife_throughput.py); normal peak-shaving day 0.230; 1.5 cycles/day is the MoP grid-scale reference, kept as a sensitivity only.
- Not modelled: PCS and isolation replacement (assumed to last the horizon), second-life testing/BMS/insurance (no source), fire-safety premium (no source), inflation (constant INR), taxes, financing, and any second-life supplier quote.
- Nominal discount rate: CERC 9.88 % (bid evaluation, Apr 2025). The config had no discount rate before this block; the Core/Resilience economics (`economics.py`) remain straight-line, undiscounted.

Generated by `scripts/secondlife_report.py` at git 90ec48f950e5; config, throughput and results hashed in `results/secondlife_manifest.json`.
