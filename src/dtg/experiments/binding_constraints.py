"""Binding-constraint summary table and chart from headline simulation outputs (#99)."""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
from pathlib import Path
from typing import Any

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from dtg.config import repo_root
from dtg.experiments._common import (
    csv_text,
    release_version_from_sources,
    text_sha256,
)
from dtg.experiments.metrics import BINDING_LABELS

SHARE_COLUMNS = tuple(f"binding_constraint_share_{label}" for label in BINDING_LABELS)
ACTIVE_LABELS = tuple(label for label in BINDING_LABELS if label != "none")
PER_CELL_COLUMNS = (
    "scenario",
    "controller",
    "dominant_constraint",
    "active_constraint_share",
    *SHARE_COLUMNS,
)
BY_CONTROLLER_COLUMNS = (
    "controller",
    "scenarios_n",
    "dominant_constraint",
    "active_constraint_share",
    *SHARE_COLUMNS,
)
CONSTRAINT_COLORS = {
    "thermal": "#d95f02",
    "ageing": "#e6ab02",
    "voltage_high": "#7570b3",
    "voltage_low": "#1f6fb2",
    "reverse_flow": "#e7298a",
    "none": "#cccccc",
}


def _dominant_and_active(shares: dict[str, float]) -> tuple[str, float]:
    """Return ``(dominant_constraint, active_constraint_share)`` from a label->share mapping."""
    finite_all = [value for value in shares.values() if math.isfinite(value)]
    if not finite_all:
        return "unavailable", math.nan
    active_items = [(label, shares[label]) for label in ACTIVE_LABELS if math.isfinite(shares[label])]
    active_total = float(sum(value for _, value in active_items))
    positive = [(label, value) for label, value in active_items if value > 0.0]
    if not positive:
        return "none", active_total
    dominant = max(positive, key=lambda item: item[1])[0]
    return dominant, active_total


