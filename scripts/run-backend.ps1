$ErrorActionPreference = "Stop"
. "$PSScriptRoot\env.ps1"

$python = Join-Path $AsnamRoot ".venv\Scripts\python.exe"
$backend = Join-Path $AsnamRoot "backend"
$env:PYTHONPATH = $backend
Set-Location $backend
& $python -m asnam
