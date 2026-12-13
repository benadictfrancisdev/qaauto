$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

if (-not (Test-Path 'node_modules') -or -not (Test-Path '.venv\Scripts\python.exe')) {
    throw 'Dependencies are missing. Run .\scripts\setup-windows.ps1 first.'
}
if (-not (Test-Path '.env')) {
    throw '.env is missing. Run .\scripts\setup-windows.ps1 first.'
}

npm run dev
