# LocalMeetRecorder — Testing & Verification Guide

## 1. Automated Backend Tests

Run from the repository root:

```powershell
.\backend\.venv\Scripts\pytest.exe backend\tests -v
```

Covered scenarios:
- Loopback-only host enforcement (`0.0.0.0` rejected).
- Recording ID validation and path-traversal protection.
- HTTP `Range` header parsing and `206 Partial Content` streaming.
- Full session lifecycle (`start` -> `chunks` -> duplicate chunk idempotency -> `pause` -> `resume` -> `stop` -> `list` -> `audio` -> `download` -> `rename` -> `storage/usage` -> `storage/backup` -> `delete`).
- `X-Recording-Token` authentication & disallowed `Origin` rejection (`403`).
- Chunk size limit and empty-recording finalization rejection (`400`).
- Interrupted session recovery across a simulated backend restart.

## 2. Dashboard Production Build Check

```powershell
Set-Location dashboard
npm run build
```

## 3. Chrome Extension Manual Verification (Developer Mode)

1. Start the Windows background tray app (or double-click the **LocalMeetRecorder** Desktop shortcut):
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1
   ```
   *(For frontend Vite HMR development mode, run `.\scripts\start.ps1 -Dev`.)*
2. Open `chrome://extensions/` in Google Chrome and enable **Developer mode**.
3. Click **Load unpacked** and select `chrome-extension/`.
4. Open a Google Meet or Microsoft Teams Web tab.
5. Click **LocalMeetRecorder** in the Chrome toolbar:
   - Verify `Storage Backend: Connected`.
   - Click **Grant** next to `Microphone` if permission is needed and allow access.
   - Click **START RECORDING**, speak into your microphone while meeting audio plays, pause/resume, then click **STOP RECORDING**.
6. Click **Open Recording Dashboard** (`http://127.0.0.1:8000` in background app mode, or `http://127.0.0.1:5173` in `-Dev` mode), play the saved `.webm` recording, test seek/volume/speed, rename, download, and delete.

## 4. Recovery & Backup

- Click **Backup SQLite Database** in the dashboard (or `POST /api/storage/backup`) to save a snapshot under `<storage_dir>\backups\`.
- If Chrome or the backend stopped mid-meeting, open the dashboard and click **Recover** on the interrupted entry to finalize already-uploaded chunks into a playable `.webm` file.
