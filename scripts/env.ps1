# Shared development environment for ASNAM AI Studio.
$script:AsnamRoot = Split-Path -Parent $PSScriptRoot
$env:ASNAM_ROOT = $script:AsnamRoot
if ($env:ASNAM_TOOLCHAIN_DIR) {
    if (-not $env:RUSTUP_HOME) { $env:RUSTUP_HOME = Join-Path $env:ASNAM_TOOLCHAIN_DIR "rustup" }
    if (-not $env:CARGO_HOME) { $env:CARGO_HOME = Join-Path $env:ASNAM_TOOLCHAIN_DIR "cargo" }
}
$cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE ".cargo" }
$cargoBin = Join-Path $cargoHome "bin"
if (Test-Path $cargoBin) { $env:PATH = "$cargoBin;$env:PATH" }
$venvPython = Join-Path $script:AsnamRoot ".venv\Scripts\python.exe"
if (Test-Path $venvPython) {
    $env:ASNAM_PYTHON = $venvPython
}
