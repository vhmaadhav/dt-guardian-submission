"""Reproducible random streams derived from one root seed and string stream names.

Stream names are hashed with SHA-256 (not Python's ``hash()``, which is salted per process),
so the same ``(seed, *streams)`` always yields the same draws across runs and machines.
"""

import hashlib

import numpy as np

DEFAULT_SEED = 20261207


def _stream_key(name: str) -> int:
    """Map a stream name to a stable 64-bit non-negative integer."""
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def rng(seed: int | None = None, *streams: str) -> np.random.Generator:
    """Return a Generator for ``seed`` and an optional path of stream names.

    ``rng(seed, "a")`` and ``rng(seed, "b")`` are statistically independent; the same
    arguments always reproduce the same draws. ``seed`` defaults to ``DEFAULT_SEED``.
    """
    root = DEFAULT_SEED if seed is None else seed
    spawn_key = tuple(_stream_key(name) for name in streams)
    return np.random.default_rng(np.random.SeedSequence(root, spawn_key=spawn_key))