def summarize(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compute ``(per_cell, by_controller)`` binding-constraint tables from a headline DataFrame."""
    required = {"scenario", "controller", *SHARE_COLUMNS}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"headline CSV missing required columns: {missing}")

    per_cell_rows: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        shares = {
            label: float(pd.to_numeric(row[f"binding_constraint_share_{label}"], errors="coerce"))
            for label in BINDING_LABELS
        }
        dominant, active = _dominant_and_active(shares)
        record: dict[str, Any] = {
            "scenario": str(row["scenario"]),
            "controller": str(row["controller"]),
            "dominant_constraint": dominant,
            "active_constraint_share": active,
        }
        for label in BINDING_LABELS:
            record[f"binding_constraint_share_{label}"] = shares[label]
        per_cell_rows.append(record)

    per_cell = pd.DataFrame(per_cell_rows, columns=list(PER_CELL_COLUMNS))

    by_ctrl_rows: list[dict[str, Any]] = []
    for controller in dict.fromkeys(per_cell["controller"]):
        group = per_cell[per_cell["controller"] == controller]
        mean_shares: dict[str, float] = {}
        for label in BINDING_LABELS:
            col = f"binding_constraint_share_{label}"
            valid = group[col].dropna()
            mean_shares[label] = float(valid.mean()) if not valid.empty else math.nan
        dominant, active = _dominant_and_active(mean_shares)
        ctrl_record: dict[str, Any] = {
            "controller": controller,
            "scenarios_n": int(len(group)),
            "dominant_constraint": dominant,
            "active_constraint_share": active,
        }
        for label in BINDING_LABELS:
            ctrl_record[f"binding_constraint_share_{label}"] = mean_shares[label]
        by_ctrl_rows.append(ctrl_record)

    by_controller = pd.DataFrame(by_ctrl_rows, columns=list(BY_CONTROLLER_COLUMNS))
    return per_cell, by_controller


def _pct(value: float) -> str:
    return "n/a" if not math.isfinite(value) else f"{value * 100.0:.1f}%"


def render_markdown(per_cell: pd.DataFrame, by_controller: pd.DataFrame) -> str:
    """Render deterministic Markdown summary from binding-constraint tables."""
    share_headers = {
        "thermal": "Thermal %",
        "ageing": "Ageing %",
        "reverse_flow": "Reverse flow %",
        "voltage_high": "Voltage high %",
        "voltage_low": "Voltage low %",
        "none": "None %",
    }
    share_cols_md = " | ".join(share_headers[label] for label in BINDING_LABELS)
    share_align_md = "|".join("---:" for _ in BINDING_LABELS)
    lines = [
        "# Binding-constraint summary (generated)",
        "",
        "**SYNTHETIC loads**, driven by committed Lucknow reanalysis weather. Not field measurements.",
        "Voltage labels (`voltage_high`, `voltage_low`) use the simplified lumped LV feeder proxy",
        "(`src/dtg/simulator/network.py`), not an OpenDSS power-flow solution.",
        "",
        "## Mean constraint share by controller",
        "",
        f"| Controller | Scenarios | Dominant | Active % | {share_cols_md} |",
        f"|---|---:|---|---:|{share_align_md}|",
    ]
    for _, row in by_controller.iterrows():
        cells = [
            str(row["controller"]),
            str(int(row["scenarios_n"])),
            str(row["dominant_constraint"]),
            _pct(float(row["active_constraint_share"])),
            *(_pct(float(row[col])) for col in SHARE_COLUMNS),
        ]
        lines.append("| " + " | ".join(cells) + " |")

    lines += [
        "",
        "## Per-scenario detail",
        "",
        f"| Scenario | Controller | Dominant | Active % | {share_cols_md} |",
        f"|---|---|---|---:|{share_align_md}|",
    ]
    for _, row in per_cell.iterrows():
        cells = [
            str(row["scenario"]),
            str(row["controller"]),
            str(row["dominant_constraint"]),
            _pct(float(row["active_constraint_share"])),
            *(_pct(float(row[col])) for col in SHARE_COLUMNS),
        ]
        lines.append("| " + " | ".join(cells) + " |")

    return "\n".join(lines) + "\n"


def _git_state() -> tuple[str | None, bool]:
    """Return actual ``(HEAD SHA, git_dirty outside results/)`` for the current repo."""
    root = repo_root()
    try:
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        dirty = bool(
            subprocess.check_output(
                ["git", "status", "--porcelain", "--", ".", ":!results"], cwd=root, text=True
            ).strip()
        )
    except (OSError, subprocess.CalledProcessError):
        return None, True
    return sha, dirty


def build(
    headline_csv: Path,
    *,
    manifest_path: Path | None = None,
) -> tuple[str, str, dict[str, Any], pd.DataFrame]:
    """Build ``(markdown, csv, manifest, per_cell)`` from a headline CSV and optional manifest."""
    headline_path = Path(headline_csv)
    raw_csv = headline_path.read_text(encoding="utf-8")
    frame = pd.read_csv(headline_path)
    per_cell, by_controller = summarize(frame)
    markdown = render_markdown(per_cell, by_controller)
    rows = [[row[col] for col in PER_CELL_COLUMNS] for _, row in per_cell.iterrows()]
    csv_out = csv_text(PER_CELL_COLUMNS, rows)

    source_manifests: list[dict[str, Any]] = []
    if manifest_path is not None and Path(manifest_path).is_file():
        source_manifests.append(json.loads(Path(manifest_path).read_text(encoding="utf-8")))
    results_version = release_version_from_sources(source_manifests)

    git_sha, git_dirty = _git_state()
    manifest: dict[str, Any] = {
        "generator": "dtg.experiments.binding_constraints",
        "synthetic": True,
        "voltage_basis": "simplified lumped LV feeder proxy, not OpenDSS power flow",
        "source_headline_csv": str(headline_path),
        "source_headline_sha256": text_sha256(raw_csv),
        "git_dirty": git_dirty,
        "outputs": {
            "binding_constraints.md": text_sha256(markdown),
            "binding_constraints.csv": text_sha256(csv_out),
        },
    }
    if git_sha is not None:
        manifest["git_sha"] = git_sha
    if results_version is not None:
        manifest["results_version"] = results_version
    if source_manifests:
        src = source_manifests[0]
        if "git_sha" in src:
            manifest["source_manifest_git_sha"] = src["git_sha"]
        if src.get("git_dirty"):
            manifest["git_dirty"] = True
    return markdown, csv_out, manifest, per_cell


def plot_binding_constraints(
    per_cell: pd.DataFrame,
    out_png: Path,
    *,
    controllers: tuple[str, ...] = ("no_control", "dt_guardian"),
) -> None:
    """Save a stacked horizontal bar chart comparing binding-constraint shares across scenarios."""
    present_controllers = [c for c in controllers if c in set(per_cell["controller"])]
    if not present_controllers:
        present_controllers = list(dict.fromkeys(per_cell["controller"]))
    scenarios = list(dict.fromkeys(per_cell["scenario"]))

    n_panels = max(1, len(present_controllers))
    fig, axes = plt.subplots(
        1, n_panels, figsize=(6.2 * n_panels, max(3.6, 0.55 * len(scenarios) + 1.4)), sharey=True
    )
    if n_panels == 1:
        axes = [axes]

    y = list(range(len(scenarios)))
    for ax, controller in zip(axes, present_controllers, strict=True):
        sub = per_cell[per_cell["controller"] == controller].set_index("scenario")
        left = [0.0] * len(scenarios)
        for label in BINDING_LABELS:
            col = f"binding_constraint_share_{label}"
            vals = [
                100.0 * float(sub.loc[s, col])
                if s in sub.index and math.isfinite(float(sub.loc[s, col]))
                else 0.0
                for s in scenarios
            ]
            ax.barh(y, vals, left=left, color=CONSTRAINT_COLORS[label], label=label)
            left = [a + b for a, b in zip(left, vals, strict=True)]
        ax.set_xlim(0, 100)
        ax.set_xlabel("Share of steps (%)")
        ax.set_title(controller)
        ax.grid(axis="x", alpha=0.3)

    axes[0].set_yticks(y, scenarios)
    axes[0].invert_yaxis()
    handles, labels = axes[0].get_legend_handles_labels()
    if handles:
        fig.legend(handles, labels, loc="upper center", ncol=len(BINDING_LABELS), frameon=False)
    fig.text(
        0.5,
        0.01,
        "SYNTHETIC loads; voltage labels use lumped LV proxy (not OpenDSS)",
        ha="center",
        fontsize=8,
        style="italic",
    )
    fig.tight_layout(rect=(0, 0.04, 1, 0.90))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=150, metadata={"Software": None})
    plt.close(fig)


def write_outputs(
    headline_csv: Path,
    out_dir: Path,
    *,
    manifest_path: Path | None = None,
) -> dict[str, Path]:
    """Write ``binding_constraints.{csv,md,png}`` and ``binding_constraints_manifest.json``."""
    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    markdown, csv_out, manifest, per_cell = build(headline_csv, manifest_path=manifest_path)

    csv_path = out_root / "binding_constraints.csv"
    md_path = out_root / "binding_constraints.md"
    png_path = out_root / "binding_constraints.png"
    manifest_out_path = out_root / "binding_constraints_manifest.json"

    csv_path.write_text(csv_out, encoding="utf-8")
    md_path.write_text(markdown, encoding="utf-8")
    plot_binding_constraints(per_cell, png_path)
    manifest["outputs"]["binding_constraints.png"] = hashlib.sha256(png_path.read_bytes()).hexdigest()
    manifest_out_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {
        "csv": csv_path,
        "md": md_path,
        "png": png_path,
        "manifest": manifest_out_path,
    }
