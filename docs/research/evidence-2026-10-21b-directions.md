# Evidence pass 2 — direction stress-test + all-India proxies (2026-10-21)

Two ChatGPT Deep Research reports run by Maadhav: (A) stress-test of eight candidate directions, (B) all-India
proxy evidence for the simulator. Tiers: A = govt/regulator/standard/peer-reviewed, B = credible report, C = press.
Everything below still needs a quick link check before it enters the deck; numbers enter `config/assumptions.yaml`
only through a reviewed PR.

## Direction scorecard (report A)

| # | Direction | Verdict | Decision |
|---|---|---|---|
| H2 | Rooftop PV → midday DT stress (reverse flow, overvoltage) | **Supported** (med-high) | **Pursue — top priority** |
| H7 | Heat-resilience mode aligned with Heat Action Plans | Partially supported (med-high) | **Pursue** (no mortality claims) |
| H5 | Legacy e-rickshaw charger harmonics | Partially supported (high) | Pursue as **measurement-triggered** power-quality mode |
| H3 | Dynamic thermal rating defers augmentation | Partially supported | Reframe: thermal state = **safe short-term flexibility**, not "cancel augmentation" |
| H8 | Battery-swap stations as flexible DT load | Partially supported | Optional scenario, parameters labelled as scenarios |
| H1 | Public data calibrate the model | Partially supported | Use ESMI (outages/voltage) + eMARC (household shapes); no public DT-load series exists |
| H6 | Formalise informal e-rickshaw charging | Partially supported (Delhi only) | Enabling programme (metering + safe connection first); not an algorithm claim |
| H4 | Phase imbalance as major failure cause | **Unsupported** | Drop as headline; keep per-phase current as a cheap diagnostic |

**Reframe (both reports converge):** DT Guardian is a **multi-constraint** controller. It detects which constraint
binds — hot-spot / ageing, voltage high/low, reverse flow, harmonic derating, heat-resilience reserve, outage — and
moves only the flexibility needed. "1.38 pu is dangerous" is often false for a modern IS 1180 DT (our own result);
the defensible thermal claim is "we know when a short overload is safe and avoid unnecessary shedding".

## Key evidence (verify links before deck use)

**PV hosting (H2)**
- UPERC RSPV Regulations 2019, Reg. 6.1–6.2 (p. 7): aggregate rooftop PV on a DT allowed up to **100 % of DT capacity**;
  DISCOM must publish DT available capacity. (Tier A.) Older UPNEDA FAQ "25 %" is stale.
- GIZ/Energynautics Indian distribution study (BSES-hosted PDF): urban Delhi PV hosting **0.55–1.00 pu of DT**,
  storage peak-shaving lifts to **0.80–1.30** (Table 47, p. 111); rural **0.50–1.10 → 0.70–1.50**, voltage-limited in most
  scenarios (Table 48, p. 112). (Tier B.) → DT Guardian + flexibility raises hosting capacity ~+0.2–0.4 pu.
- UP rooftop progress (~1,227 MW, 3.57 lakh systems, Jan 2026) is **press only** (Tier C).

**Thermal / DTR (H3)**
- Angus, Browell, Greenwood, Deakin — *Risk-Based Dynamic Thermal Rating in Distribution Transformers via Probabilistic
  Forecasting*, 644 UK LV DTs, **~10–12 % extra capacity**. arXiv:2603.11905; report B gives DOI
  **10.1016/j.epsr.2026.113545** (EPSR, forthcoming). Cite as "preprint / in press". Our earlier "S7" source resolved.
- Indian rules remain nameplate-based (MSEDCL 80 % augmentation trigger, UPERC 100 %-of-DT PV rule). No Indian acceptance
  of DTR found. 200 kVA augmentation cost: still not extracted.
- Related methods (DOIs reported): Daminov et al. 2021 DTR limits (10.1016/j.ijepes.2021.106886); DR + DTR
  (10.3390/en14051378); optimal ageing limit (10.1049/icp.2021.1586).

**Harmonics (H5)**
- IIT Delhi conventional e-rickshaw charger: **THDi 55.3 %, PF ≈ 0.82** (Singh & Kushwaha, IET Power Electron. 2019,
  10.1049/iet-pel.2019.0037; IEEE TIA 10.1109/TIA.2019.2951510). PFC chargers: THDi < 10 %, PF > 0.95 (vendor datasheet,
  Tier C). Charger technology decides; no Indian field DT-overheating case found.

