"""Neighbourhood network model — PLACEHOLDER, intentionally empty.

No code lives here yet. The LV feeder voltage proxy and reverse-flow model that the runner and
dispatcher use are implemented in :mod:`dtg.simulator.network` (#96); this package is reserved for the
full power-flow work (OpenDSS co-simulation, technical losses, #47/#48) and is kept so the import path
exists in advance. See ``docs/architecture.md`` ("Placeholder packages").

This module is a deliberate placeholder, not an unfinished stub: importing it does nothing and returns
no API. Do not add behaviour here without an issue that replaces this docstring.
"""

__all__: list[str] = []
