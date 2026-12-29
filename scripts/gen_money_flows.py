"""Draw the PROPOSED money, ownership, data and energy flow diagram (#181 §3 #1 and #2).

Writes ``money-flows.svg`` (deterministic bytes) and ``money-flows.png`` into the assets folder. The
diagram is a companion to ``architecture.svg`` (the software loop, another PR); it does not replace it.

    make submission-money-flows
    # or: PYTHONPATH=src .venv/bin/python scripts/gen_money_flows.py
    # check that the committed SVG is up to date (exit 1 if not):
    PYTHONPATH=src .venv/bin/python scripts/gen_money_flows.py --check

The script also checks the layout: it exits with status 2 and prints the pairs if any two labels, boxes,
the legend, the title or the footer overlap.

Every number on the diagram is absent by design: cost references are ``economics.*`` leaf names in
``config/assumptions.yaml``, and "unpriced" lines have no leaf. Nothing is a measured value.
"""

from __future__ import annotations

import argparse
import filecmp
import sys
import tempfile
import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = REPO / "docs" / "submission" / "assets"
SVG_NAME = "money-flows.svg"
PNG_NAME = "money-flows.png"

FIG_W_IN, FIG_H_IN = 16.0, 10.0
PNG_DPI = 140
FONT_FAMILY = "DejaVu Sans"
SVG_HASHSALT = "dtg-money-flows"

BOX_W_FRAC, BOX_H_FRAC = 0.20, 0.11
PAIR_OFFSET_FRAC = 0.018  # perpendicular half-gap for arrows that share two boxes, in axes fraction
LABEL_WIDTH_CHARS = 28

TITLE = "DT Guardian: money, ownership, data and energy flows (PROPOSED)"
FOOTER = (
    "PROPOSED for team discussion. No agreement exists with any DISCOM, SHG/cooperative, ESCO, "
    "yard operator, anchor or funder.\n"
    'Cost references are economics.* leaves in config/assumptions.yaml; "unpriced" lines have no leaf. '
    "Software loop and electrical design are in architecture.svg and #50."
)

# key -> (label, (x, y)) with the centre in axes fraction (0 to 1 on both axes).
ACTORS: dict[str, tuple[str, tuple[float, float]]] = {
    "funder": ("Funding route\nRDSS / other grant · DISCOM capex · ESCO", (0.13, 0.76)),
    "controller": ("Edge controller at the DT\n(Core asset, offline-first)", (0.50, 0.76)),
    "integrator": ("Software integrator\n(DT Guardian team)", (0.87, 0.76)),
    "shg": ("SHG / cooperative\nfield operator", (0.13, 0.46)),
    "discom": ("DISCOM\nowns DT, LV network, meter data", (0.50, 0.46)),
    "yard": ("E-rickshaw yard operator\n(optional)", (0.87, 0.46)),
    "households": ("Households & shops\n(opt-in or not)", (0.13, 0.16)),
    "anchor": ("Critical-bus anchor\nclinic · water pump · cold storage", (0.50, 0.16)),
    "resilience": ("Resilience asset owner\n(DISCOM or ESCO): BESS + critical bus", (0.87, 0.16)),
}

KINDS = ("money", "ownership", "data", "energy")

# (src, dst, kind, label). Money labels name the cost reference or say why there is none.
FLOWS: list[tuple[str, str, str, str]] = [
    ("funder", "discom", "money", "Core capex (grant or own capex)"),
    ("discom", "shg", "money", "O&M contract: operator share + maintenance allowance (economics.opex.*)"),
    ("discom", "integrator", "money", "software / service fee (unpriced: no leaf)"),
    ("households", "discom", "money", "normal retail tariff; no separate charge (design target)"),
    ("yard", "discom", "money", "tariff; solar-window EV price (illustrative)"),
    ("discom", "resilience", "money", "availability payment if ESCO-owned (none agreed)"),
    ("anchor", "resilience", "money", "optional critical-supply fee (team decision)"),
    ("discom", "controller", "ownership", "owns, or ESCO finances"),
    ("integrator", "controller", "ownership", "licensed software & firmware"),
    ("shg", "households", "ownership", "consent register, opt-in/out, complaints"),
    ("controller", "discom", "data", "verified-flex report · DT constraint message"),
    ("controller", "shg", "data", "alarms, health, work orders"),
    ("discom", "households", "energy", "grid supply via the DT"),
    ("resilience", "anchor", "energy", "islanded critical-bus supply in outages"),
]

STYLE: dict[str, dict] = {
    "money": {"color": "#2e7d32", "linestyle": "-", "linewidth": 2.2, "name": "money"},
    "ownership": {
        "color": "#616161",
        "linestyle": (0, (6, 3)),
        "linewidth": 1.8,
        "name": "ownership / contract",
    },
    "data": {"color": "#1565c0", "linestyle": (0, (1, 2)), "linewidth": 2.4, "name": "data"},
    "energy": {"color": "#e65100", "linestyle": "-", "linewidth": 4.6, "name": "energy"},
}

