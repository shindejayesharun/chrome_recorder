$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$DashboardDir = Join-Path $RepoRoot "dashboard"
$PidFile = Join-Path $PSScriptRoot ".pids.json"

$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")

$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    throw "Backend virtual environment not found. Run .\scripts\setup.ps1 first."
}

if (Test-Path $PidFile) {
    Write-Host "Stopping previous tracked processes..."
    & (Join-Path $PSScriptRoot "stop.ps1")
}

Write-Host "Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
$BackendProc = Start-Process -FilePath $VenvPython `
    -ArgumentList "run.py" `
    -WorkingDirectory $BackendDir `
    -PassThru `
    -WindowStyle Normal

$DashboardPid = $null
if (Get-Command npm -ErrorAction SilentlyContinue) {
    Write-Host "Starting React + Vite dashboard on http://127.0.0.1:5173 ..." -ForegroundColor Cyan
    $NpmCmd = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
    if (-not $NpmCmd) { $NpmCmd = "npm" }
    $DashboardProc = Start-Process -FilePath $NpmCmd `
        -ArgumentList "run", "dev" `
        -WorkingDirectory $DashboardDir `
        -PassThru `
        -WindowStyle Normal
    $DashboardPid = $DashboardProc.Id
} else {
    Write-Warning "npm not found; dashboard was not started."
}

@{
    backend_pid = $BackendProc.Id
    dashboard_pid = $DashboardPid
    started_at = (Get-Date).ToString("o")
} | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

Write-Host ""
Write-Host "LocalMeetRecorder is running:" -ForegroundColor Green
Write-Host "  Backend API : http://127.0.0.1:8000/docs"
if ($DashboardPid) {
    Write-Host "  Dashboard   : http://127.0.0.1:5173"
}
Write-Host "Run .\scripts\stop.ps1 to stop all local services."
