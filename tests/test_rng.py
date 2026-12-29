import numpy as np

from dtg.rng import DEFAULT_SEED, rng


def test_same_seed_and_stream_gives_identical_draws():
    a = rng(42, "pv").random(100)
    b = rng(42, "pv").random(100)
    np.testing.assert_array_equal(a, b)


def test_different_streams_differ():
    a = rng(42, "pv").random(100)
    b = rng(42, "load").random(100)
    assert not np.array_equal(a, b)


def test_different_seeds_differ():
    a = rng(1, "pv").random(100)
    b = rng(2, "pv").random(100)
    assert not np.array_equal(a, b)


def test_default_seed_is_used_when_seed_omitted():
    a = rng(None, "pv").random(10)
    b = rng(DEFAULT_SEED, "pv").random(10)
    np.testing.assert_array_equal(a, b)