# Layout only, per flow: t is the label position along the arrow (0 = src, 1 = dst); side is the
# perpendicular offset in inches from the arrow (positive = to the left of src -> dst).
ROUTES: dict[tuple[str, str, str], tuple[float, float]] = {
    ("funder", "discom", "money"): (0.25, -0.45),
    ("discom", "shg", "money"): (0.5, 0.45),
    ("discom", "integrator", "money"): (0.5, 0.45),
    ("households", "discom", "money"): (0.3, 0.6),
    ("yard", "discom", "money"): (0.5, 0.45),
    ("discom", "resilience", "money"): (0.5, 0.0),
    ("anchor", "resilience", "money"): (0.5, 0.3),
    ("discom", "controller", "ownership"): (0.5, 0.5),
    ("integrator", "controller", "ownership"): (0.5, 0.4),
    ("shg", "households", "ownership"): (0.5, -0.45),
    ("controller", "discom", "data"): (0.5, 0.5),
    ("controller", "shg", "data"): (0.62, 0.0),
    ("discom", "households", "energy"): (0.5, 0.25),
    ("resilience", "anchor", "energy"): (0.5, 0.45),
}


def _actor_xy(key: str) -> tuple[float, float]:
    _, (fx, fy) = ACTORS[key]
    return fx * FIG_W_IN, fy * FIG_H_IN


def _validate() -> None:
    for src, dst, kind, _ in FLOWS:
        if src not in ACTORS or dst not in ACTORS:
            raise ValueError(f"flow {src}->{dst} names an actor that is not in ACTORS")
        if kind not in KINDS:
            raise ValueError(f"flow {src}->{dst} has unknown kind {kind!r}")
        if (src, dst, kind) not in ROUTES:
            raise ValueError(f"flow {src}->{dst} ({kind}) has no ROUTES entry")


def _configure_rc() -> None:
    import matplotlib as mpl

    mpl.rcParams["svg.hashsalt"] = SVG_HASHSALT
    mpl.rcParams["svg.fonttype"] = "none"


def _pair_members() -> dict[frozenset, int]:
    counts: dict[frozenset, int] = {}
    for src, dst, _, _ in FLOWS:
        key = frozenset((src, dst))
        counts[key] = counts.get(key, 0) + 1
    return counts


def draw() -> plt.Figure:
    """Build the figure. Coordinates are inches: one data unit is one inch on both axes."""
    _validate()
    _configure_rc()
    fig = plt.figure(figsize=(FIG_W_IN, FIG_H_IN), facecolor="white")
    ax = fig.add_axes((0.0, 0.0, 1.0, 1.0))
    ax.set_xlim(0, FIG_W_IN)
    ax.set_ylim(0, FIG_H_IN)
    ax.set_aspect("equal")
    ax.axis("off")
    box_w, box_h = BOX_W_FRAC * FIG_W_IN, BOX_H_FRAC * FIG_H_IN
    pair_off = PAIR_OFFSET_FRAC * FIG_H_IN

    boxes: dict[str, FancyBboxPatch] = {}
    for key, (label, _) in ACTORS.items():
        cx, cy = _actor_xy(key)
        box = FancyBboxPatch(
            (cx - box_w / 2, cy - box_h / 2),
            box_w,
            box_h,
            boxstyle="round,pad=0,rounding_size=0.2",
            facecolor="#f5f7fa",
            edgecolor="#37474f",
            linewidth=1.4,
            zorder=2,
        )
        ax.add_patch(box)
        boxes[key] = box
        ax.text(
            cx,
            cy,
            label,
            ha="center",
            va="center",
            fontsize=10,
            family=FONT_FAMILY,
            color="#1b1b1b",
            zorder=4,
        )

    pairs = _pair_members()
    label_items: dict[str, object] = {}
    for src, dst, kind, label in FLOWS:
        style = STYLE[kind]
        t, side = ROUTES[(src, dst, kind)]
        p0 = _actor_xy(src)
        p1 = _actor_xy(dst)
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        length = (dx * dx + dy * dy) ** 0.5
        nx, ny = -dy / length, dx / length  # left normal of src -> dst
        shift = pair_off if pairs[frozenset((src, dst))] == 2 else 0.0
        a = (p0[0] + shift * nx, p0[1] + shift * ny)
        b = (p1[0] + shift * nx, p1[1] + shift * ny)
        arrow = FancyArrowPatch(
            posA=a,
            posB=b,
            patchA=boxes[src],
            patchB=boxes[dst],
            arrowstyle="-|>,head_length=0.9,head_width=0.45",
            connectionstyle="arc3,rad=0",
            shrinkA=4,
            shrinkB=4,
            mutation_scale=14,
            color=style["color"],
            linewidth=style["linewidth"],
            linestyle=style["linestyle"],
            zorder=3,
        )
        ax.add_patch(arrow)
        off = shift + side
        lx = a[0] + t * (b[0] - a[0]) + off * nx
        ly = a[1] + t * (b[1] - a[1]) + off * ny
        wrapped = textwrap.fill(
            label, width=LABEL_WIDTH_CHARS, break_long_words=False, break_on_hyphens=False
        )
        text = ax.text(
            lx,
            ly,
            wrapped,
            ha="center",
            va="center",
            fontsize=9,
            family=FONT_FAMILY,
            color="#1b1b1b",
            bbox=dict(boxstyle="round,pad=0.28", facecolor="white", edgecolor=style["color"], linewidth=0.8),
            zorder=5,
        )
        label_items[f"label {src}->{dst} ({kind})"] = text

    title = ax.text(
        FIG_W_IN / 2,
        0.965 * FIG_H_IN,
        TITLE,
        ha="center",
        va="center",
        fontsize=16,
        fontweight="bold",
        family=FONT_FAMILY,
        color="#1b1b1b",
    )
    handles = [
        Line2D(
            [0],
            [0],
            color=STYLE[k]["color"],
            linestyle=STYLE[k]["linestyle"],
            linewidth=STYLE[k]["linewidth"],
        )
        for k in KINDS
    ]
    legend = ax.legend(
        handles,
        [STYLE[k]["name"] for k in KINDS],
        loc="center",
        bbox_to_anchor=(0.5, 0.895),
        ncol=4,
        frameon=False,
        fontsize=10,
        handlelength=3.2,
        prop={"family": FONT_FAMILY, "size": 10},
    )
    footer = ax.text(
        FIG_W_IN / 2,
        0.3,
        FOOTER,
        ha="center",
        va="center",
        fontsize=8.4,
        family=FONT_FAMILY,
        color="#424242",
    )
    fig.dtg_items = {  # read by find_overlaps
        "title": title,
        "legend": legend,
        "footer": footer,
        **{f"box {k}": boxes[k] for k in ACTORS},
        **label_items,
    }
    return fig


