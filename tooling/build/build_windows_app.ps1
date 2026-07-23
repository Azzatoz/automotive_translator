# Сборка exe и обновление windows_app\ (только для разработчика, НА Windows).
#   powershell -ExecutionPolicy Bypass -File scripts\build\build_windows_app.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$WinApp = Join-Path $Root "windows_app"
$TauriDir = Join-Path $Root "tauri-gui"

if (-not (Test-Path (Join-Path $WinApp "core\scripts\tauri_bridge.py"))) {
    Write-Host "==> core (нет windows_app\core — копируем)"
    & (Join-Path $Root "scripts\build\assemble_windows_app.ps1") -SkipTauri
}

Write-Host "==> tauri build"
Push-Location $TauriDir
try {
    if (-not (Test-Path "node_modules")) { npm install }
    $env:RUSTUP_TOOLCHAIN = if ($env:RUSTUP_TOOLCHAIN) { $env:RUSTUP_TOOLCHAIN } else { "stable" }
    npm run tauri:build
} finally {
    Pop-Location
}

$Release = Join-Path $TauriDir "src-tauri\target\release"
$Exe = Get-ChildItem -Path $Release -Filter "*.exe" -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -notmatch 'wix|msi|nsis|setup' } |
    Sort-Object Length -Descending |
    Select-Object -First 1
if (-not $Exe) { throw "Не найден release\*.exe" }

$Dest = Join-Path $WinApp "bin\APK Translator.exe"
New-Item -ItemType Directory -Path (Split-Path $Dest) -Force | Out-Null
Copy-Item $Exe.FullName $Dest -Force
Write-Host "==> $Dest"

$NsisDir = Join-Path $TauriDir "src-tauri\target\release\bundle\nsis"
$Setup = Get-ChildItem -Path $NsisDir -Filter "*setup.exe" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1
if ($Setup) {
    $SetupDest = Join-Path $WinApp "APK Translator Setup.exe"
    Copy-Item $Setup.FullName $SetupDest -Force
    Write-Host "==> $SetupDest (только GUI; для portable используйте run.bat + core\)"
}

Write-Host "Готово."
