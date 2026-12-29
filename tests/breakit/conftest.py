"""Shared session cache for break-it cases.

Each case is deterministic and costs a controller solve or a short simulator run. Running it
once per session keeps the fast suite small while the family modules assert independently.
"""

import pytest

from dtg.experiments.breakit import Result, run_case


@pytest.fixture(scope="session")
def breakit():
    """Return a memoised ``case name -> Result`` runner."""
    cache: dict[str, Result] = {}

    def get(name: str) -> Result:
        if name not in cache:
            cache[name] = run_case(name)
        return cache[name]

    return get
