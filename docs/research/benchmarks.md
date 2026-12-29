# Public benchmarks DT Guardian can credibly compete on (issue #114)

Verification pass 2026-10-21. Scope: which public benchmarks, datasets or validation sets DT Guardian (one 200 kVA distribution transformer, thermal twin IS 2026-7, quantile LightGBM + conformal forecaster, 96-step MILP dispatch) can use, and what a "win" would mean on each.

**How this was verified.** Every row was checked against the arXiv page, repository, publisher or data page through WebSearch/WebFetch on 2026-10-21, not from memory. Where a PDF could not be fetched as text (binary PDF responses for Gym-ANM, SustainGym, Informer PDF, EV2Gym PDF), numbers come from the HTML version or the text extraction of a fetcher and are marked **[extracted, re-check in PDF before citing]**. Search-engine summaries used only to point to a source are marked **[search summary]**. Items I could not confirm are marked **unverified**. No upstream repository, issue or PR was touched.

---

## 1. Go / no-go table

| # | Candidate | Verdict | One-line reason | Effort |
|---|---|---|---|---|
| 1 | EV2Gym (arXiv:2404.01849; MIT code) | ✅ go | EV charging with a per-transformer kW limit, 15-min steps, published baseline tables (Tables VI, VII), pip-installable | M |
| 2 | EV2Gym PI-TD3 voltage variant (arXiv:2510.12335; Applied Energy 2026) | ⚠ partial | Published EV + distribution-voltage table (Table II), but no transformer thermal or kW limit stated; code licence unstated | M |
| 3 | IEEE PES European LV Test Feeder (2015) | ✅ go (validation) | Public LV network with quasi-static time series; use to check the voltage proxy against OpenDSS; no leaderboard | S–M |
| 4 | GEFCom2014 load track (pinball, 99 quantiles) | ⚠ partial | Published per-method average pinball (Table 4: Lasso 7.44); compares only the forecaster, on an anonymous US utility | S |
| 5 | ETT / ETDataset (Informer) | ⚠ partial | Oil temperature target with six load features, no ambient; published point MSE/MAE only; not pinball | S |
| 6 | SustainGym EVChargingEnv (NeurIPS 2023 D&B; CC BY 4.0) | ⚠ partial | EV environment exists; transformer limit, time step and baseline numbers not verified | M |
| 7 | CityLearn v3 and CityLearn challenges (MIT) | ❌ no-go (leaderboard) / ⚠ EV cross-check | 2023 challenge: synthetic six-building US homes, no EVs, no transformer, metric undocumented; no 2025–26 challenge found | M |
| 8 | gym-anm / ANM6-Easy (MIT) | ⚠ partial (low value) | Six-bus toy with a transformer power rating (not thermal); published returns exist; use only as a controller unit test | S |
| 9 | RL-ADN (Energy and AI 2025; arXiv:2408.03685) | ⚠ partial | Battery dispatch in active distribution networks; licence not stated; abstract-only numbers | M |
| 10 | PowerGridworld (NREL; BSD-3) | ❌ no-go | A framework for building multi-agent environments, not a benchmark; no published baselines or transformer/EV model on its page | – |
| 11 | Grid2Op / L2RPN and RL2Grid (arXiv:2503.23101) | ❌ no-go | Transmission-scale grids (bus14/36/118), survival metric, 5-min steps; no transformer thermal, EV or battery scope | – |
| 12 | ACN-Data and ACN-Sim (Caltech) | ⚠ partial | Real US workplace EV sessions; licence not stated; a data source for EV arrivals, not a benchmark | S |
| 13 | SSEN Smart Meter LV Feeder Usage | ⚠ partial | Real half-hourly feeder aggregates, but the licence is contradictory and it has no transformer temperature | S |
| 14 | UKPN Low Carbon London (London Datastore; CC BY) | ✅ go (data) | Real half-hourly household load shapes plus a dynamic time-of-use trial; not transformer-level | S |
| 15 | Angus et al. DTR (EPSR 262:113545; arXiv:2603.11905) | ❌ no-go (benchmark) / ⚠ claim comparator | 644 UK LV transformers, 10–12% headroom vs static; no data or code released; CC BY-NC-ND | – |
| 16 | Daminov et al. 2021 (Energies 14(5):1378) | ❌ no-go | Method paper on a Grenoble case; no public data | – |
| 17 | India DT datasets (AIKosh) | ❌ no-go | Only synthetic DT overload data (uses the same IEEE C57.91 physics as our twin, so circular) or monthly administrative data; no measured Indian DT benchmark found | – |
| 18 | GEFCom2017 hierarchical | ❌ no-go | ISO New England and 161 delivery points; not transformer-level | – |
| 19 | Chargax (arXiv:2507.01522; CC BY-NC-SA) | ❌ no-go (for grid claims) | JAX EV-station simulator for speed; no grid or transformer model stated | – |
| 20 | HetGPS (arXiv:2608.00679; submitted 1 Aug 2026) | ⚠ watch | EV multi-agent RL on five nested distribution networks with transformer systems; no code; abstract only | – |

---

## 2. Candidate details

### 2.1 EV2Gym (go)

