# Scripts

Run from the repository root. Most have a `make` target; see the [Makefile](../Makefile).

| Group | Files | What they do |
|---|---|---|
| **Check the evidence** | `check_review.py`, `verify_service.py`, `review_*.py` | Recompute the reported numbers from the stored tables. `check_review.py` needs only Python 3.12 |
| **Build the submission** | `build_review_demo.py`, `build_review_deck.py`, `build_water_dashboard.py`, `build_demo_bundle.py`, `gen_architecture_diagram.py`, `gen_money_flows.py`, `gen_sgam_diagram.py` | Offline pages, slides and diagrams |
| **Result tables** | `*_report.py`, `participation_sweep.py`, `lean_core_runs.py`, `secondlife_throughput.py`, `eval_*.py`, `tune_controllers.py`, `audit_dispatch.py`, `check_repro.sh` | Regenerate the files in [`results/`](../results/) |
| **Generated docs** | `gen_assumptions_md.py`, `gen_metrics_md.py` | Write `docs/assumptions.md` and `docs/metrics.md` |
| **Load and outage calibration** | `fetch_weather.py`, `fetch_emarc.py`, `fetch_esmi.py`, `fit_*.py`, `calibrate_*.py`, `compare_household_shape.py` | Rebuild the inputs in `data/` and `config/` from public sources |
| **Edge runtime** | `edge_*.py`, `edge_offline.sh`, `bench_edge_pareto.py` | Time, memory and no-network checks |
| **Public benchmarks** | `bench_ev2gym.py`, `bench_gefcom.py`, `dtm_*.py`, `ett_*.py`, `up_*.py`, `fetch_ett.py`, `fetch_gefcom2014.py`, `*_real_fleet.py` | Tests against real datasets, described in [`docs/benchmarks/`](../docs/benchmarks/). They download data, and several were written to run on Kaggle |