**Heat resilience (H7)**
- Lucknow City Heat Wave Action Plan (LMC/UPSDMA), NDMA Cooling Centre Guidelines, IMD heat-wave FAQ ("power outages are
  triggered by … air-conditioning during heat waves"). May 2026 heatwave: >270 GW national demand, deficits (Reuters, C).
- No causal Indian outage→mortality effect size; no verified machine-readable IMD alert API.

**Swap stations (H8)**: India >3,000 stations (CEEW 2026); Battery Smart reports 150th Lucknow station (Tier C); no public
station kW / inventory / smart-charging evidence. National policy still a draft (NITI).

**Informal charging (H6)**: Delhi DISCOM estimate ~₹120 crore/yr losses (PTI, C); >60 % of Delhi e-rickshaws involved in
theft (press). No UP figure.

## Simulator-relevant proxies (report B)

| Parameter | Value | Geography / n | Tier | Implication for our config |
|---|---|---|---|---|
| Household summer **night** load | Gonda **0.45** kW/HH, Kanpur Rural **0.35** (winter 0.15 / 0.06) | UP rural, n = 12 / 10 (Prayas eMARC, 2018–20) | B | Sanity check for our calibrated household load; eMARC 15-min data downloadable (Harvard Dataverse) → **calibrate load shapes** |
| Pune summer late-night | 0.35 kW/HH all; **0.60** AC households | n = 42 / 14 | B | AC-household shape proxy |
| AC ownership | urban **17 %**, rural **4 %**, Composite zone (incl. UP) **14 %** | BEE/CLASP 2024, 4,321 HH | A | ⚠ **Our DT-REF has ~38 % AC households (90 + 30 of 315) — likely 2–3× too high**; cooler ownership Composite **19 %** |
| AC switch-on behaviour | probability rises above ~**28 °C** night temperature | Pune AC HH (Prayas) | B | Cooling threshold prior (we use 26 °C) |
| Lead-acid e-rickshaw charge duration | **8–10 h** | NW Delhi field survey 2019 (IJST, A) | A | Consistent with overnight sessions |
| E-rickshaw chemistry | "mostly lead-acid" | Amritsar (CEEW 2025) | B | Supports legacy-charger PQ scenario |
| Community water pumps | **2 × 5 HP** serving 3 villages / 213 connections | Jharkhand (govt/WSP) | A | Our 4 × 3.7 kW (5 HP) plausible |
| Outage shape (ESMI UP 2016–19) | rural > 240 min/day, ~90 min in 17–23 h; Lucknow 12 min in 17–23 h; 37 % of outages > 3 h, 33 % 1–3 h | 163 UP sites, 1-min | B | Use for **timing/duration shape**, scale level to current supply hours |
| Supply hours FY2024-25 | rural **22.6** h/day, urban **23.4** | India (PIB/MoP) | A | Current level anchor (~84 / 36 min/day outage) |
| Smart DT meters (RDSS) | **12.56 lakh** installed by Dec 2025 | India (MoP AR 2025-26) | A | DT data exist operationally — shadow-pilot argument |
| DT-meter RDSS award rate | median **₹28,954** (₹15,962–51,660) | 37 DISCOMs (Prayas) | B | TOTEX envelope, not hardware CAPEX |
| DT-level storage precedent | TPDDL Rani Bagh **150 kW / 528 kWh**; 20 kW / 20 kWh pole-mounted | Delhi | B | Our 100 kWh critical-bus BESS is in range; cite precedent |
| Managed EV charging precedent | BYPL SCADA-integrated station, 5 EVs | Delhi | B | Precedent for direct control |
| UP DT failures (press) | ≥100 kVA: 4,009 → 2,709 (2024 vs 2025) | UP, no denominator | C | Do not convert to rates |

Still **no reliable source**: e-rickshaw charge-start histogram, charger kW / kWh-day distributions, home/yard share,
UP SAIFI/SAIDI 2022–26, UP DT failure rate with denominator, DT peak-loading distribution, shop loads, pump schedules,
small LFP ₹/kWh, 200 kVA DT cost.

## Datasets to fetch (ranked)
1. **Prayas eMARC** (Harvard Dataverse via Prayas page): 115 HH, 1-min → 15-min, incl. **Gonda (12) and Kanpur Rural (10), UP**.
2. **Prayas ESMI** minute-wise voltage/outage (WatchYourPower / Harvard Dataverse DOI 10.7910/DVN/CLLZZM): 163 UP sites.
3. UPPTCL daily max/min demand with timestamps (HTML) — peak-time prior (~21–23 h IST).
4. NITI ICED hourly state load curve — export not verified.

## Pilot-partner leads
MVVNL/UPPCL (Lucknow — read-only DT + feeder stream, no control path), TPDDL (DT storage, DR), BYPL/BSES (managed EV
charging), Prayas (data partner), CEEW mobility (charging-diary design), ISGF (convenor).