- **Name and URLs.** "EV2Gym: A Flexible V2G Simulator for EV Smart Charging Research and Benchmarking", Orfanoudakis, Diaz-Londono, Yılmaz, Palensky, Vergara. arXiv:2404.01849 (https://arxiv.org/abs/2404.01849; submitted 2 Apr 2024). Code: https://github.com/StavrosOrf/EV2Gym (also https://github.com/distributionnetworksTUDelft/EV2Gym per the paper). Package: https://pypi.org/project/ev2gym. Journal version: IEEE TIS, 26(2), 2410–2421 [search summary; DOI 10.1109/TITS.2024.3510945 listed on the arXiv page].
- **What it measures.** Profit (€), user satisfaction ε_usr (%), tracking error, energy charged and discharged, **transformer overload (kWh)**, battery degradation Q_lost, execution time.
- **Environment relevant to us.** Power transformer with a power limit that includes EV charging, inflexible loads, PV and demand-response reduction (paper section on transformer model). **Overloads are recorded, not curtailed** (metric "Transformer Overload (kWh)"); chargers scale their own current, not the transformer. Transformer limit is a kW value, not a thermal model. Repo example config: `transformer max_power: 200` (kW), `timescale: 15`, `simulation_length: 96` (24 h at 15 min). Paper case studies: 15-min steps, 85 steps. Demand-response events are announced about 15 min ahead. Scenario types: public, private, workplace. Inflexible loads from Pecan Street (randomised), PV from Renewables.ninja (randomised), prices ENTSO-E day-ahead (NL), EV specs RVO-NL, EV behaviour ElaadNL. **No stationary battery, no PV-plus-battery site, no India-specific data.**
- **Licence.** Code: MIT (repo README). Paper: CC BY 4.0 (arXiv page). Data licences of Pecan Street, Renewables.ninja and ElaadNL are not checked (see section 5).
- **Get it.** `pip install ev2gym` (PyPI, offline-installable from wheels). Gym id `EV2Gym-v1`. Baselines in repo: heuristics (`ChargeAsFastAsPossible`), MPC oracle `V2GProfitMaxOracle`, Gurobi models under `ev2gym/baselines/gurobi_models/`, and SB3/sb3-contrib RL (DDPG, PPO, TQC, RecurrentPPO). **Gurobi is a commercial solver with a licence; check before reusing the MPC oracle or substitute HiGHS.** Repo stars and PyPI version were not stable across sources; the repo page showed no tagged releases.
- **Published baselines [extracted, re-check in PDF before citing].**
  - Table VI, PST problem, 20 chargers, mean of 100 runs: AFAP energy charged 288 kWh, ε_usr 100%, reward −18.2×10³; RR 276 kWh, 99%, −2.0×10³; SAC 281 kWh, 99%, −13.8×10³; TQC 252 kWh, 96%, −17.4×10³; Optimal (oracle) 287 kWh, 100%, −0.6×10³.
  - Table VII, V2G profit with loads, 10 chargers, mean of 100 runs. Columns: Profit/Costs €, ε_usr %, Transformer Overload kWh. AFAP −23.4 / 100 / 138; ALAP −25.2 / 100 / 106; RR −22.6 / 99 / 11; ARS 17.7 / 53 / 36; DDPG 25.3 / 44 / 43; PPO 23.7 / 46 / 37; TD3 31.1 / 38 / 74; TQC 1.9 / 72 / 35; TRPO 13.5 / 57 / 7; MPC 17.8 / 76 / 183; Optimal 3.7 / 100 / 4.
  - **Caveat on Table VII.** The Optimal oracle has the lowest overload (4 kWh) but a profit (3.7) below DDPG (25.3). The "Profits/Costs" sign convention is not defined in the text. This must be checked in the PDF before any profit comparison is made.
- **Leaderboard.** None found.
- **Effort: M.** Map our 15-min, 96-step MILP dispatch onto the Gym step loop; use their transformer kW trace as input; compute our hot-spot and ageing metrics post hoc from the same loading trace (the simulator does not output them, so hot-spot is our own metric, not theirs). Heavy scenario sweeps go to Kaggle per the repo rules.
- **What a win means.** On identical scenarios, seeds and the same kW limit, a win on **transformer overload kWh and user satisfaction** against their rerun baselines is a fair, reproducible comparison. A win on profit is not like-for-like unless our objective is the same. It is **not** a state-of-the-art or leaderboard claim, and a hot-spot improvement can only be claimed against our own rerun thermal model.
- **Verdict: ✅ go.** Best fit found: EV load, a transformer limit, 15-min steps, a 96-step horizon, MIT code and published numbers.

### 2.2 EV2Gym PI-TD3 voltage variant (partial)

- **Name and URLs.** "Physics-Informed Reinforcement Learning for Large-Scale EV Smart Charging Considering Distribution Network Voltage Constraints", Orfanoudakis, Oliehoek, Palensky, Vergara. arXiv:2510.12335 (https://arxiv.org/abs/2510.12335; v2 22 Oct 2025 per fetch). Journal: Applied Energy 421:128224 (2026), DOI 10.1016/j.apenergy.2026.128224 [search summary, TU Delft record]. Code: https://github.com/StavrosOrf/EV2Gym_PI-TD3 and https://github.com/distributionnetworksTUDelft/EV2Gym_PI-TD3 (footnote in paper).
- **What it measures.** Costs (€), user satisfaction (ratio of departure SoC to target), total voltage violations per bus and per step, voltage violation (p.u.), energy charged and discharged, step time.
- **Environment.** Modified IEEE 34-bus network, 150 chargers (4–5 V2G chargers per bus), 50 evaluation scenarios, voltage limits 0.95–1.05 p.u., **15-min steps, 300 steps per scenario**. IEEE 123-bus with 500 EVs, 50 scenarios (figures only, no printed values). **Transformer loading limit: not stated. Stationary battery: not mentioned. PV: bus injection, capacity not given.** Sec. IV-F says load scaling 0.5–1.25×; the Figure 6 caption says 0.5–1.5× (internal inconsistency).
- **Baselines [extracted, re-check in PDF].** CAFAP (charge at max rate on arrival), No Charging, model-free SAC, PPO and TD3, MPC oracle with perfect future knowledge (upper bound, not feasible in practice), and PI-TD3.
- **Published results, Table II (IEEE 34-bus, 150 EVs).** PI-TD3: Costs −2025 ± 1314 €, user sat 95.6 ± 3.6%, total V.V. per bus 104.2, per step 25.3, voltage violation −0.364. TD3: −1900 €, 90.2%, 127.8, 30.0. MPC oracle: −1640 €, 99.9%, 98.7, 24.3. CAFAP: −2545 €, 100%, 169.5, 36.5.
  - Text claims "20%" lower per-bus violations than TD3; from the table it is 104.2 vs 127.8, about 18%. Cost sign convention undefined.
- **Licence.** Paper CC BY 4.0. Code licence not stated in the fetched text.
- **Effort: M.** Only useful after 2.1 is running, and it needs our voltage proxy (see 2.3).
- **What a win means.** A fair comparison only on their 34-bus setup with their voltage limits. Our current objective has no voltage term, so this is a secondary benchmark for a voltage-aware variant.
- **Verdict: ⚠ partial.**

### 2.3 IEEE PES European LV Test Feeder (go, validation)

- **Name and URLs.** "European Low Voltage Test Feeder", IEEE PES Distribution Test Feeder Working Group, 2015 cases. Resources page: https://cmte.ieee.org/pes-testfeeders/resources. Zip: https://cmte.ieee.org/pes-testfeeders/wp-content/uploads/sites/167/2017/08/European_LV_Test_Feeder_v2.zip.
- **What it is.** An LV network model with quasi-static time-series simulation. The page names `Load_profile_2.csv`, corrected on 24 Feb 2016. **The OpenDSS files were not confirmed inside this zip** (the EPRI IEEETestCases folder mirrors OpenDSS versions of the IEEE feeders [EPRI OpenDSS examples page, search summary]).
- **Related.** A reduced electrically equivalent model: original 906 buses (55 loaded), 116-bus equivalent with the same results and 80% less computation [abstract, search summary]; data at https://ieee-dataport.org/node/3326. A real European LV urban network (10,290 nodes) on Mendeley Data, with MATLAB functions that build an OpenDSS model: https://data.mendeley.com/datasets/685vgp64sm (licence not checked).
- **Licence.** None stated on the IEEE page. Treat as "no licence given; cite and ask".
- **Effort: S–M.** Run the voltage proxy and the dispatch on the feeder and compare with OpenDSS/pandapower load flow. This is the Gemini S12 action (#47/#48).
- **What a win means.** Not a win condition. It is credibility that the voltage proxy matches a standard network solver.
- **Verdict: ✅ go (validation).**

### 2.4 GEFCom2014 load track (partial)

- **Name and URLs.** Hong, Pinson, Fan, Zareipour, Troccoli, Hyndman, "Probabilistic energy forecasting: Global Energy Forecasting Competition 2014 and beyond", International Journal of Forecasting 32(3), 896–913, DOI 10.1016/j.ijforecast.2016.02.001 (Crossref record fetched; the DOI resolution itself was not tested). Data: author-hosted zip linked from http://blog.drhongtao.com (blog page: https://blog.drhongtao.com/2017/03/gefcom2014-load-forecasting-data.html), Dropbox https://www.dropbox.com/s/pqenrr2mcvl0hk9/GEFCom2014.zip?dl=0 (not reachability-tested).
- **What it measures.** Probabilistic hourly load forecasts, one month ahead, rolling. Score = pinball loss averaged over 99 quantiles [Lasso arXiv 1603.01376 and KQR arXiv 2408.04405 text].
- **Environment.** Hourly load of an anonymous US utility (per the blog and paper summaries; the paper text itself was not read). **Not a transformer.** Temperature from 25 weather stations (no geography). GEFCom2014-E was built from ISO New England data and is not independent of ISO-NE data; do not combine the two.
- **Published numbers [extracted from Lasso arXiv 1603.01376, Table 4, "Average" row, GEFCom2014-L, 12 monthly results in 2011].** Lasso (proposed) 7.44; Vanilla 8.05; Recency 7.95; BL (Bidong Liu's entry) 8.94; Vanilla-5Y 8.32. The paper says Liu's entry ranked "top 8"; the winner's score was **not found**.
- **Discrepancy.** The Lasso paper reports 12 monthly results; the Hong blog says the load track had 15 rounds. Not resolved. Cite the paper's own table.
- **Licence.** None stated on the blog or in the search results; cite the paper, as the organiser requests.
- **Effort: S.** Run our quantile LightGBM and conformal forecaster on the 12 or 15 tasks and compare the average pinball loss with the table values.
- **What a win means.** Beating 7.44 says our forecaster is competitive as a probabilistic model on a different series. It is **not** a transformer result and must not be presented as one.
- **Verdict: ⚠ partial** (forecaster calibration only).

### 2.5 ETT / ETDataset (partial)

- **Name and URLs.** ETDataset, https://github.com/zhouhaoyi/ETDataset. Informer: Zhou et al., AAAI 2021, arXiv:2012.07436 (https://arxiv.org/abs/2012.07436; revised 28 Mar 2021, "to appear in AAAI2021").
- **What it measures.** Forecasts of oil temperature (OT) from load features. Point metrics only (MSE, MAE) in the Informer paper.
- **Environment.** ETT-small: ETTh1/ETTh2 (hourly) and ETTm1/ETTm2 (15-min), two transformers at two stations, 2016-07 to 2018-07. Columns: `date, HUFL, HULL, MUFL, MULL, LUFL, LULL, OT`. Split 12/4/4 months. **No ambient temperature, no winding hot-spot, no transformer kVA rating in the fetched text.** Source: two counties in an unnamed Chinese province; no utility named. Whether these are distribution units is **not stated** in the fetched text; do not present them as distribution transformers.
- **Licence.** Repo LICENSE not shown in the fetch. Hugging Face loader lists CC BY 4.0 [search summary]. Confirm before reuse.
- **Published numbers [extracted, re-check in PDF].** Informer Table 1 (univariate MSE/MAE): ETTh1 h=24 0.098/0.247; h=168 0.183/0.346; h=720 0.269/0.435. ETTm1 h=96 0.194/0.372; h=672 0.512/0.644. Table 2 (multivariate): ETTh1 h=24 0.577/0.549; h=720 1.215/0.896.
- **Effort: S.** Useful as a sanity check of the thermal twin's OT response to load, and as a point-forecast comparison.
- **What a win means.** The metrics are point MSE/MAE, not pinball or coverage, so our probabilistic forecaster cannot be ranked on them without a rerun. OT is top-oil-like but is not the hot-spot our safety rules use. No ambient input means the twin's ambient term cannot be validated on this data.
- **Verdict: ⚠ partial** (thermal-twin sanity check, not a benchmark).

### 2.6 SustainGym (partial, details unverified)

- **Name and URLs.** Yeh, Li, Datta, Arroyo, Christianson, Zhang, Chen, Hosseini, Golmohammadi, Shi, Yue, Wierman, "SustainGym: Reinforcement Learning Environments for Sustainable Energy Systems", NeurIPS 2023 Datasets and Benchmarks (https://papers.neurips.cc/paper_files/paper/2023/hash/ba74855789913e5ed36f87288af79e5b-Abstract-Datasets_and_Benchmarks.html). **No arXiv ID was found.** Repo: https://github.com/chrisyeh96/sustaingym (72 stars at fetch; no releases listed). Docs: https://chrisyeh96.github.io/sustaingym/.
- **Environments (docs page).** EVChargingEnv, ElectricityMarketEnv, DatacenterEnv, CogenEnv, BuildingEnv. The 2022 NeurIPS version had only the EV-fleet and battery-bidding environments [search summary].
- **Environment details.** The EV environment reportedly draws on ACN-Data [search summary, not confirmed in the env docs]. **Time step, episode length, action space, transformer or site power limit, and baseline numbers were not retrieved** (the PDF was binary; the EVChargingEnv docs page was not reached).
- **Licence.** CC BY 4.0 (repo README).
- **Get it.** Gymnasium and PettingZoo APIs; installable from PyPI (`sustaingym`, version 0.1.4 seen in search).
- **Effort: M** (after reading the EV env source).
- **What a win means.** An RL baseline comparison on a generic EV task. No grid-constraint claim is supported by what we verified.
- **Verdict: ⚠ partial, unverified.** Re-check the EVChargingEnv source before any claim.

### 2.7 CityLearn v3 and CityLearn challenges (no-go for leaderboards)

- **Name and URLs.** CityLearn: https://github.com/intelligent-environments-lab/CityLearn (MIT; 652 stars; `pip install citylearn`). Challenge: https://www.aicrowd.com/challenges/neurips-2023-citylearn-challenge (leaderboard https://www.aicrowd.com/challenges/neurips-2023-citylearn-challenge/leaderboards). v3 paper seen in search: arXiv:2609.21570 (not fetched).
- **Environment relevance.** CityLearn v3 README lists "EVs" among assets; example dataset `citylearn_challenge_2022_phase_all_plus_evs`; KPI `electrical_service_phase_violations`; "flexible loads with electrical limits". **Time step not specified; no transformer thermal model; dataset licences not stated; datasets download on first use.**
- **2023 challenge (only one listed).** Synthetic six-building single-family neighbourhood in an undisclosed US location (NREL End-Use Load Profiles). Each building: heat pump, electric heater, DHW tank, battery, PV. **No EVs, no electrical service limit.** Forecasting and Control tracks, Phase II 19 Sep–15 Nov 2023, prizes $1,000 / $800 / $700. Public leaderboard top scores 44.000 / 45.000 / 46.000. **The metric name and direction are not stated** on the page (lower-is-better is an inference). No Phase/leaderboard table with a documented metric was reached.
- **2025/26 challenge.** None found. A LinkedIn post mentioning an IEA EBC Annex 96 exercise was found but is undated and unverified.
- **Licence.** MIT (CityLearn repo).
- **Effort: M** if used as an EV cross-check.
- **What a win means.** Not comparable to our transformer objective. A leaderboard rank would be an unsafe claim.
- **Verdict: ❌ no-go for leaderboard; ⚠ for an EV cross-check of the v3 framework only.**

### 2.8 gym-anm / ANM6-Easy (partial, low value)

- **Name and URLs.** Henry and Ernst, "Gym-ANM: Reinforcement Learning Environments for Active Network Management Tasks in Electricity Distribution Systems", arXiv:2103.07932 (https://arxiv.org/abs/2103.07932); software paper arXiv:2105.08846. Repo: https://github.com/robinhenry/gym-anm (MIT; 175 stars; PyPI `gym-anm`, Python 3.10+).
- **Environment.** ANM6-Easy: six buses; three passive loads, two renewable generators, one distributed storage (DES), one fossil slack generator, one HV-LV transformer. **Δt = 0.25 h (15 min).** Thermal ratings: "transmission links have power ratings to prevent lines and transformers from overheating" (power rating, not a thermal model). Evaluation rollouts T = 3000 steps. Only ANM6-Easy was seen in the fetched text; ANM6-Medium/Hard not confirmed.
- **Published numbers [extracted from arxiv.org/html/2103.07932; table number not identified; discounted return, 5 seeds for RL].** PPO −93.6 ± 15.3; SAC −56.1 ± 26.8; MPC-16 with constant forecast −129.1 ± 0.4; MPC-32 with perfect forecast −14.7 ± 0.2.
- **Effort: S.** Use as a controller correctness test.
- **What a win means.** A win on a six-bus toy shows nothing about a transformer's hot spot or EV fleet, and the paper itself positions it as an entry environment.
- **Verdict: ⚠ partial (low value).**

### 2.9 RL-ADN (partial)

- **Name and URLs.** Hou, Gao, Xia, Salazar Duque, Palensky, Vergara, "RL-ADN: A High-Performance Deep Reinforcement Learning Environment for Optimal Energy Storage Systems Dispatch in Active Distribution Networks", arXiv:2408.03685 (https://arxiv.org/abs/2408.03685; Aug 2024). Published: Energy and AI 19, 100457 (2025), DOI 10.1016/j.egyai.2024.100457 [search summary]. Code: https://github.com/ShengrenHou/RL-ADN and https://github.com/distributionnetworksTUDelft/RL-ADN; PyPI `RL-ADN` [search summary].
- **Scope.** DRL-based energy storage dispatch in active distribution networks; GMC (Gaussian Mixture Model and Copula) data augmentation; fast power flow (Laurent solver; Tensor Power Flow in the published version); four DRL algorithms plus a model-based baseline with perfect forecasts [abstract]. The abstract claims a tenfold training speed-up. **Test cases, time step, transformer loading and EV modelling were not in the fetched abstract.** No table numbers retrieved.
- **Licence.** Not stated for the software in the fetched text; the arXiv licence is non-exclusive.
- **Effort: M.**
- **What a win means.** A battery-dispatch comparison in a distribution network. Not an EV or transformer-thermal result.
- **Verdict: ⚠ partial.** Read the full text and check the licence before use.

### 2.10 PowerGridworld (no-go)

- **Name and URLs.** Biagioni, Zhang, Wald, Vaidhynathan, Chintala, King, Zamzam, "PowerGridworld: A Framework for Multi-Agent Reinforcement Learning in Power Systems", arXiv:2111.05969, e-Energy 2022. Repo: https://github.com/NREL/PowerGridworld (now NatLabRockies/PowerGridworld).
- **What it is.** A tool for building multi-agent Gym environments for "heterogeneous (composite, multidevice) power systems". Two case studies with MADDPG and RLlib PPO.
- **Licence.** BSD-3-Clause (repo sidebar).
- **Published baselines.** None on the repo page; no grid limits, transformer, EV or battery model stated on the page.
- **Verdict: ❌ no-go as a benchmark.** It is a framework; a win would be against nothing published.

### 2.11 Grid2Op / L2RPN and RL2Grid (no-go)

- **Name and URLs.** Grid2Op: https://github.com/Grid2Op/grid2op (MPL-2.0; 480 stars; `pip install grid2op`; PandaPower backend; L2RPN competition series at https://l2rpn.chalearn.org/). RL2Grid: Marchesini, Donnot, Crozier, Dytham, Merz, Schewe, Westerbeck, Wu, Marot, Donti, arXiv:2503.23101; code https://github.com/emarche/RL2Grid (code licence not stated; paper CC BY 4.0).
- **Grid level.** Transmission-style benchmark grids bus14, bus36, bus118 (14, 36, 118 substations), designed with TSOs. The paper does not say "transmission" in so many words but is framed around TSO operations.
- **Time step and metric.** 5 min; about 8,000 steps per monthly episode; survival rate.
- **Published numbers [extracted from arxiv.org/html/2503.23101].** Table 2 (topological actions, difficulty 0): bus14 PPO with heuristics 0.99, PPO with recovery 0.97, vanilla PPO 0.74, idle 0.18, MILP 0.06; bus36-MO-v0 best PPO with recovery 0.29; bus118-MOB-v0 best 0.28. Table 3 (redispatching) lists PPO 0.17 on bus14.
- **Verdict: ❌ no-go.** No transformer thermal, EV or battery scope, and transmission-scale line-overload survival is a different problem. Claiming a rank here would be a credibility trap.

### 2.12 ACN-Data and ACN-Sim (partial)

- **Name and URLs.** ACN-Data: https://ev.caltech.edu/dataset (Caltech Adaptive Charging Network); ACN-Sim and acnportal: https://pypi.org/project/acnportal and https://acnportal.readthedocs.io. Background paper arXiv:2012.02809 appeared in search; not fetched.
- **Content.** Workplace EV charging sessions at three sites: Caltech (54 EVSEs), JPL (50), Office 1 (8) [dataset page]. Session counts were reported as ">30,000" in 2019 and ">80,000" in a later thesis [search summary]. Web download as JSON; REST API needs a free key from registration. The page asks for citation; **no licence or commercial-use statement** on the page.
- **Simulator.** ACN-Sim per the docs: integrates with MATPOWER, pandapower, OpenDSS and OpenAI Gym [search summary]. Transformer modelling not verified.
- **Verdict: ⚠ partial.** Good real EV-arrival source for scenarios; not a benchmark; US sites; licence to confirm.

### 2.13 SSEN Smart Meter LV Feeder Usage (partial)

- **Name and URLs.** https://data.ssen.co.uk/dataset/127bc139-0f47-499b-b6d7-19d66cdaf595 (also data-api.ssen.co.uk). Terms: https://data.ssen.co.uk/terms-and-conditions.
- **Content.** Half-hourly consumption per LV feeder from smart meters, aggregated to at least 5 properties; SEPD and SHEPD licence areas; updated daily [listing].
- **Licence conflict.** The portal asset page shows **"No License"**; SSEN's general terms say the asset licence applies and that SSEN uses CC BY 4.0 for open data; Open Net Zero lists CC BY 4.0; SDRUK lists access tier "Open". **Resolve in writing with data@ssen.co.uk before use.**
- **Limits.** No transformer temperature, no EV, no DT-level topology. Use only as real feeder-aggregate load shape. Disclaimer: "provided as-is"; known and unknown issues in the data.
- **Verdict: ⚠ partial.** Also the "Weave" cross-DNO aggregate (about 100,000 LV feeders, GeoParquet) has no licence stated.

### 2.14 UKPN Low Carbon London (go, data)

- **Name and URLs.** "SmartMeter Energy Consumption Data in London Households", London Datastore https://data.london.gov.uk/dataset/smartmeter-energy-consumption-data-in-london-households-vqm0d (publisher UK Power Networks).
- **Content.** Half-hourly consumption, 5,567 London households, Nov 2011 to Feb 2014. Zips: 764.54 MB (about 10 GB unzipped, about 167 million rows) and a 168-file split of 758.86 MB; tariffs XLSX (239.63 kB). A dynamic time-of-use pricing trial subgroup of about 1,100 households in 2013 [search summary].
- **Licence.** "Creative Commons Attribution" per the London Datastore page. The UK Data Service version of the survey-linked dataset is a different, more restrictive licence (search summary; DOI 10.5255/UKDA-SN-7857-2); do not assume CC BY applies to it.
- **Use.** Household load shapes; tariff-response baseline for behavioural DR. **Not transformer-level.**
- **Verdict: ✅ go (data).**

### 2.15 Angus et al. risk-based DTR (no-go as benchmark; claim comparator)

- **Name and URLs.** Angus, Browell, Greenwood, Deakin, "Risk-based dynamic thermal rating in distribution transformers via probabilistic forecasting", Electric Power Systems Research 262:113545 (2027 issue; online 2026), DOI 10.1016/j.epsr.2026.113545. **Preprint: arXiv:2603.11905** (https://arxiv.org/abs/2603.11905; submitted to PSCC 2026; posted 12 Mar 2026; eess.SY).
- **Correction.** An earlier landscape note (S8) says arXiv:2603.11905 "did not resolve in the arXiv API at access time". It resolves now and is the preprint of the same paper.
- **What it reports.** Clustered quantile regression for the day-ahead scale factor maximising DTR; trained on **644 UK LV transformers**; **10–12% additional capacity versus static settings**; hot-spot risk matches the chosen percentile including under realistic temperature forecast errors [abstract]. Baseline is "static settings" only. No table numbers in the fetched abstract.
- **Data and code.** No data availability statement or code found on the page.
- **Licence.** **CC BY-NC-ND 4.0** (per the arXiv link). No derivatives and non-commercial only: we may cite and compare headline results, not redistribute or adapt their model.
- **Verdict: ❌ no-go as a benchmark. ⚠ as a comparator** for a headroom claim, only if our headroom metric is defined against static settings in the same way.

### 2.16 Daminov et al. 2021 (no-go)

- **Name and URLs.** Daminov, Rigo-Mariani, Caire, Prokhorov, Alvarez-Hérault, "Demand Response Coupled with Dynamic Thermal Rating for Increased Transformer Reserve and Lifetime", Energies 14(5):1378, DOI 10.3390/en14051378, https://www.mdpi.com/1996-1073/14/5/1378 (MDPI full text read).
- **What it reports.** DR plus IEC 60076-7 thermal model planning; 75% reserve for about 1% annual energy curtailed; Grenoble case of 2 × 500 kVA ONAN and a 100-house profile.
- **Data.** None public found.
- **Verdict: ❌ no-go as benchmark.** Method reference only.

### 2.17 India DT datasets (no-go)

- **AIKosh, Distribution Transformer Overload Aging Risk Prognosis for Agricultural Feeders**, https://aikosh.indiaai.gov.in/home/datasets/details/distribution_transformer_overload_aging_risk_prognosis_for_agricultural_feeders.html. Licence CC BY 4.0. 40 transformers, 16–100 kVA, 45 days, hourly per metadata (frequency field says "Static"; conflict noted). **Synthetic**, generated with IEEE C57.91-2011 thermal-aging equations and literature-informed load and weather generators. Source: Symbiosis Skills and Professional University. 10 downloads. **Verdict: ❌ as validation**: the same physics as our twin, so agreement is circular. Usable only as a pipeline test.
- **AIKosh, Network-Based Anomaly Detection Dataset (Odisha).** Monthly feeder and DT data, 11 months; no load curves (per listing); 0 downloads. ❌ for dispatch.
- **RDSS smart-metering listings (Goa, Kerala, Tripura, etc.).** Administrative counts, no meter readings. ❌.
- **Context.** A CEA-based article reports only 42% of India's distribution transformers metered as of 31 Mar 2024 [tndindia.com, second-hand; CEA report not fetched].
- **Verdict: ❌ no-go.** No open, measured DT-level Indian benchmark was found. We make no claim either way.

### 2.18 GEFCom2017 hierarchical (no-go)

- **Name and URLs.** Hong, Xie, Black, "Global energy forecasting competition 2017: Hierarchical probabilistic load forecasting", International Journal of Forecasting 35(4), 1389–1399, DOI 10.1016/j.ijforecast.2019.02.006 (paper paywalled; search summary). Data: author blog link (not fetched).
- **Content.** Qualifying match for ISO New England; final match for 161 delivery points; hierarchical with more than two levels; real-time ex-ante forecasts.
- **Verdict: ❌ no-go** for DT Guardian. Only relevant if we later do hierarchical reconciliation, which is out of scope.

### 2.19 Chargax (no-go for grid claims)

- **Name and URLs.** Ponse, Kleuker, Plaat, Moerland, "Chargax: A JAX Accelerated EV Charging Simulator", arXiv:2507.01522 (submitted 2 Jul 2025; RLC 2025).
- **Content.** JAX-based EV charging-station simulator; claimed speed-up of over 100×–1000× over existing environments. **No transformer or grid model, time step or baselines named** on the abstract page. Says scenarios are "based on real data" but names no dataset.
- **Licence.** **CC BY-NC-SA 4.0** (non-commercial, share-alike).
- **Code URL.** Not given on the page.
- **Verdict: ❌ no-go for grid claims.** A speed reference only.

### 2.20 HetGPS (watch)

- **Name and URLs.** Wang, Nimalsiri, Xia, Wang, Halgamuge, "HetGPS: Scalable Graph Multi-Agent Reinforcement Learning with Physics-Anchored Adaptive Safety for EV Charging", arXiv:2608.00679 (submitted 1 Aug 2026, v1 only; CC BY 4.0).
- **Content (abstract).** Five nested distribution networks with 200 to 3,218 EVs, plus 8-, 16- and 32-transformer systems; metric bus-step voltage violations (no filter 3.93–7.74%; with Adaptive Authority 0.52–3.44%); departure success 99.06–100%; zero-shot transfer to 16- and 32-transformer systems with 0.57–0.75% violations. Baselines: no filter, fixed-authority projection, centralised SAC.
- **Gaps.** No code URL; no time step; no IEEE feeder or transformer-limit definition in the abstract; no table numbers.
- **Verdict: ⚠ watch.** Too new, with no code, to be a baseline yet.

### 2.21 Other items seen but not verified

- Emission-aware RL for EV charging, arXiv:2605.24543 (appeared in search; not fetched).
- EVLearn (TU/e), an EV extension to CityLearn (search title only).
- 4TU "Electric Vehicle Charging Session Data of Large Office Parking Lot", CC BY-NC-SA 4.0, Utrecht office site, ElaadNL among partners (https://data.4tu.nl/datasets/80ef3824-3f5d-4e45-8794-3b8791efbd13); non-commercial licence.
- ElaadNL open dashboard data: free to use per the ElaadNL announcement; no licence text found.
- Elia Hack the Grid 2025 hotspot task: blog only (ML6); no dataset release found.

---

## 3. Ranked recommendation: first 3–4 before 7 Dec 2026

1. **EV2Gym as the primary external benchmark.** Only candidate with EV charging, a transformer limit at 15-min steps, a 96-step horizon, MIT code, pip install and published baselines with overload kWh. Win condition: on identical scenarios and seeds, lower transformer overload and higher user satisfaction than their rerun baselines (AFAP, ALAP, RR, PPO/TD3/TQC, MPC). Pre-conditions: check the Pecan Street licence for any shipped profiles, check the Gurobi use for the MPC oracle, and read the PDF tables before quoting any number. Effort M.
2. **IEEE European LV Test Feeder as the validation set.** Public, no leaderboard, directly addresses the Gemini S12 action (validate the voltage proxy against OpenDSS). Confirm the OpenDSS files exist in the zip or the EPRI mirror first. Effort S–M.
3. **GEFCom2014 load track, pinball loss, as a forecaster calibration check.** Published average pinball per method (Lasso 7.44, Vanilla 8.05, Recency 7.95) under the same metric as our forecaster. Effort S. Say explicitly it is a different series and not a transformer result.
4. **EV2Gym PI-TD3 voltage variant, only if item 1 is running.** Applied Energy 2026, published Table II, and it adds a voltage objective our dispatch currently lacks. Effort M.

Optional, not a benchmark claim: an ETT (OT) run as a thermal-twin sanity check (S).

Do not claim: a leaderboard rank on CityLearn; a headroom comparison to Angus et al. without replicating "static settings"; any Grid2Op/RL2Grid result; any India-specific validation.

---

## 4. Corrections and open items

- **Landscape note, S8:** arXiv:2603.11905 now resolves (same paper, preprint, CC BY-NC-ND).
- **GEFCom2014 round count:** 12 monthly results (Lasso paper) vs 15 rounds (Hong blog). Unresolved; cite the paper table.
- **GEFCom2014 winner score:** not found in the fetched text. Get from the Hong et al. 2016 paper.
- **EV2Gym numbers:** extracted via a text fetcher; the TITS journal version may differ. Re-check against the PDF before citing. The Table VII profit column needs a sign-convention check.
- **Informer numbers and ANM6-Easy numbers:** extracted from HTML/text; re-check the table numbers in the PDFs.
- **SustainGym:** no arXiv ID found; EV environment details and baseline numbers not retrieved.
- **SSEN licence:** contradictory; written confirmation needed.
- **ETT licence (corrected 2026-10-22):** the repo `LICENSE` file at commit `1d16c8f` is **CC BY-ND 4.0** (Attribution-NoDerivatives). The earlier CC BY 4.0 reading from the Hugging Face loader is superseded. See `docs/benchmarks/ett-thermal.md`.
- **No open, measured Indian DT dataset found.**
- No posts, issues, PRs or comments were made on any upstream repository. No commits were made.

---

## 5. Licence and attribution notes

| Resource | Licence (as verified) | Implication |
|---|---|---|
| EV2Gym code | MIT | Attribution and licence notice in any reuse |
| EV2Gym paper | CC BY 4.0 | Cite; figures reusable with attribution |
| EV2Gym data inputs (Pecan Street, Renewables.ninja, ElaadNL, RVO, ENTSO-E) | Not checked | Pecan Street: free tier is academic-only, no funded research, no resale; commercial access is paid (pecanstreet.org/dataport/licenses) |
| Gurobi (used by EV2Gym MPC baselines) | Commercial | Academic or commercial licence needed; HiGHS substitute possible |
| PI-TD3 paper | CC BY 4.0 | Cite |
| PI-TD3 code | Not stated | Ask or avoid copying code |
| IEEE European LV Test Feeder | Not stated | Cite the IEEE PES WG; ask before redistribution |
| GEFCom2014 data | Not stated | Cite Hong et al. 2016 as the organisers request |
| GEFCom2017 data | Not stated | Not used |
| ETT / ETDataset | CC BY-ND 4.0 per repo LICENSE at commit 1d16c8f (checked 2026-10-22); no derivatives, so raw data is not committed | Cite Informer; quote numbers only from a verified primary PDF |
| Informer paper | arXiv licence (not checked) | Cite |
| SustainGym | CC BY 4.0 | Cite Yeh et al. 2023 |
| CityLearn | MIT | Cite; the 2023 challenge data is synthetic |
| gym-anm | MIT | Cite Henry and Ernst |
| RL-ADN | Not stated | Check before use |
| PowerGridworld | BSD-3-Clause | Cite |
| Grid2Op | MPL-2.0 | Not used |
| RL2Grid | Paper CC BY 4.0; code not stated | Not used |
| ACN-Data / ACN-Sim | Not stated; API key and citation requested | Confirm licence before use |
| SSEN LV feeder usage | Contradictory: "No License" on portal; CC BY 4.0 per SSEN terms and third parties | Written confirmation from data@ssen.co.uk |
| UKPN Low Carbon London | CC BY (London Datastore) | Cite UKPN; do not assume CC BY for the UK Data Service survey version |
| Angus et al. arXiv:2603.11905 | CC BY-NC-ND 4.0 | Cite and compare headline numbers only; no redistribution or derivatives |
| Chargax | CC BY-NC-SA 4.0 | Non-commercial only |
| 4TU office EV dataset | CC BY-NC-SA 4.0 | Non-commercial only |
| AIKosh synthetic DT dataset | CC BY 4.0 | Cite as synthetic |
| HetGPS paper | CC BY 4.0 | Cite if used |

Attribution text to use in any deck or repo for MIT-licensed code: keep the upstream copyright notice and licence file when vendoring any code; for data-only use, cite the dataset provider, asset title, identifier and last-update date (the SSEN citation pattern).
