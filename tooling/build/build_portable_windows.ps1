# Portable Windows: core + run.bat + zip.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)

$assemble = Join-Path $Root "tooling\build\assemble_windows_app.ps1"
& $assemble

$Version = Get-Date -Format 'yyyy.MM.dd'
$Dist = Join-Path $Root "var\dist"
$Zip = Join-Path $Dist "apk-translator-portable-${Version}-win.zip"
New-Item -ItemType Directory -Path $Dist -Force | Out-Null
if (Test-Path $Zip) { Remove-Item $Zip -Force }
Compress-Archive -Path (Join-Path $Root "windows_app") -DestinationPath $Zip -Force

Write-Host ""
Write-Host "Готово:"
Write-Host "  Папка:  $(Join-Path $Root 'windows_app')"
Write-Host "  Архив:  $Zip"
