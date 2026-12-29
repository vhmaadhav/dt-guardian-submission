"""Run the participation and loading sweep (#60); ``make sweep`` uses this wrapper.

Writes ``results/participation_sweep.{csv,md,png}`` and
``results/participation_sweep_manifest.json``. All outputs are SYNTHETIC simulation results.
"""

from __future__ import annotations

from dtg.experiments.sweep import main

if __name__ == "__main__":
    raise SystemExit(main())
