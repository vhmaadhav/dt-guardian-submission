"""Load the assumptions register (``config/assumptions.yaml``) and read parameter values from it.

Every leaf parameter is a mapping with the keys ``value``, ``range``, ``unit``, ``source`` and
``calibrated``, plus the optional ``tier`` (one of ``TIERS``) and ``note``. ``value`` is read by simulator
code through :func:`value`.
"""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

ASSUMPTIONS_RELPATH = Path("config") / "assumptions.yaml"
CALIBRATION_RECORD_RELPATH = Path("config") / "calibration_record.yaml"
LEAF_KEYS = frozenset({"value", "range", "unit", "source", "calibrated"})
OPTIONAL_LEAF_KEYS = frozenset({"note", "tier"})
# Evidence tiers (docs/research/evidence-2026-10-21.md). A = primary standard, regulator order or utility
# spec; A-derived = computed from A values; B = credible report; C = press; none = no validated source.
TIERS = ("A", "A-derived", "B", "C", "none")


def repo_root() -> Path:
    """Return the directory that contains ``config/assumptions.yaml``, searching upwards from this file."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / ASSUMPTIONS_RELPATH).is_file():
            return parent
    raise FileNotFoundError(f"{ASSUMPTIONS_RELPATH} not found above {here}")


def load_assumptions(path: str | Path | None = None) -> dict[str, Any]:
    """Load and return the assumptions mapping.

    ``path`` defaults to the repository's ``config/assumptions.yaml``, independent of the current
    working directory. A relative ``path`` is tried against the working directory first, then
    against the repository root.
    """
    if path is None:
        resolved = repo_root() / ASSUMPTIONS_RELPATH
    else:
        resolved = Path(path)
        if not resolved.is_absolute() and not resolved.exists():
            resolved = repo_root() / resolved
    with resolved.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{resolved}: expected a mapping at the top level")
    return data


def load_calibration_record(path: str | Path | None = None) -> dict[str, Any]:
    """Load ``config/calibration_record.yaml``, written by ``scripts/calibrate_loads.py`` (make calibrate)."""
    resolved = repo_root() / CALIBRATION_RECORD_RELPATH if path is None else Path(path)
    with resolved.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{resolved}: expected a mapping at the top level")
    return data


def iter_leaves(node: dict[str, Any], prefix: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield ``(dotted_path, leaf)`` for every leaf parameter under ``node``, in file order."""
    for key, child in node.items():
        dotted = f"{prefix}.{key}" if prefix else str(key)
        if not isinstance(child, dict):
            raise ValueError(f"{dotted}: expected a mapping")
        if "value" in child:
            yield dotted, child
        else:
            yield from iter_leaves(child, dotted)


def value(cfg: dict[str, Any], dotted: str) -> Any:
    """Return the ``value`` field of the leaf at ``dotted`` (for example ``"transformer.rating_kva"``)."""
    node: Any = cfg
    for key in dotted.split("."):
        if not isinstance(node, dict) or key not in node:
            raise KeyError(f"no assumption at {dotted!r}")
        node = node[key]
    if not isinstance(node, dict) or "value" not in node:
        raise KeyError(f"{dotted!r} is not a leaf parameter")
    return node["value"]


def rewrite_leaf_text(
    text: str,
    key: str,
    value_text: str,
    *,
    note: str | None = None,
    source: str | None = None,
) -> str:
    """Return ``text`` with the one-line flow-mapping leaf ``key`` rewritten in place.

    ``value_text`` is inserted verbatim (format numbers before calling, so the file keeps its
    formatting). ``note`` and ``source`` replace the existing fields when given; a note is appended
    when the leaf has none. The rest of the file, including comments and ordering, is preserved, so
    calibration scripts can re-tune a value without re-rendering the whole register.
    """
    pattern = re.compile(rf"^(\s*{re.escape(key)}: \{{)(.*)(\}}.*)$", re.MULTILINE)
    match = pattern.search(text)
    if match is None:
        raise ValueError(f"leaf {key!r} not found in the assumptions register")
    # A list value (for example the 24 outage start-hour weights) contains commas, so match the
    # bracketed list before falling back to a scalar.
    body = re.sub(
        r"value: (\[[^\]]*\]|[^,}]+)",
        lambda _match: f"value: {value_text}",
        match.group(2),
        count=1,
    )
    for field, new in (("source", source), ("note", note)):
        if new is None:
            continue
        field_pattern = rf'{field}: "[^"]*"'
        if re.search(field_pattern, body):
            body = re.sub(field_pattern, f'{field}: "{new}"', body, count=1)
        elif field == "note":
            body = body.rstrip() + f', note: "{new}"'
        else:
            body = re.sub(r"calibrated: (true|false)", f'source: "{new}", calibrated: \\1', body, count=1)
    replacement = match.group(1) + body + match.group(3)
    return text[: match.start()] + replacement + text[match.end() :]


def rewrite_leaf(
    path: str | Path,
    key: str,
    value_text: str,
    *,
    note: str | None = None,
    source: str | None = None,
) -> None:
    """Rewrite one leaf of the assumptions file at ``path`` in place (see :func:`rewrite_leaf_text`)."""
    resolved = Path(path)
    text = resolved.read_text(encoding="utf-8")
    resolved.write_text(rewrite_leaf_text(text, key, value_text, note=note, source=source), encoding="utf-8")
