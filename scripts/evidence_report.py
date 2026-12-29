"""Generate results/evidence.{md,csv} + manifest for the submission evidence table.

Run from the repository root:

    make evidence        # or: PYTHONPATH=src .venv/bin/python scripts/evidence_report.py

The figures are defined in ``dtg.experiments.evidence``; this file only wires the module to the command
line. Outputs are generated, never hand-edited.
"""

from __future__ import annotations

from dtg.experiments.evidence import main

if __name__ == "__main__":
    raise SystemExit(main())
