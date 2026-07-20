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
  echo Соберите: powershell -ExecutionPolicy Bypass -File scripts\build\build_windows_app.ps1
  echo Или запустите PyQt: run_pyqt.bat
  pause
  exit /b 1
)
start "" "%GUI_EXE%" %*
