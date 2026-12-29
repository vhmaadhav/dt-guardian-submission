"""Regenerate docs/metrics.md from the METRICS registry in dtg.experiments.metrics.

Usage:
    python scripts/gen_metrics_md.py           # rewrite the page in place
    python scripts/gen_metrics_md.py --check   # exit 1 if the page is out of date
"""

import argparse
import sys
from pathlib import Path

from dtg.experiments.metrics import render_markdown

DOC_PATH = Path(__file__).resolve().parents[1] / "docs" / "metrics.md"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--check", action="store_true", help="exit 1 if docs/metrics.md is out of date")
    args = parser.parse_args()
    text = render_markdown()
    if args.check:
        current = DOC_PATH.read_text(encoding="utf-8") if DOC_PATH.exists() else ""
        if current != text:
            print("docs/metrics.md is out of date; run `make metrics-docs`", file=sys.stderr)
            return 1
        return 0
    DOC_PATH.write_text(text, encoding="utf-8")
    print(f"wrote {DOC_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
