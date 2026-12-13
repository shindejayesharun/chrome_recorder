$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$DashboardDir = Join-Path $RepoRoot "dashboard"

Write-Host "=== LocalMeetRecorder Setup ===" -ForegroundColor Cyan

# 1. Refresh PATH in case Node.js was recently installed
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")

# 2. Python virtual environment & backend dependencies
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python 3.11+ is required but was not found on PATH."
}

$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating Python virtual environment..."
    python -m venv (Join-Path $BackendDir ".venv")
}

Write-Host "Installing backend Python packages..."
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r (Join-Path $BackendDir "requirements.txt")

$EnvFile = Join-Path $BackendDir ".env"
$EnvExample = Join-Path $BackendDir ".env.example"
if (-not (Test-Path $EnvFile) -and (Test-Path $EnvExample)) {
    Copy-Item $EnvExample $EnvFile
    Write-Host "Created backend\.env from .env.example"
}

# 3. Dashboard dependencies & production build
$NpmCmdObj = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $NpmCmdObj) {
    Write-Warning "Node.js / npm.cmd was not found on PATH. Install OpenJS.NodeJS.LTS before building the React dashboard."
} else {
    Write-Host "Installing dashboard npm packages and building production bundle..."
    Push-Location $DashboardDir
    try {
        & $NpmCmdObj.Source install
        & $NpmCmdObj.Source run build
    } finally {
        Pop-Location
    }
}

# 4. Install Windows Desktop & Start Menu shortcuts
Write-Host "Creating Windows app shortcuts..."
& (Join-Path $PSScriptRoot "install_windows_app.ps1")

Write-Host ""
Write-Host "Setup complete!" -ForegroundColor Green
Write-Host "Next steps:"
Write-Host "  1. Double-click 'LocalMeetRecorder' on your Desktop or Start Menu (or run .\scripts\start.ps1)"
Write-Host "  2. In Chrome -> chrome://extensions -> Developer mode -> Load unpacked -> select chrome-extension\"
