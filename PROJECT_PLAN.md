# LocalMeetRecorder — Detailed Implementation Plan

This plan translates [readme.md](./readme.md) into an actionable, milestone-by-milestone engineering plan and documents architectural refinements discovered during codebase & environment review.

---

## 1. Key Findings & Improvements Over Draft README

1. **Consistent Branding:** Standardize on **LocalMeetRecorder** across the README, Chrome extension UI, backend, and React dashboard (while noting the repo directory `chrome_recorder`).
2. **Configurable Storage Directory (Drive Portability):**
   - `readme.md` sets `D:\MeetingRecordings` as the default. On Windows hosts without a `D:` drive (such as systems with only `C:` / `G:`), hardcoding `D:\MeetingRecordings` would fail at startup.
   - **Solution:** Read `LOCALMEETRECORDER_STORAGE_DIR` from `.env` / environment; if unset, use `D:\MeetingRecordings` when `D:\` exists, otherwise fall back to `%USERPROFILE%\MeetingRecordings` (e.g., `C:\Users\<user>\MeetingRecordings`).
3. **Session Token & Endpoint Security Alignment:**
   - `readme.md` shows `X-Recording-Token` in chunk upload headers, but `/api/recordings/start` did not return it, and `recordings` table had no column to persist it.
   - **Solution:** Generate a cryptographically random `recording_token` per session, store its SHA-256 hash in `recordings.session_token_hash`, return `recording_token` once in `POST /api/recordings/start`, and validate `X-Recording-Token` on `chunks`, `pause`, `resume`, `stop`, and `recover` (while keeping local dashboard read/manage endpoints protected by localhost binding + strict CORS + input validation).
4. **Chrome Tab Capture Audio Playback & Echo Prevention:**
   - In Chrome MV3 offscreen documents, `chrome.tabCapture` redirects tab audio into the captured `MediaStream` and mutes audible speakers unless routed back out.
   - **Solution:** Connect **only** the tab audio `MediaStreamAudioSourceNode` to `audioContext.destination` (so the user hears the interviewer normally), while connecting **both** tab audio and microphone `MediaStreamAudioSourceNode`s to a separate `MediaStreamAudioDestinationNode` feeding `MediaRecorder` (preventing microphone self-echo).
5. **MV3 Offscreen Microphone Permission Flow:**
   - Chrome offscreen documents cannot trigger interactive `getUserMedia` permission prompts.
   - **Solution:** Include a dedicated `permissions.html` / `permissions.js` helper page opened on demand from the popup when microphone permission is not yet `"granted"`.
6. **WebM Duration & Seekable Playback:**
   - MediaRecorder chunks concatenated server-side produce valid WebM, though browsers sometimes omit total duration metadata in streamed WebM headers.
   - **Solution:** Accept optional `duration_seconds` in `POST /api/recordings/{id}/stop` from the extension timer, store it in SQLite, and implement HTTP `Range` (`206 Partial Content`) in `GET /api/recordings/{id}/audio` for smooth dashboard seeking.
7. **Interrupted Session Recovery & DB Backups:**
   - Provide `POST /api/recordings/{id}/recover` to finalize any unclosed session that already uploaded chunks (e.g., after a browser/backend crash) and `POST /api/storage/backup` to create timestamped SQLite backups in `backups/`.

---

## 2. Step-by-Step Execution Milestones

| Milestone | Scope | Key Deliverables |
|---|---|---|
| **M1: Repo, Plan & README** | Align docs, `.gitignore`, env template | `.gitignore`, `PROJECT_PLAN.md`, updated `readme.md` |
| **M2: Backend Foundation** | FastAPI app, SQLite WAL schema, config, services, security, APIs | `backend/app/*`, `backend/run.py`, `backend/requirements.txt` |
| **M3: Backend Verification** | Comprehensive pytest suite (unit + API + security + recovery) | `backend/tests/*` passing 100% |
| **M4: Chrome Extension (MV3)** | Popup, background SW, offscreen mixer, mic permission helper, retry queue | `chrome-extension/*` |
| **M5: React + Vite Dashboard** | Overview stats, search/filter library, audio player, rename/download/delete, disk monitor | `dashboard/*` |
| **M6: Docs & Windows Scripts** | Architecture, API, Testing docs + PowerShell setup/start/stop scripts | `docs/*`, `scripts/*.ps1` |
| **M7: Final Verification** | End-to-end checks, test re-runs, production build validation | Verified workspace & final report |
