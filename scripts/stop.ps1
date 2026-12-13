$ErrorActionPreference = "SilentlyContinue"

$PidFile = Join-Path $PSScriptRoot ".pids.json"

if (Test-Path $PidFile) {
    $data = Get-Content -Path $PidFile -Raw | ConvertFrom-Json
    foreach ($procId in @($data.tray_pid, $data.backend_pid, $data.dashboard_pid)) {
        if ($procId) {
            Write-Host "Stopping process tree PID $procId ..."
            taskkill /PID $procId /T /F | Out-Null
        }
    }
    Remove-Item $PidFile -Force
    Write-Host "Stopped LocalMeetRecorder services." -ForegroundColor Green
} else {
    Write-Host "No tracked PID file found at $PidFile."
}
