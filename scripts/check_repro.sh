#!/usr/bin/env bash
# Reproducibility check (#61): a fresh clone of HEAD must regenerate the committed results byte for byte.
#
# Offline by design. The clone is a local `git clone`; its interpreter is a bare venv whose site-packages
# file points at the wheels already installed in the source checkout's venv ($SRC_VENV, default .venv).
# The clone's src/ comes first on PYTHONPATH, and the script checks that `dtg` was imported from the clone.
#
# Usage: scripts/check_repro.sh      (or `make repro`)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_VENV="${SRC_VENV:-$ROOT/.venv}"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/dtg-repro.XXXXXX")"
# Resolve the physical path: on macOS mktemp returns /var/... while Python resolves the same
# directory as /private/var/..., so a prefix comparison against the symlinked path fails.
WORK="$(cd "$WORK" && pwd -P)"
trap 'rm -rf "$WORK"' EXIT
TABLES=(headline.csv headline_vs_no_control.csv headline.md)

SHA="$(git -C "$ROOT" rev-parse HEAD)"
echo "repro: HEAD $SHA"
git clone --quiet --no-hardlinks "$ROOT" "$WORK/repo"
git -C "$WORK/repo" checkout --quiet --detach "$SHA"

# The committed tables at HEAD, saved before the clone's own run overwrites them.
mkdir -p "$WORK/committed"
for f in "${TABLES[@]}"; do
  if ! git -C "$WORK/repo" cat-file -e "HEAD:results/$f" 2>/dev/null; then
    echo "repro: results/$f is not committed at HEAD; commit the generated tables first" >&2
    exit 1
  fi
  git -C "$WORK/repo" show "HEAD:results/$f" > "$WORK/committed/$f"
done

# Offline interpreter: a bare venv that reuses the wheels already installed for the source checkout.
BASE_PY="$SRC_VENV/bin/python"
if [ ! -x "$BASE_PY" ]; then
  echo "repro: $BASE_PY not found; set SRC_VENV to a venv with the project dependencies" >&2
  exit 1
fi
"$BASE_PY" -m venv --without-pip "$WORK/venv"
SRC_SITE="$("$BASE_PY" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
VENV_SITE="$("$WORK/venv/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
echo "$SRC_SITE" > "$VENV_SITE/dtg-repro-wheels.pth"
PY="$WORK/venv/bin/python"

export PYTHONPATH="$WORK/repo/src"
IMPORTED="$("$PY" -c 'import dtg; print(dtg.__file__)')"
case "$IMPORTED" in
  "$WORK/repo/src/"*) ;;
  *) echo "repro: dtg was imported from $IMPORTED, not from the clone" >&2; exit 1 ;;
esac

echo "repro: make results in the clone (full grid)"
SECONDS=0
env -u RESULTS_FAST make -C "$WORK/repo" results PY="$PY"
echo "repro: make results took ${SECONDS}s"

for f in "${TABLES[@]}"; do
  cmp "$WORK/committed/$f" "$WORK/repo/results/$f"
done
echo "repro: OK, ${TABLES[*]} regenerate byte-identically from HEAD $SHA"
