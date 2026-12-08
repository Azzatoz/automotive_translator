# Копирует backend из репозитория → windows_app/core и (опционально) собирает Tauri exe.
param([switch]$SkipTauri)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Src = $Root
$WinApp = Join-Path $Root "windows_app"
$Core = Join-Path $WinApp "core"

Write-Host "==> windows_app\core"
if (Test-Path $Core) { Remove-Item $Core -Recurse -Force }
New-Item -ItemType Directory -Path $Core -Force | Out-Null

$CopyItems = @('scripts', 'library', 'gui_pkg', 'layout', 'data', 'vendor', 'requirements', 'framework-res', 'functions', 'tor')
$ExcludeDirs = @('.git', '__pycache__', '.cursor')
$ScriptExcludeFiles = @('*.bak*', 'assemble_windows_app*', 'build_portable*', 'build_windows*', 'tauri_smoke.sh')

foreach ($item in $CopyItems) {
    $srcPath = Join-Path $Src $item
    if (-not (Test-Path $srcPath)) { continue }
    $dst = Join-Path $Core $item
    $xd = $ExcludeDirs
    if ($item -eq "scripts") {
        robocopy $srcPath $dst /E /XF $ScriptExcludeFiles /NFL /NDL /NJH /NJS /nc /ns /np /XD $xd | Out-Null
    } else {
        robocopy $srcPath $dst /E /XF '*.bak*' /NFL /NDL /NJH /NJS /nc /ns /np /XD $xd | Out-Null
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
