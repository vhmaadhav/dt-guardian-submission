#!/usr/bin/env bash
# One day of control with no network, a quarter of one CPU core and 1 GB of memory, beside the same day with the
# network on. Linux with systemd. Usage: scripts/edge_offline.sh OUT_DIR
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="${1:?usage: edge_offline.sh OUT_DIR}"; mkdir -p "$OUT"
export PYTHONPATH=src OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
limited() { local core="$1"; shift
  systemd-run --user --scope --quiet -p CPUQuota=25% -p MemoryMax=1G -p MemorySwapMax=0 taskset -c "$core" "$@"; }
limited 2 unshare --user --map-root-user --net .venv/bin/python scripts/edge_offline.py > "$OUT/offline.json" & a=$!
limited 4 .venv/bin/python scripts/edge_offline.py > "$OUT/online.json" & b=$!
wait $a; wait $b
cat "$OUT/offline.json" "$OUT/online.json"
