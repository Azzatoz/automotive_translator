# Копирует src/ → windows_app/core и (опционально) собирает Tauri exe.
param([switch]$SkipTauri)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Src = Join-Path $Root "src"
$WinApp = Join-Path $Root "windows_app"
$Core = Join-Path $WinApp "core"

Write-Host "==> windows_app\core (из src\)"
if (Test-Path $Core) { Remove-Item $Core -Recurse -Force }
New-Item -ItemType Directory -Path $Core -Force | Out-Null

$CopyItems = @('scripts', 'library', 'gui_pkg', 'layout', 'data', 'vendor', 'requirements', 'framework-res', 'functions', 'tor')
$ExcludeDirs = @('.git', '__pycache__', '.cursor')
$ScriptExcludeFiles = @('assemble_windows_app*', 'build_portable*', 'build_windows*', 'tauri_smoke.sh')

foreach ($item in $CopyItems) {
    $srcPath = Join-Path $Src $item
    if (-not (Test-Path $srcPath)) { continue }
    $dst = Join-Path $Core $item
    $xd = $ExcludeDirs
    if ($item -eq "scripts") {
        robocopy $srcPath $dst /E /XF $ScriptExcludeFiles /NFL /NDL /NJH /NJS /nc /ns /np /XD $xd | Out-Null
    } else {
        robocopy $srcPath $dst /E /NFL /NDL /NJH /NJS /nc /ns /np /XD $xd | Out-Null
    }
    if ($LASTEXITCODE -ge 8) { throw "robocopy $item failed" }
    Write-Host "  $item"
}

Copy-Item (Join-Path $Root "gui.py") (Join-Path $Core "gui.py") -Force
Write-Host "  gui.py"

@('data\dictionaries', 'data\pending', 'data\resolutions', 'reports', 'checkpoints') | ForEach-Object {
    $p = Join-Path $Core $_
    if (-not (Test-Path $p)) { New-Item -ItemType Directory -Path $p -Force | Out-Null }
}

$RunBat = @'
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
  echo Включите "Add python.exe to PATH".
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
  echo Соберите: powershell -File tooling\build\build_windows_app.ps1
  pause
  exit /b 1
)
start "" "%GUI_EXE%" %*
'@

Set-Content -Path (Join-Path $WinApp "run.bat") -Value $RunBat -Encoding UTF8

$RunPyqt = @'
@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
set "AUTOMOTIVE_TRANSLATOR_ROOT=%~dp0core"
set "PATH=%AUTOMOTIVE_TRANSLATOR_ROOT%\vendor\apktools;%PATH%"

where python >nul 2>&1
if errorlevel 1 (
  echo Установите Python 3.
  pause
  exit /b 1
)

python -c "import PyQt6" 2>nul
if errorlevel 1 (
  python -m pip install -r "%AUTOMOTIVE_TRANSLATOR_ROOT%\requirements\gui.txt"
)

cd /d "%AUTOMOTIVE_TRANSLATOR_ROOT%"
python gui.py %*
'@

Set-Content -Path (Join-Path $WinApp "run_pyqt.bat") -Value $RunPyqt -Encoding UTF8

if ($SkipTauri) {
    Write-Host "SkipTauri — core готов, exe не собираем"
    exit 0
}

$BuildPs1 = Join-Path $Root "tooling\build\build_windows_app.ps1"
if (Test-Path $BuildPs1) {
    & $BuildPs1
} else {
    Write-Host "Нет $BuildPs1 — core готов без exe"
}
