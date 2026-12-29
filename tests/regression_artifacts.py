"""Export failed comparisons for review without changing or accepting committed fixtures."""

import difflib
import gzip
import hashlib
import json
import os
import subprocess
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path


def write_regression_candidate(name: str, baseline: str, candidate: str) -> None:
    target = os.environ.get("DTG_REGRESSION_CANDIDATES_DIR")
    if not target:
        return
    out = Path(target)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.csv.gz").write_bytes(gzip.compress(candidate.encode(), mtime=0))
    (out / f"{name}.diff").write_text(
        "".join(
            difflib.unified_diff(
                baseline.splitlines(keepends=True),
                candidate.splitlines(keepends=True),
                fromfile=f"committed/{name}",
                tofile=f"candidate/{name}",
            )
        )
    )
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    metadata = {
        "git_sha": sha,
        "baseline_sha256": hashlib.sha256(baseline.encode()).hexdigest(),
        "candidate_sha256": hashlib.sha256(candidate.encode()).hexdigest(),
        "columns": candidate.splitlines()[0],
        "packages": {n: version(n) for n in ("numpy", "pandas", "PuLP", "highspy")},
        "accepted": False,
    }
    (out / f"{name}.json").write_text(json.dumps(metadata, indent=2) + "\n")


def write_grid_worker_comparison(one, three, csv_one: str, csv_three: str) -> None:
    """Export an unexplained process-count divergence without accepting or altering it."""
    import csv
    import io
    import math

    target = os.environ.get("DTG_REGRESSION_CANDIDATES_DIR")
    if not target:
        return
    out = Path(target) / "grid-worker-count"
    out.mkdir(parents=True, exist_ok=True)
    for name, text in (("workers1", csv_one), ("workers3", csv_three)):
        (out / f"{name}.csv.gz").write_bytes(gzip.compress(text.encode(), mtime=0))
    (out / "workers1-vs-workers3.diff").write_text(
        "".join(
            difflib.unified_diff(
                csv_one.splitlines(keepends=True),
                csv_three.splitlines(keepends=True),
                fromfile="workers1/headline.csv",
                tofile="workers3/headline.csv",
            )
        )
    )
    before_reader, after_reader = csv.DictReader(io.StringIO(csv_one)), csv.DictReader(io.StringIO(csv_three))
    before, after = list(before_reader), list(after_reader)

    def key(row):
        return row.get("scenario"), row.get("controller")

    prior = {key(row): row for row in before}
    changes = []
    for row in after:
        old = prior.get(key(row))
        if old is None:
            changes.append(
                {
                    "scenario": row.get("scenario"),
                    "controller": row.get("controller"),
                    "column": "<added-cell>",
                    "workers1": None,
                    "workers3": row,
                }
            )
            continue
        for column in dict.fromkeys([*old, *row]):
            if old.get(column) != row.get(column):
                changes.append(
                    {
                        "scenario": row.get("scenario"),
                        "controller": row.get("controller"),
                        "column": column,
                        "workers1": old.get(column),
                        "workers3": row.get(column),
                    }
                )

    def finite_json(value):
        if isinstance(value, dict):
            return {str(k): finite_json(v) for k, v in value.items()}
        if isinstance(value, (tuple, list)):
            return [finite_json(v) for v in value]
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value

    metadata = {
        "git_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "accepted": False,
        "classification": "unreviewed numerical/process-count divergence",
        "sha256": {
            "workers1": hashlib.sha256(csv_one.encode()).hexdigest(),
            "workers3": hashlib.sha256(csv_three.encode()).hexdigest(),
        },
        "columns": {"workers1": before_reader.fieldnames, "workers3": after_reader.fieldnames},
        "cell_order": {"workers1": [key(r) for r in before], "workers3": [key(r) for r in after]},
        "changes": changes,
        "results": {"workers1": finite_json(one), "workers3": finite_json(three)},
        "json_nonfinite_values": "encoded as null; original CSV values retained unchanged",
        "packages": {n: version(n) for n in ("numpy", "pandas", "PuLP", "highspy", "lightgbm", "pytest")},
        "thread_environment": {
            n: os.environ.get(n)
            for n in (
                "OMP_NUM_THREADS",
                "OPENBLAS_NUM_THREADS",
                "MKL_NUM_THREADS",
                "NUMEXPR_NUM_THREADS",
                "PYTHONHASHSEED",
            )
        },
    }
    (out / "review.json").write_text(json.dumps(metadata, indent=2, allow_nan=False, default=str) + "\n")


@contextmanager
def grid_worker_trace(label):
    """Separate optional post-cell traces by worker-count run; restore the caller's environment."""
    target = os.environ.get("DTG_REGRESSION_CANDIDATES_DIR")
    previous = os.environ.get("DTG_GRID_TRACE_DIR")
    if target:
        os.environ["DTG_GRID_TRACE_DIR"] = str(Path(target) / "grid-worker-count" / label)
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("DTG_GRID_TRACE_DIR", None)
        else:
            os.environ["DTG_GRID_TRACE_DIR"] = previous
