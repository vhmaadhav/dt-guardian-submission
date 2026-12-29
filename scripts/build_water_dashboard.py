"""Render the paired water-service study as one portable HTML file."""

import argparse
from pathlib import Path

from dtg.dashboard.build import build_water_dashboard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.suffix.lower() != ".html":
        parser.error("--out must be an HTML file")
    page = build_water_dashboard(args.study)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
