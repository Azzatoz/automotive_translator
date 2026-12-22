#!/usr/bin/env bash
# Сборка готового windows_app\ для передачи пользователю.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="$ROOT"
WIN="$ROOT/windows_app"
CORE="$WIN/core"

echo "==> $WIN/core (из репозитория)"
rm -rf "$CORE"
mkdir -p "$CORE"

RSYNC_EXCLUDES=(--exclude .git --exclude __pycache__ --exclude '*.pyc' --exclude .cursor --exclude '*.bak*')
SCRIPT_EXCLUDES=(
  --exclude assemble_windows_app*
  --exclude build_portable*
  --exclude build_windows*
)

for item in scripts library gui_pkg layout data vendor requirements framework-res functions tor; do
  [[ -e "$SRC/$item" ]] || continue
  echo "  $item"
  if [[ "$item" == "scripts" ]]; then
    rsync -a "${RSYNC_EXCLUDES[@]}" "${SCRIPT_EXCLUDES[@]}" "$SRC/$item/" "$CORE/$item/"
  else
    rsync -a "${RSYNC_EXCLUDES[@]}" "$SRC/$item" "$CORE/"
  fi
done

cp -a "$ROOT/gui.py" "$CORE/gui.py"
echo "  gui.py"

mkdir -p "$CORE/reports" "$CORE/checkpoints" \
  "$CORE/data/dictionaries" "$CORE/data/pending" "$CORE/data/resolutions"
