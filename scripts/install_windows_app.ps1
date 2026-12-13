param(
    [switch]$WithAutoStart,
    [switch]$RemoveAutoStart
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$VenvPythonW = Join-Path $BackendDir ".venv\Scripts\pythonw.exe"
$LauncherScript = Join-Path $BackendDir "LocalMeetRecorder.pyw"
$IconPath = Join-Path $PSScriptRoot "app_icon.ico"

if (-not (Test-Path $VenvPythonW)) {
    throw "Virtual environment pythonw.exe not found at $VenvPythonW. Run .\scripts\setup.ps1 first."
}

# Generate app_icon.ico if missing
& $VenvPython -c "import sys; sys.path.insert(0, r'$BackendDir'); from app.windows_app import ensure_app_ico; ensure_app_ico()"

function New-AppShortcut {
    param(
        [string]$ShortcutPath,
        [string]$Arguments = ""
    )
    $parent = Split-Path -Parent $ShortcutPath
    if (-not (Test-Path $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    $ws = New-Object -ComObject WScript.Shell
    $sc = $ws.CreateShortcut($ShortcutPath)
    $sc.TargetPath = $VenvPythonW
    $sc.Arguments = "`"$LauncherScript`" $Arguments".Trim()
    $sc.WorkingDirectory = $BackendDir
    $sc.IconLocation = $IconPath
    $sc.Description = "LocalMeetRecorder - Private Local Meeting Recorder"
    $sc.Save()
}

$DesktopPath = [Environment]::GetFolderPath("Desktop")
$StartMenuPrograms = [Environment]::GetFolderPath("Programs")
$StartupFolder = [Environment]::GetFolderPath("Startup")

$DesktopShortcut = Join-Path $DesktopPath "LocalMeetRecorder.lnk"
$StartMenuShortcut = Join-Path $StartMenuPrograms "LocalMeetRecorder.lnk"
$StartupShortcut = Join-Path $StartupFolder "LocalMeetRecorder.lnk"

New-AppShortcut -ShortcutPath $DesktopShortcut
New-AppShortcut -ShortcutPath $StartMenuShortcut

Write-Host "Created Desktop shortcut   : $DesktopShortcut" -ForegroundColor Green
Write-Host "Created Start Menu shortcut: $StartMenuShortcut" -ForegroundColor Green

if ($WithAutoStart) {
    New-AppShortcut -ShortcutPath $StartupShortcut -Arguments "--silent"
    Write-Host "Enabled Windows Startup    : $StartupShortcut" -ForegroundColor Green
} elseif ($RemoveAutoStart -and (Test-Path $StartupShortcut)) {
    Remove-Item $StartupShortcut -Force
    Write-Host "Removed Windows Startup shortcut." -ForegroundColor Yellow
}
