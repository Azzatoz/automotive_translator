#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TAURI_DIR="$ROOT/tauri-gui"
BRIDGE="$ROOT/src/scripts/tauri_bridge.py"
BIN="$TAURI_DIR/src-tauri/target/release/tauri-gui"

pass() { echo "  OK  $*"; }
fail() { echo " FAIL $*" >&2; exit 1; }

run_bridge() {
  local desc="$1"
  shift
  local out
  if ! out="$(python3 "$BRIDGE" "$@" 2>&1)"; then
    echo "$out" >&2
    fail "$desc (exit $?)"
  fi
  if ! python3 -c "import json,sys; d=json.loads(sys.argv[1]); sys.exit(0 if d.get('ok', True) is not False else 1)" "$out" 2>/dev/null; then
    echo "$out" >&2
    fail "$desc (bad JSON or ok=false)"
  fi
  pass "$desc"
}

echo "==> tauri-gui: npm run check"
(cd "$TAURI_DIR" && npm run check) >/dev/null
pass "svelte-check"

echo "==> tauri-gui: npm run build"
(cd "$TAURI_DIR" && npm run build) >/dev/null
pass "vite build"

echo "==> tauri_bridge ($BRIDGE)"
run_bridge "presets" presets
run_bridge "toolchain-status" toolchain-status
run_bridge "faq" faq
run_bridge "dictionary-list placeholders" dictionary-list --kind placeholders

PROJECT="${TAURI_SMOKE_PROJECT:-}"
if [[ -z "$PROJECT" && -d "$ROOT/../Translated" ]]; then
  PROJECT="$(cd "$ROOT/../Translated" && pwd)"
fi
if [[ -n "$PROJECT" && -d "$PROJECT" ]]; then
  run_bridge "summary ($PROJECT)" summary --root "$PROJECT"
  run_bridge "google-modules" google-modules
else
  echo "  --  summary: пропуск (задайте TAURI_SMOKE_PROJECT=/path/Translated)"
fi

if [[ -x "$BIN" ]]; then
  echo "==> tauri binary (3s)"
  set +e
  timeout 3 "$BIN" >/dev/null 2>&1
  rc=$?
  set -e
  if [[ $rc -eq 0 || $rc -eq 124 ]]; then
    pass "бинарь стартует"
  else
    fail "бинарь не запустился (rc=$rc)"
  fi
else
  echo "  --  бинарь: нет $BIN (npm run tauri:build)"
fi

echo ""
echo "Smoke OK."
