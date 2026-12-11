# LocalMeetRecorder — System Architecture

## 1. Component Overview

LocalMeetRecorder is a three-tier local-first desktop/browser system running entirely on `127.0.0.1` on Windows 10/11:

1. **Chrome Extension (Manifest V3 — `chrome-extension/`)**
   - `popup.html` / `popup.js`: User controls, platform detection, live duration timer, microphone & backend status indicators.
   - `permissions.html` / `permissions.js`: Dedicated visible extension tab for granting Chrome microphone access (required because MV3 offscreen documents cannot open interactive permission prompts).
   - `background.js`: Service worker managing session state in `chrome.storage.session`, resolving `chrome.tabCapture.getMediaStreamId`, creating the offscreen document, and updating the toolbar badge.
   - `offscreen.html` / `offscreen.js` / `recorder.js`: Captures tab audio + microphone audio, mixes them with Web Audio API, records `audio/webm;codecs=opus` chunks every 5 seconds via `MediaRecorder`, buffers pending chunks in IndexedDB (`LocalMeetRecorderDB`), and uploads sequentially with exponential-backoff retry.

2. **Local FastAPI Backend (`backend/`)**
   - Strictly bound to `127.0.0.1:8000` (enforced by `Settings.ensure_loopback_host`).
   - Validates `Origin` headers (localhost dashboard origins and `chrome-extension://<32-char-id>`).
   - Authenticates active recording mutations (`chunks`, `pause`, `resume`, `stop`) using per-session `X-Recording-Token` (stored as SHA-256 hash in SQLite).
   - Stores temporary chunks atomically under `<storage_dir>/temp/<recording_id>/` and stream-concatenates them into `<storage_dir>/recordings/YYYY/MM/<recording_id>.webm` upon stop or recovery.
   - Persists metadata in SQLite (`<storage_dir>/database/recordings.db`) with `WAL` mode and foreign keys enabled.

3. **React + Vite Dashboard (`dashboard/`)**
   - Runs locally at `http://127.0.0.1:5173`.
   - Displays total recordings, total duration, storage used, available disk space, and low-disk warnings.
   - Supports searching, platform/date filtering, sorting, HTTP Range seekable playback, download, inline rename, interrupted-session recovery, SQLite backup, and confirmed deletion.

## 2. Web Audio Mixing & Echo Prevention

```text
Meeting Tab Stream ──► MediaStreamAudioSourceNode ──┬──► audioCtx.destination (User Speakers)
                                                    └──► MediaStreamAudioDestinationNode ──► MediaRecorder
Microphone Stream  ──► MediaStreamAudioSourceNode ──────► MediaStreamAudioDestinationNode
```

Routing the tab source to `audioCtx.destination` prevents Chrome `tabCapture` from muting the meeting tab for the user, while keeping the microphone disconnected from `audioCtx.destination` prevents microphone self-echo.
