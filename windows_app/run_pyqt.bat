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
