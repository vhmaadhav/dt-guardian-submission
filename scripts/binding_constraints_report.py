"""Generate binding-constraint summary tables and chart from a headline CSV (#99)."""

from __future__ import annotations

import argparse
from pathlib import Path

from dtg.experiments.binding_constraints import write_outputs


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build binding-constraint summary report and stacked chart from headline.csv."
    )
    parser.add_argument(
        "--headline",
        type=Path,
        default=Path("results/headline.csv"),
        help="Input headline CSV path (default: results/headline.csv).",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("results/manifest.json"),
        help="Optional source headline manifest JSON path (default: results/manifest.json).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("results"),
        help="Output directory for binding_constraints.{csv,md,png} and manifest (default: results).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    written = write_outputs(args.headline, args.out, manifest_path=args.manifest)
    print(f"wrote {', '.join(str(p) for p in written.values())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
