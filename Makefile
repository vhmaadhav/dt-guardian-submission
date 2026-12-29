PY := .venv/bin/python
PIP := .venv/bin/pip
RUFF := .venv/bin/ruff
PYTEST := .venv/bin/pytest
export PYTHONPATH := src

.PHONY: install verify lint fmt test test-all sim demo deck assumptions metrics-docs fit-household \
	calibrate compare-loads fetch-esmi fit-outages results repro sweep mc-fast evidence economics \
	secondlife lean-core-runs lean-core binding-constraints heat-resilience breakit eval-forecast \
	demo-replay submission-architecture submission-money-flows submission-sgam

# --- Start here ---------------------------------------------------------------------------------
install:
	test -x $(PY) || python3.12 -m venv .venv
	$(PIP) install -e ".[dev,rl]"

# Recompute every headline number from the stored evidence. No simulator run.
verify:
	$(PY) -I -S scripts/check_review.py
	$(PY) scripts/review_economics.py
	$(PY) scripts/review_solar.py --verify

lint:
	$(RUFF) check src tests scripts
	$(RUFF) format --check src tests scripts

fmt:
	$(RUFF) check --fix src tests scripts
	$(RUFF) format src tests scripts

test:
	$(PYTEST) -q -m "not slow"

test-all:
	$(PYTEST) -q

SCENARIO ?= smoke
sim:
	$(PY) -m dtg.simulator.run scenarios/$(SCENARIO).yaml

# --- Submission outputs -------------------------------------------------------------------------
# Rebuild the three offline pages in review/demo/.
demo:
	$(PY) scripts/build_review_demo.py

# 12-slide PDF and architecture diagram in outputs/review/. Needs Chrome or Chromium and Poppler.
deck:
	$(PY) scripts/build_review_deck.py

# --- Regenerate documents, calibration and tables -----------------------------------------------
assumptions:
	$(PY) scripts/gen_assumptions_md.py

metrics-docs:
	$(PY) scripts/gen_metrics_md.py

# Prayas eMARC household shape and ESMI outage fit. `fetch-esmi` downloads; the raw files stay in data/raw.
fit-household:
	$(PY) scripts/fit_household_shape.py

calibrate: fit-household
	$(PY) scripts/calibrate_loads.py
	$(PY) scripts/gen_assumptions_md.py

compare-loads:
	$(PY) scripts/compare_household_shape.py

fetch-esmi:
	$(PY) scripts/fetch_esmi.py

fit-outages:
	$(PY) scripts/fit_esmi_outages.py
	$(PY) scripts/gen_assumptions_md.py

# Full scenario grid. Takes several minutes and refuses a dirty tree. RESULTS_FAST=1 for a short run.
results:
	$(PY) -m dtg.experiments.headline

# Fresh clone of HEAD, then compare the regenerated tables with the committed ones.
repro:
	bash scripts/check_repro.sh

sweep:
	$(PY) scripts/participation_sweep.py

mc-fast:
	MC_FAST=1 $(PY) -m dtg.experiments.montecarlo

evidence:
	$(PY) scripts/evidence_report.py

economics:
	$(PY) scripts/economics_report.py

secondlife:
	$(PY) scripts/secondlife_report.py

lean-core-runs:
	$(PY) scripts/lean_core_runs.py

lean-core:
	$(PY) scripts/lean_core_report.py

binding-constraints:
	$(PY) scripts/binding_constraints_report.py

heat-resilience:
	$(PY) scripts/heat_resilience_report.py

breakit:
	$(PY) scripts/breakit_report.py

eval-forecast:
	$(PY) scripts/eval_forecast.py $(EVAL_FORECAST_ARGS)

demo-replay:
	$(PY) scripts/build_demo_bundle.py $(DEMO_REPLAY_ARGS)

submission-architecture:
	$(PY) scripts/gen_architecture_diagram.py

submission-money-flows:
	$(PY) scripts/gen_money_flows.py

submission-sgam:
	$(PY) scripts/gen_sgam_diagram.py
