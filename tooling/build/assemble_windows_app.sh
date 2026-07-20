#!/usr/bin/env bash
# Сборка готового windows_app\ для передачи пользователю.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="$ROOT/src"
WIN="$ROOT/windows_app"
CORE="$WIN/core"
EXE_NAME="APK Translator.exe"
export RUSTUP_HOME="${RUSTUP_HOME:-$HOME/.rustup}"
export CARGO_HOME="${CARGO_HOME:-$HOME/.cargo}"
[[ -f "$CARGO_HOME/env" ]] && source "$CARGO_HOME/env"

echo "==> $WIN/core (из src/)"
rm -rf "$CORE"
mkdir -p "$WIN/bin" "$CORE"

RSYNC_EXCLUDES=(--exclude .git --exclude __pycache__ --exclude '*.pyc' --exclude .cursor)
SCRIPT_EXCLUDES=(
  --exclude assemble_windows_app*
  --exclude build_portable*
  --exclude build_windows*
  --exclude tauri_smoke.sh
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

cat > "$WIN/run.bat" <<'BAT'
@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
set "AUTOMOTIVE_TRANSLATOR_ROOT=%~dp0core"
set "PATH=%AUTOMOTIVE_TRANSLATOR_ROOT%\vendor\apktools;%PATH%"

where python >nul 2>&1
if errorlevel 1 (
  echo Установите Python 3: https://www.python.org/downloads/
  echo Включите "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist "%AUTOMOTIVE_TRANSLATOR_ROOT%\gui.py" (
  echo Не найден: core\gui.py — пересоберите windows_app.
  pause
  exit /b 1
)

python -c "import PyQt6" 2>nul
if errorlevel 1 (
  echo Установка PyQt6...
  python -m pip install -r "%AUTOMOTIVE_TRANSLATOR_ROOT%\requirements\gui.txt"
  if errorlevel 1 ( pause & exit /b 1 )
)

python -c "import deep_translator" 2>nul
if errorlevel 1 (
  echo Установка deep-translator...
  python -m pip install -r "%AUTOMOTIVE_TRANSLATOR_ROOT%\requirements\fill-values-ru.txt"
  if errorlevel 1 ( pause & exit /b 1 )
)

cd /d "%AUTOMOTIVE_TRANSLATOR_ROOT%"
python gui.py %*
BAT

cat > "$WIN/run_tauri.bat" <<'BAT'
@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
set "AUTOMOTIVE_TRANSLATOR_ROOT=%~dp0core"
set "PATH=%AUTOMOTIVE_TRANSLATOR_ROOT%\vendor\apktools;%PATH%"
set "GUI_EXE=%~dp0bin\APK Translator.exe"

where python >nul 2>&1
if errorlevel 1 (
  echo Установите Python 3: https://www.python.org/downloads/
  pause
  exit /b 1
)

python -c "import deep_translator" 2>nul
if errorlevel 1 (
  python -m pip install -r "%AUTOMOTIVE_TRANSLATOR_ROOT%\requirements\tauri.txt"
  if errorlevel 1 ( pause & exit /b 1 )
)

if not exist "%GUI_EXE%" (
  echo Не найден: bin\APK Translator.exe
  echo Соберите на Windows: powershell -File tooling\build\build_windows_app.ps1
  pause
  exit /b 1
)
start "" "%GUI_EXE%" %*
BAT

build_exe() {
  local exe_src="$1"
  if [[ -f "$exe_src" ]]; then
    cp -a "$exe_src" "$WIN/bin/$EXE_NAME"
    echo "==> bin/$EXE_NAME"
    return 0
  fi
  return 1
}

echo "==> Сборка Windows exe…"
cd "$ROOT/tauri-gui"
[[ -d node_modules ]] || npm install --silent

if command -v cargo-xwin >/dev/null 2>&1; then
  rustup target add x86_64-pc-windows-msvc 2>/dev/null || true
  export RUSTUP_TOOLCHAIN="${RUSTUP_TOOLCHAIN:-stable}"
  if npm run tauri:build -- --runner cargo-xwin --target x86_64-pc-windows-msvc 2>&1; then
    EXE_SRC="$ROOT/tauri-gui/src-tauri/target/x86_64-pc-windows-msvc/release/tauri-gui.exe"
    build_exe "$EXE_SRC" && exit 0
  fi
fi

if command -v x86_64-w64-mingw32-gcc >/dev/null 2>&1; then
  rustup target add x86_64-pc-windows-gnu 2>/dev/null || true
  mkdir -p "$ROOT/.cargo"
  grep -q 'x86_64-pc-windows-gnu' "$ROOT/.cargo/config.toml" 2>/dev/null || cat >> "$ROOT/.cargo/config.toml" <<'CARGO'

[target.x86_64-pc-windows-gnu]
linker = "x86_64-w64-mingw32-gcc"
CARGO
  if npm run tauri:build -- --target x86_64-pc-windows-gnu 2>&1; then
    EXE_SRC="$ROOT/tauri-gui/src-tauri/target/x86_64-pc-windows-gnu/release/tauri-gui.exe"
    build_exe "$EXE_SRC" && exit 0
  fi
fi

echo "ОШИБКА: не удалось собрать .exe на этой машине." >&2
echo "На Windows: powershell -File tooling\\build\\build_windows_app.ps1" >&2
echo "==> core готов; bin/$EXE_NAME — соберите на Windows" >&2
exit 0
