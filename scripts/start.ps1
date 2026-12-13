param(
    [switch]$Dev
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$DashboardDir = Join-Path $RepoRoot "dashboard"
$PidFile = Join-Path $PSScriptRoot ".pids.json"

$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")

$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$VenvPythonW = Join-Path $BackendDir ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $VenvPython)) {
    throw "Backend virtual environment not found. Run .\scripts\setup.ps1 first."
}

if (Test-Path $PidFile) {
    Write-Host "Stopping previous tracked processes..."
    & (Join-Path $PSScriptRoot "stop.ps1")
}

if (-not $Dev) {
    # Ensure production dashboard bundle exists so FastAPI serves it at http://127.0.0.1:8000
    $DashboardDistIndex = Join-Path $DashboardDir "dist\index.html"
    if (-not (Test-Path $DashboardDistIndex) -and (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
        Write-Host "Building React dashboard bundle..." -ForegroundColor Cyan
        Push-Location $DashboardDir
        try {
            & npm.cmd run build
        } finally {
            Pop-Location
        }
    }

    $Launcher = Join-Path $BackendDir "LocalMeetRecorder.pyw"
    Write-Host "Starting LocalMeetRecorder in background (Windows System Tray)..." -ForegroundColor Cyan
    Start-Process -FilePath $VenvPythonW `
        -ArgumentList "`"$Launcher`"" `
        -WorkingDirectory $BackendDir `
        -WindowStyle Hidden

    $ready = $false
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 2
            if ($resp.status -eq "healthy") {
                $ready = $true
                break
            }
        } catch {
            # Still starting
        }
    }

    Write-Host ""
    if ($ready) {
        Write-Host "LocalMeetRecorder is running in the background (check your Windows System Tray)." -ForegroundColor Green
    } else {
        Write-Warning "LocalMeetRecorder launched, but http://127.0.0.1:8000/health did not respond within 10s. Check logs\application.log."
    }
    Write-Host "  Dashboard & API : http://127.0.0.1:8000"
    Write-Host "  Stop anytime    : Right-click tray icon -> Exit, or run .\scripts\stop.ps1"
    exit 0
}

# Developer mode: separate visible backend + Vite HMR dev server
Write-Host "Starting FastAPI backend (Dev mode) on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
$BackendProc = Start-Process -FilePath $VenvPython `
    -ArgumentList "run.py" `
    -WorkingDirectory $BackendDir `
    -PassThru `
    -WindowStyle Normal

$DashboardPid = $null
$NpmCmdObj = Get-Command npm.cmd -ErrorAction SilentlyContinue
if ($NpmCmdObj) {
    Write-Host "Starting React + Vite dev server on http://127.0.0.1:5173 ..." -ForegroundColor Cyan
    $DashboardProc = Start-Process -FilePath $NpmCmdObj.Source `
        -ArgumentList "run", "dev" `
        -WorkingDirectory $DashboardDir `
        -PassThru `
        -WindowStyle Normal
    $DashboardPid = $DashboardProc.Id
} else {
    Write-Warning "npm.cmd not found; Vite dev server was not started."
}

@{
    backend_pid = $BackendProc.Id
    dashboard_pid = $DashboardPid
    mode = "dev"
    started_at = (Get-Date).ToString("o")
} | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

Write-Host ""
Write-Host "LocalMeetRecorder Dev mode is running:" -ForegroundColor Green
Write-Host "  Backend API : http://127.0.0.1:8000/docs"
if ($DashboardPid) {
    Write-Host "  Dashboard   : http://127.0.0.1:5173"
}
Write-Host "Run .\scripts\stop.ps1 to stop all local services."