def find_overlaps(fig: plt.Figure) -> list[tuple[str, str]]:
    """Return every pair of labels, boxes, legend, title and footer whose window extents intersect."""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    extents: dict[str, tuple[float, float, float, float]] = {}
    for name, artist in fig.dtg_items.items():
        patch = artist.get_bbox_patch() if hasattr(artist, "get_bbox_patch") else None
        target = patch if patch is not None else artist
        bb = target.get_window_extent(renderer)
        extents[name] = (bb.x0, bb.y0, bb.x1, bb.y1)
    names = sorted(extents)
    found: list[tuple[str, str]] = []
    for i, a in enumerate(names):
        ax0, ay0, ax1, ay1 = extents[a]
        for b in names[i + 1 :]:
            bx0, by0, bx1, by1 = extents[b]
            if ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1:
                found.append((a, b))
    return found


def render(out_dir: Path) -> None:
    """Write the SVG (byte-deterministic) and the PNG into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    fig = draw()
    try:
        fig.savefig(out_dir / SVG_NAME, format="svg", metadata={"Date": None})
        fig.savefig(out_dir / PNG_NAME, format="png", dpi=PNG_DPI, metadata={"Software": None})
    finally:
        plt.close(fig)


def check(out_dir: Path) -> int:
    """Re-render the SVG into a temp dir and compare bytes with the committed file."""
    committed = out_dir / SVG_NAME
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        fig = draw()
        try:
            fig.savefig(tmp_dir / SVG_NAME, format="svg", metadata={"Date": None})
        finally:
            plt.close(fig)
        if not committed.exists():
            print(f"MISMATCH: {committed} is missing; run scripts/gen_money_flows.py", file=sys.stderr)
            return 1
        if not filecmp.cmp(tmp_dir / SVG_NAME, committed, shallow=False):
            print(
                f"MISMATCH: {committed} is out of date; run make submission-money-flows "
                "and commit the result",
                file=sys.stderr,
            )
            return 1
    print("OK: money-flows.svg matches a fresh render")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--check", action="store_true", help="exit 1 if the committed SVG is out of date")
    args = parser.parse_args(argv)
    if args.check:
        return check(args.out_dir)
    fig = draw()
    overlaps = find_overlaps(fig)
    plt.close(fig)
    if overlaps:
        print("LAYOUT OVERLAPS (adjust ROUTES in scripts/gen_money_flows.py):", file=sys.stderr)
        for a, b in overlaps:
            print(f"  {a}  <->  {b}", file=sys.stderr)
        return 2
    render(args.out_dir)
    print(f"wrote {args.out_dir / SVG_NAME} and {args.out_dir / PNG_NAME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
