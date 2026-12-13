$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$nodeVersionRaw = node -p "process.versions.node"
$nodeVersion = [version]$nodeVersionRaw
if ($nodeVersion -lt [version]'22.12.0') {
    throw "Node.js 22.12.0 or newer is required. Current version: $nodeVersionRaw"
}

$pythonVersionRaw = python -c "import sys; print('.'.join(map(str, sys.version_info[:3])))"
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11 or newer is required. Install Python and ensure python is on PATH.' }
$pythonVersion = [version]$pythonVersionRaw
if ($pythonVersion -lt [version]'3.11.0') {
    throw "Python 3.11 or newer is required. Current version: $pythonVersionRaw"
}

if (-not (Test-Path '.env')) {
    Copy-Item '.env.example' '.env'
    Write-Host 'Created .env from .env.example. Add GEMINI_API_KEY when you are ready to use Gemini.' -ForegroundColor Yellow
}

Write-Host 'Installing QA Studio dependencies...' -ForegroundColor Cyan
npm install
if ($LASTEXITCODE -ne 0) { throw 'npm install failed. Check network access and npm registry configuration.' }

if (-not (Test-Path '.venv\Scripts\python.exe')) {
    Write-Host 'Creating Python virtual environment...' -ForegroundColor Cyan
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python virtual environment creation failed.' }
}
$venvPython = (Resolve-Path '.venv\Scripts\python.exe').Path
Write-Host 'Installing Python backend dependencies...' -ForegroundColor Cyan
& $venvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'pip upgrade failed.' }
& $venvPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }

Write-Host 'Installing Playwright Chromium...' -ForegroundColor Cyan
& $venvPython -m playwright install chromium
if ($LASTEXITCODE -ne 0) { throw 'Playwright Chromium installation failed.' }

Write-Host ''
Write-Host 'Setup completed.' -ForegroundColor Green
Write-Host 'Start QA Studio with: npm run dev'
Write-Host 'Open: http://127.0.0.1:5173'
