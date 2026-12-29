"""Equal-budget tuning of every controller on the TRAIN days (#121). See docs/tuning.md.

Writes ``results/tuning/<controller>.json`` and ``results/tuning/manifest.json`` (or ``--out DIR``).
All outputs are SYNTHETIC simulation results.
"""

from __future__ import annotations

from dtg.experiments.tuning import main

if __name__ == "__main__":
    raise SystemExit(main())
