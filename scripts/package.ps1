$ErrorActionPreference = "Stop"
. "$PSScriptRoot\env.ps1"

if (-not $env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR = Join-Path $AsnamRoot "apps\desktop\src-tauri\target" }
$installRoot = if ($env:ASNAM_INSTALL_DIR) { $env:ASNAM_INSTALL_DIR } else { Join-Path $AsnamRoot "artifacts\ASNAM-AI-Studio" }
if ((Test-Path -LiteralPath $installRoot) -and (Get-ChildItem -LiteralPath $installRoot -Force | Select-Object -First 1)) { throw "Choose a new, empty ASNAM_INSTALL_DIR; packaging never overwrites an existing installation." }
$modelsRoot = if ($env:ASNAM_MODELS_DIR) { $env:ASNAM_MODELS_DIR } else { Join-Path $installRoot "models" }
$distRoot = Join-Path $installRoot "dist"
$portableDir = Join-Path $distRoot "portable"
$installerDir = Join-Path $distRoot "installer"
$runtimeDir = Join-Path $installRoot "runtime"
$runtimeBackend = Join-Path $runtimeDir "backend"
$runtimeVenv = Join-Path $runtimeDir "venv"

@(
    $installRoot,
    $runtimeDir,
    (Join-Path $installRoot "engines"),
    $modelsRoot,
    (Join-Path $installRoot "projects"),
    (Join-Path $installRoot "plugins"),
    (Join-Path $installRoot "assets"),
    (Join-Path $installRoot "cache"),
    (Join-Path $installRoot "config"),
    (Join-Path $installRoot "logs"),
    $portableDir,
    $installerDir
) | ForEach-Object { New-Item -ItemType Directory -Force -Path $_ | Out-Null }

Push-Location (Join-Path $AsnamRoot "apps\desktop")
npm run build
Pop-Location

$releaseDir = Join-Path $env:CARGO_TARGET_DIR "release"
$builtExe = Join-Path $releaseDir "asnam-ai-studio.exe"
if (-not (Test-Path $builtExe)) {
    $builtExe = Join-Path $releaseDir "ASNAM AI Studio.exe"
}
if (-not (Test-Path $builtExe)) {
    throw "Desktop executable was not produced."
}

$rootExe = Join-Path $installRoot "ASNAM AI Studio.exe"
$portableExe = Join-Path $portableDir "ASNAM AI Studio.exe"
Copy-Item $builtExe $rootExe -Force
Copy-Item $builtExe $portableExe -Force
$payloadDir = Join-Path $distRoot "payload"
New-Item -ItemType Directory -Force -Path $payloadDir | Out-Null
Copy-Item $builtExe (Join-Path $payloadDir "ASNAM AI Studio.exe") -Force

if (Test-Path $runtimeBackend) {
    throw "Runtime backend already exists; choose a fresh package folder."
}
Copy-Item (Join-Path $AsnamRoot "backend") $runtimeBackend -Recurse -Force

$pythonHome = Join-Path $AsnamRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $pythonHome)) { throw "Run scripts/setup.ps1 with official CPython 3.13 first." }
if (-not (Test-Path (Join-Path $runtimeVenv "Scripts\python.exe"))) {
    & $pythonHome -m venv $runtimeVenv
}
$runtimePython = Join-Path $runtimeVenv "Scripts\python.exe"
& $runtimePython -m pip install --upgrade pip
& $runtimePython -m pip install -r (Join-Path $AsnamRoot "backend\requirements.txt")

$installConfig = @{
    install_dir = $installRoot
    data_dir = $installRoot
    models_dir = $modelsRoot
    runtime_root = $installRoot
    source_root = $AsnamRoot
    version = "0.6.3"
} | ConvertTo-Json
$utf8 = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText((Join-Path $installRoot "asnam-install.json"), $installConfig, $utf8)
[System.IO.File]::WriteAllText((Join-Path $installRoot "config\paths.json"), (@{ data_dir = $installRoot; models_dir = $modelsRoot } | ConvertTo-Json), $utf8)
Set-Content -Path (Join-Path $portableDir "asnam-root.txt") -Value $installRoot -Encoding ascii
Set-Content -Path (Join-Path $installRoot "asnam-root.txt") -Value $installRoot -Encoding ascii
$portableRuntime = Join-Path $portableDir "runtime"
if (Test-Path $portableRuntime) {
    throw "Portable runtime already exists; choose a fresh package folder."
}
Copy-Item $runtimeDir $portableRuntime -Recurse -Force
[System.IO.File]::WriteAllText((Join-Path $portableDir "asnam-install.json"), $installConfig, $utf8)
$payloadRuntime = Join-Path $payloadDir "runtime"
if (Test-Path $payloadRuntime) {
    throw "Payload runtime already exists; choose a fresh package folder."
}
Copy-Item $runtimeDir $payloadRuntime -Recurse -Force
[System.IO.File]::WriteAllText((Join-Path $payloadDir "asnam-install.json"), $installConfig, $utf8)

$nsisDir = Join-Path $releaseDir "bundle\nsis"
if (Test-Path $nsisDir) {
    Copy-Item (Join-Path $nsisDir "*") $installerDir -Force
}

function New-StudioShortcut([string]$ShortcutPath, [string]$TargetPath, [string]$WorkingDirectory) {
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($ShortcutPath)
    $shortcut.TargetPath = $TargetPath
    $shortcut.WorkingDirectory = $WorkingDirectory
    $shortcut.WindowStyle = 1
    $shortcut.Description = "ASNAM AI Studio"
    $icon = Join-Path $AsnamRoot "apps\desktop\src-tauri\icons\icon.ico"
    if (Test-Path $icon) {
        $shortcut.IconLocation = $icon
    }
    $shortcut.Save()
}

$desktop = [Environment]::GetFolderPath("Desktop")
$startMenu = Join-Path ([Environment]::GetFolderPath("StartMenu")) "Programs"
New-Item -ItemType Directory -Force -Path $startMenu | Out-Null
New-StudioShortcut (Join-Path $desktop "ASNAM AI Studio.lnk") $rootExe $installRoot
New-StudioShortcut (Join-Path $startMenu "ASNAM AI Studio.lnk") $rootExe $installRoot

$setupSource = Join-Path $AsnamRoot "scripts\installer\Setup.cs"
$setupExe = Join-Path $installerDir "ASNAM-AI-Studio-Setup.exe"
$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if ((Test-Path $csc) -and (Test-Path $setupSource)) {
    & $csc /nologo /target:winexe /r:System.Windows.Forms.dll /r:System.Drawing.dll /out:$setupExe $setupSource
}

Write-Host "Root executable: $rootExe"
Write-Host "Portable executable: $portableExe"
Write-Host "Installer directory: $installerDir"
Write-Host "Desktop and Start Menu shortcuts now point at the root executable."
