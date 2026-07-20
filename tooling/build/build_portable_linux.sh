#!/usr/bin/env bash
# Собрать portable-пакет для передачи другому пользователю (Linux).
# Результат: var/dist/apk-translator-portable/ + .tar.gz
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="$ROOT/src"
TAURI_DIR="$ROOT/tauri-gui"
OUT="$ROOT/var/dist/apk-translator-portable"
VERSION="$(grep '"version"' "$TAURI_DIR/src-tauri/tauri.conf.json" | head -1 | sed 's/.*: *"\([^"]*\)".*/\1/')"

export RUSTUP_HOME="${RUSTUP_HOME:-$HOME/.rustup}"
export CARGO_HOME="${CARGO_HOME:-$HOME/.cargo}"
if [[ -f "$CARGO_HOME/env" ]]; then
  # shellcheck source=/dev/null
  source "$CARGO_HOME/env"
fi

echo "==> Сборка Tauri (release)…"
cd "$TAURI_DIR"
if [[ "${SKIP_TAURI_BUILD:-}" == "1" ]]; then
  echo "    SKIP_TAURI_BUILD=1 — используем существующий бинарь"
else
  export RUSTUP_TOOLCHAIN="${RUSTUP_TOOLCHAIN:-stable}"
  npm run tauri:build
fi

BUNDLE="$TAURI_DIR/src-tauri/target/release/bundle"
APPIMAGE="$(find "$BUNDLE/appimage" -maxdepth 1 -name '*.AppImage' -print -quit 2>/dev/null || true)"
DEB="$(find "$BUNDLE/deb" -maxdepth 1 -name '*.deb' -print -quit 2>/dev/null || true)"

if [[ -z "$APPIMAGE" && -z "$DEB" ]]; then
  echo "Не найден .AppImage или .deb в $BUNDLE" >&2
  exit 1
fi

echo "==> Подготовка $OUT …"
rm -rf "$OUT"
mkdir -p "$OUT/core" "$OUT/bin"

if [[ -n "$APPIMAGE" ]]; then
  cp -a "$APPIMAGE" "$OUT/bin/"
  LAUNCHER='exec "$DIR/bin/"*.AppImage "$@"'
else
  cp -a "$DEB" "$OUT/bin/"
  LAUNCHER='echo "Установите .deb: sudo dpkg -i \"$DIR/bin\"/*.deb"; echo "Затем: export AUTOMOTIVE_TRANSLATOR_ROOT=\"$DIR/core\""; exit 1'
fi

echo "==> Копирование backend (core/) из src/…"
RSYNC_EXCLUDES=(
  --exclude .git
  --exclude __pycache__
  --exclude '*.pyc'
  --exclude .cursor
)
SCRIPT_EXCLUDES=(
  --exclude assemble_windows_app*
  --exclude build_portable*
  --exclude build_windows*
  --exclude tauri_smoke.sh
)

for item in scripts library gui_pkg layout data vendor requirements framework-res functions tor; do
  if [[ -e "$SRC/$item" ]]; then
    if [[ "$item" == "scripts" ]]; then
      rsync -a "${RSYNC_EXCLUDES[@]}" "${SCRIPT_EXCLUDES[@]}" "$SRC/$item/" "$OUT/core/$item/"
    else
      rsync -a "${RSYNC_EXCLUDES[@]}" "$SRC/$item" "$OUT/core/"
    fi
  fi
done

cp -a "$ROOT/gui.py" "$OUT/core/gui.py"
mkdir -p "$OUT/core/reports" "$OUT/core/checkpoints" \
  "$OUT/core/data/dictionaries" "$OUT/core/data/pending" "$OUT/core/data/resolutions"

cat > "$OUT/run.sh" <<EOF
#!/usr/bin/env bash
# Запуск portable APK Translator
set -euo pipefail
DIR="\$(cd "\$(dirname "\$0")" && pwd)"
export AUTOMOTIVE_TRANSLATOR_ROOT="\$DIR/core"
export PATH="\$DIR/core/vendor/apktools:\$PATH"
if ! command -v python3 >/dev/null; then
  echo "Нужен python3. Установите: sudo apt install python3 python3-pip" >&2
  exit 1
fi
if ! python3 -c "import deep_translator" 2>/dev/null; then
  echo "Установка Python-зависимостей…"
  python3 -m pip install --user -r "\$DIR/core/requirements/tauri.txt"
fi
$LAUNCHER
EOF
chmod +x "$OUT/run.sh"

cat > "$OUT/README.txt" <<'EOF'
APK Translator — portable (Linux)
================================

Что внутри
  bin/     — графическое приложение (.AppImage)
  core/    — скрипты перевода, словари, APK toolchain
  run.sh   — запуск

Требования: Linux x86_64, python3, pip; для APK — java, adb.

Установка: распакуйте архив, chmod +x run.sh, ./run.sh
Папка проекта (Translated/) — отдельно, укажите в GUI.
EOF

mkdir -p "$ROOT/var/dist"
ARCHIVE="$ROOT/var/dist/apk-translator-portable-${VERSION}-linux.tar.gz"
tar -C "$ROOT/var/dist" -czf "$ARCHIVE" "$(basename "$OUT")"

echo ""
echo "Готово:"
echo "  Папка:   $OUT"
echo "  Архив:   $ARCHIVE"
