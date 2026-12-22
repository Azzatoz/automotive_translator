#!/usr/bin/env bash
# Собрать portable-пакет для передачи другому пользователю (Linux).
# Результат: var/dist/apk-translator-portable/ + .tar.gz
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="$ROOT"
OUT="$ROOT/var/dist/apk-translator-portable"
VERSION="$(date +%Y.%m.%d)"

echo "==> Подготовка $OUT …"
rm -rf "$OUT"
mkdir -p "$OUT/core"

echo "==> Копирование backend (core/) из репозитория…"
RSYNC_EXCLUDES=(
  --exclude .git
  --exclude __pycache__
  --exclude '*.pyc'
  --exclude .cursor
  --exclude '*.bak*'
)
SCRIPT_EXCLUDES=(
  --exclude assemble_windows_app*
  --exclude build_portable*
  --exclude build_windows*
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
cd "\$DIR/core"
exec python3 gui.py "\$@"
EOF
chmod +x "$OUT/run.sh"

cat > "$OUT/README.txt" <<'EOF'
APK Translator — portable (Linux)
================================

Что внутри
  core/    — приложение (PyQt), словари, APK toolchain
  run.sh   — запуск

Требования: Linux x86_64, python3, PyQt6 (pip install -r core/requirements/gui.txt); для APK — java, adb.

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
