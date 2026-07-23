# fill_values_ru_from_library.py — библиотека → values-ru; отчёт в reports/
$ErrorActionPreference = 'Stop'

$ScriptsDir = $PSScriptRoot
$RepoRoot = (Resolve-Path (Join-Path $ScriptsDir '..')).Path
$ProjectRoot = (Resolve-Path (Join-Path $RepoRoot '..')).Path

function Get-PythonCommand {
    if ($env:PYTHON) {
        return @{ Executable = $env:PYTHON; Prefix = @() }
    }

    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python) {
        return @{ Executable = $python.Source; Prefix = @() }
    }

    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        & py -3 -c "import sys" 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            return @{ Executable = $py.Source; Prefix = @('-3') }
        }
    }

    $python3 = Get-Command python3 -ErrorAction SilentlyContinue
    if ($python3) {
        return @{ Executable = $python3.Source; Prefix = @() }
    }

    throw "Python не найден. Установите Python или задайте переменную окружения PYTHON."
}

function Resolve-ExistingDirectory([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
        return $null
    }
    return (Resolve-Path -LiteralPath $Path).Path
}

function Expand-UserPath([string]$Path) {
    if ($Path -match '^~([\\/]|$)') {
        return Join-Path $HOME $Path.Substring(1).TrimStart('\', '/')
    }
    return $Path
}

$RootPresetLabels = New-Object System.Collections.Generic.List[string]
$RootPresetPaths = New-Object System.Collections.Generic.List[string]

function Add-RootPreset([string]$Label, [string]$Path) {
    $resolved = Resolve-ExistingDirectory $Path
    if ($null -eq $resolved) { return }
    if ($RootPresetPaths -contains $resolved) { return }
    [void]$RootPresetLabels.Add($Label)
    [void]$RootPresetPaths.Add($resolved)
}

Add-RootPreset 'Текущий проект (On translate)' $ProjectRoot
Add-RootPreset 'Dorest translate/Translated' (Join-Path $ProjectRoot '..\Translated')

foreach ($candidate in @(
        (Join-Path $ProjectRoot '..\..\Rest 4.1.1\Translated'),
        (Join-Path $ProjectRoot '..\..\Dorest 3.2.0\dorest 320')
    )) {
    $resolved = Resolve-ExistingDirectory $candidate
    if ($null -eq $resolved) { continue }
    if ($candidate -like '*Rest 4.1.1*') {
        Add-RootPreset 'Rest 4.1.1/Translated' $candidate
    }
    elseif ($candidate -like '*dorest 320*') {
        Add-RootPreset 'Dorest 3.2.0/dorest 320' $candidate
    }
    else {
        Add-RootPreset ((Split-Path (Split-Path $candidate -Parent) -Leaf) + '/' + (Split-Path $candidate -Leaf)) $candidate
    }
}

function Invoke-InteractiveFill {
    Write-Host ''
    Write-Host '=== Перевод APK → values-ru ==='
    Write-Host ''
    Write-Host 'С какого языка переводить (оригинал в res/values)?'
    Write-Host '  1) Китайский (zh-CN)'
    Write-Host '  2) Английский (en)'
    do {
        $langChoice = Read-Host 'Выберите язык [1-2]'
        switch ($langChoice) {
            '1' { $script:SourceLang = 'zh-CN'; break }
            '2' { $script:SourceLang = 'en'; break }
            default { Write-Host 'Введите 1 или 2.'; $script:SourceLang = $null }
        }
    } while (-not $script:SourceLang)
    Write-Host ("→ --source-lang {0}" -f $script:SourceLang)
    Write-Host ''

    $defaultRoot = if ($RootPresetPaths.Count -gt 0) { $RootPresetPaths[0] } else { $ProjectRoot }
    Write-Host 'Папка --root: внутри лежат модули *_src с res/values и res/values-ru.'
    Write-Host ''
    for ($i = 0; $i -lt $RootPresetLabels.Count; $i++) {
        Write-Host ("  {0}) {1}" -f ($i + 1), $RootPresetLabels[$i])
    }
    $manualIdx = $RootPresetLabels.Count + 1
    Write-Host ("  {0}) Ввести путь вручную" -f $manualIdx)

    do {
        $rootChoice = Read-Host ("Выберите каталог [1-{0}]" -f $manualIdx)
        $idx = 0
        if (-not [int]::TryParse($rootChoice, [ref]$idx)) {
            Write-Host 'Введите номер из списка.'
            continue
        }
        if ($idx -ge 1 -and $idx -le $RootPresetPaths.Count) {
            $script:RootPath = $RootPresetPaths[$idx - 1]
            break
        }
        if ($idx -eq $manualIdx) {
            $inputPath = Read-Host ("Путь к каталогу [{0}]" -f $defaultRoot)
            if ([string]::IsNullOrWhiteSpace($inputPath)) { $inputPath = $defaultRoot }
            $script:RootPath = Expand-UserPath $inputPath
            break
        }
        Write-Host 'Введите номер из списка.'
    } while ($true)

    if (-not (Test-Path -LiteralPath $script:RootPath -PathType Container)) {
        throw ("Ошибка: каталог не найден: {0}" -f $script:RootPath)
    }
    $script:RootPath = (Resolve-Path -LiteralPath $script:RootPath).Path
    Write-Host ("→ --root {0}" -f $script:RootPath)
    Write-Host ''

    return @{
        RootPath   = $script:RootPath
        SourceLang = $script:SourceLang
    }
}

function Invoke-Python {
    param(
        [Parameter(Mandatory = $true)]$Python,
        [switch]$AllowFailure,
        [Parameter(ValueFromRemainingArguments = $true)][object[]]$PyArgs
    )
    $allArgs = @()
    if ($Python.Prefix) { $allArgs += $Python.Prefix }
    $allArgs += $PyArgs
    & $Python.Executable @allArgs
    if (-not $AllowFailure -and $LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
    return $LASTEXITCODE
}

$scriptArgs = @($args)
if ($scriptArgs.Count -eq 0) {
    $interactive = Invoke-InteractiveFill
    $scriptArgs = @('--root', $interactive.RootPath, '--source-lang', $interactive.SourceLang)
}

$python = Get-PythonCommand
$env:PYTHONUNBUFFERED = '1'
$pyScript = Join-Path $ScriptsDir 'fill_values_ru_from_library.py'
Invoke-Python $python $pyScript @scriptArgs
exit $LASTEXITCODE
