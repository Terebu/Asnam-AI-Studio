$ErrorActionPreference = "Stop"
. "$PSScriptRoot\env.ps1"

Push-Location (Join-Path $AsnamRoot "apps\desktop")
npm run dev
Pop-Location
