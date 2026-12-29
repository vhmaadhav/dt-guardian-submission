import importlib

import pytest

SUBPACKAGES = [
    "dtg.simulator",
    "dtg.thermal",
    "dtg.forecasting",
    "dtg.dispatch",
    "dtg.network",
    "dtg.experiments",
    "dtg.dashboard",
]


@pytest.mark.parametrize("name", ["dtg", *SUBPACKAGES, "dtg.rng"])
def test_module_imports(name):
    assert importlib.import_module(name) is not None


def test_version():
    import dtg

    assert dtg.__version__ == "1.0.0"
