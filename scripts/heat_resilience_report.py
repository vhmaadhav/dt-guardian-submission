"""Generate results/heat_resilience.{md,csv} + manifest from the alert/no-alert twin (#97).

Run from the repository root:

    make heat-resilience          # or: PYTHONPATH=src .venv/bin/python scripts/heat_resilience_report.py

The pair and every metric are defined in ``dtg.experiments.heat_resilience``; this file only wires the
module to the command line. Outputs are generated, never hand-edited. SYNTHETIC: no field data and no
mortality or health claim.
"""

from __future__ import annotations

from dtg.experiments.heat_resilience import main

if __name__ == "__main__":
    raise SystemExit(main())
