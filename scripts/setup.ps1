$ErrorActionPreference = "Stop"
. "$PSScriptRoot\env.ps1"

Write-Host "Setting up ASNAM AI Studio in $AsnamRoot"

$pythonCandidates = @(
    $env:ASNAM_PYTHON_BASE,
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe")
)
$basePython = $pythonCandidates | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } | Select-Object -First 1
if (-not $basePython) {
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
        throw "Python 3.13 was not found. Install the official CPython 3.13 build, not the Microsoft Store package."
    }
    $basePython = "py"
}

$venv = Join-Path $AsnamRoot ".venv"
if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) {
    if ($basePython -eq "py") {
        py -3.13 -m venv $venv
    } else {
        & $basePython -m venv $venv
    }
}

& (Join-Path $venv "Scripts\python.exe") -m pip install --upgrade pip
& (Join-Path $venv "Scripts\python.exe") -m pip install -r (Join-Path $AsnamRoot "backend\requirements.txt")

Push-Location (Join-Path $AsnamRoot "frontend")
npm install
Pop-Location

Push-Location (Join-Path $AsnamRoot "apps\desktop")
npm install
Pop-Location

Write-Host "Setup complete."
