# LocalMeetRecorder (ChromeRecorder)
## Project Requirements, Architecture & Development Roadmap

**Project Type:** Personal Chrome Meeting Recorder  
**Version:** 1.0 – MVP  
**Platform:** Windows 10 / Windows 11  
**Storage:** Local Windows filesystem  
**Primary Goal:** Build a private alternative to SeaMeet without cloud storage or subscription costs.

---

# 1. Project Overview

## 1.1 Objective

Develop a personal meeting recording application that captures audio from online interviews and meetings using a Chrome extension.

The application must capture:
- Interviewer's voice from the meeting tab.
- My voice from the computer microphone.
- Both audio sources combined into one recording.
- Recording metadata such as meeting title, date, duration, and file size.

All recordings must be saved directly to the local Windows computer.

The application must not depend on third-party recording services or cloud storage.

## 1.2 Primary Use Cases

1. Record technical interviews conducted through Google Meet.
2. Record interviews conducted through Microsoft Teams Web.
3. Record both interviewer and candidate audio.
4. Stop and resume recording when required.
5. Save completed recordings to local storage.
6. Browse previous recordings.
7. Play recordings through a dashboard.
8. Download, rename, and delete recordings.
9. Monitor available disk space.

## 1.3 Project Constraints

- Single-user application.
- Local-first architecture.
- No mandatory internet connection after software installation.
- No cloud database.
- No external recording API.
- No paid transcription API.
- No mandatory Chrome Web Store publication.
- No user registration or cloud authentication.

---

# 2. Technology Stack

| Layer | Technology | Responsibility |
|---|---|---|
| Browser extension | Chrome Manifest V3 | Recording controls |
| Extension language | JavaScript | Extension logic |
| Audio capture | Chrome Tab Capture API | Meeting audio |
| Microphone | getUserMedia | User microphone |
| Audio processing | Web Audio API | Mix audio sources |
| Recording | MediaRecorder API | Generate WebM |
| Backend | Python 3.11+ / FastAPI | Local recording management |
| Database | SQLite | Recording metadata |
| Frontend | React + Vite | Dashboard |
| Styling | CSS / Tailwind CSS | UI |
| HTTP communication | Fetch API | Extension-to-backend communication |
| Local storage | Windows filesystem | Permanent recordings |
| Development | VS Code / Git | Development workflow |

All core technologies are available without mandatory licensing or subscription costs.

---

# 3. High-Level System Architecture

```text
                  USER
                   |
                   |
             Google Chrome
                   |
           Chrome Extension
                   |
             Start Recording
                   |
          Chrome Tab Capture API
                   |
          +--------+--------+
          |                 |
     Meeting Audio     Microphone Audio
          |                 |
          +--------+--------+
                   |
             Web Audio API
                   |
            Audio Destination
                   |
              MediaRecorder
                   |
          Generate WebM Chunks
                   |
                   |
          Local FastAPI Backend
             localhost:8000
                   |
            Recording Service
                   |
          Chunk Upload Manager
                   |
          +--------+---------+
          |                  |
       SQLite           Windows Disk
      Metadata          Recording Files
          |                  |
          +--------+---------+
                   |
              React Dashboard
                   |
          +--------+---------+
          |        |         |
        Play    Download   Delete
```

## 3.1 Architectural Principles

1. Chrome extension handles browser-level audio capture.
2. FastAPI handles file management and recording metadata.
3. SQLite stores recording information.
4. Windows filesystem stores permanent audio files.
5. React provides the recording management interface.
6. All communication between components happens locally.
7. No audio data should be uploaded to external servers.

---

# 4. Detailed Functional Requirements

## 4.1 Chrome Extension

The extension is the primary interface for recording.

### Required functionality

- Start recording.
- Stop recording.
- Pause recording.
- Resume recording.
- Display recording status.
- Display elapsed recording duration.
- Display microphone permission status.
- Display backend connection status.
- Handle microphone permission errors.
- Handle unsupported meeting tabs.
- Notify the user when recording is completed.

### Extension UI

The popup should contain:

```text
--------------------------------
       LocalMeetRecorder
--------------------------------

Status: Ready

Meeting Platform:
Google Meet

Microphone:
Connected

Storage Backend:
Connected

--------------------------------
       [ START RECORDING ]
--------------------------------

       [ PAUSE ]

       [ STOP RECORDING ]

--------------------------------
Recording Duration: 00:00:00

Storage: Local Windows Disk

[ Open Recording Dashboard ]
--------------------------------
```

### Chrome Extension Components

**manifest.json**
- Extension metadata.
- Manifest version 3.
- Permissions.
- Background service worker.
- Popup configuration.
- Offscreen document permissions.

**background.js**
- Handle extension lifecycle.
- Detect active tab.
- Receive recording commands.
- Obtain tab capture stream ID.
- Coordinate recording through the offscreen document.

**offscreen.html**
- Hidden document for audio processing.
- Hosts recording-related media APIs.

**permissions.html / permissions.js**
- Dedicated extension helper page opened when microphone permission is not yet granted (since Chrome MV3 offscreen documents cannot show interactive `getUserMedia` permission prompts).

**offscreen.js**
- Capture meeting audio.
- Capture microphone audio.
- Mix audio sources (route meeting audio to `audioContext.destination` so playback remains audible, and mix meeting + microphone into a `MediaStreamAudioDestinationNode` for recording without mic echo).
- Initialize MediaRecorder.
- Generate audio chunks.
- Send chunks to FastAPI with retry/buffering.
- Finalize recording.

**popup.html / popup.js**
- Recording controls.
- Display current status.
- Display elapsed time.
- Show error messages.

---

# 5. Audio Capture and Processing

## 5.1 Audio Sources

The application must capture two sources:

**Source 1: Meeting tab audio**
- Capture audio from the active Google Meet or Teams Web tab.
- Use Chrome Tab Capture API.
- Preserve normal meeting audio playback.

**Source 2: Microphone audio**
- Request microphone access.
- Capture the user's voice using getUserMedia.
- Handle microphone permission errors.

## 5.2 Audio Mixing

Use Web Audio API.

```text
Meeting Audio Stream
        |
        v
MediaStreamAudioSourceNode
        |
        +------------------+
                           |
                           v
                    AudioContext
                           |
        +------------------+
        |
Microphone Audio Stream
        |
MediaStreamAudioSourceNode
        |
        v
Audio Destination
        |
        v
Combined MediaStream
        |
        v
MediaRecorder
```

The initial MVP should generate one combined WebM recording.

## 5.3 Recording Configuration

Initial target configuration:

- Container: WebM.
- Audio codec: Opus, where supported.
- Sample rate: Browser-supported audio rate.
- Channels: Stereo where supported; mono is acceptable if mixing is correct.
- Chunk interval: 5 seconds.
- Output: One finalized WebM file per meeting.

Check browser-supported codecs using MediaRecorder.isTypeSupported() instead of assuming a codec is available.

## 5.4 Recording Reliability

The application should:
- Avoid keeping the entire recording in browser memory.
- Upload chunks incrementally.
- Maintain chunk sequence numbers.
- Handle duplicate chunk uploads.
- Retry failed uploads.
- Maintain recording status.
- Finalize incomplete recordings where possible.
- Report disk-full and write failures.

Temporary buffering is allowed for failed uploads, but permanent storage must remain on the Windows filesystem.

---

# 6. Local FastAPI Backend

The backend will run on the user's Windows computer.

Default address:

http://127.0.0.1:8000

## 6.1 Responsibilities

- Start recording sessions.
- Accept recording chunks.
- Store audio chunks.
- Finalize recording files.
- Save metadata.
- Retrieve recording history.
- Stream audio for playback.
- Download recordings.
- Delete recordings.
- Calculate storage usage.
- Handle errors and interrupted sessions.

## 6.2 API Design

### Recording APIs

| Method | Endpoint | Description |
|---|---|---|
| GET | /health | Backend health |
| POST | /api/recordings/start | Start recording session |
| POST | /api/recordings/{id}/chunks | Upload audio chunk |
| POST | /api/recordings/{id}/stop | Finalize recording |
| POST | /api/recordings/{id}/pause | Pause session |
| POST | /api/recordings/{id}/resume | Resume session |
| POST | /api/recordings/{id}/recover | Recover/finalize interrupted session |
| GET | /api/recordings | Get recording history (search, filter, sort) |
| GET | /api/recordings/{id} | Get recording details |
| GET | /api/recordings/{id}/audio | Stream audio (supports HTTP Range requests) |
| GET | /api/recordings/{id}/download | Download recording |
| PATCH | /api/recordings/{id} | Rename recording |
| DELETE | /api/recordings/{id} | Delete recording |
| GET | /api/storage/usage | Get disk usage and low-space warning |
| POST | /api/storage/backup | Create SQLite database backup |

### Example: Start Recording

POST /api/recordings/start

Request:

```json
{
  "meeting_title": "Python Lead Interview",
  "platform": "google_meet",
  "audio_format": "webm",
  "audio_mode": "combined"
}
```

Response:

```json
{
  "recording_id": "rec_001",
  "recording_token": "locally-generated-session-token",
  "status": "recording",
  "message": "Recording session started"
}
```

### Example: Upload Chunk

POST /api/recordings/rec_001/chunks

Request headers:

```text
Content-Type: application/octet-stream
X-Chunk-Sequence: 1
X-Recording-Token: session-token
```

Request body:

Binary audio chunk.

Response:

```json
{
  "success": true,
  "chunk_sequence": 1
}
```

### Example: Stop Recording

POST /api/recordings/rec_001/stop

Request headers:

```text
X-Recording-Token: session-token
```

Request (optional JSON body):

```json
{
  "duration_seconds": 1825
}
```

Response:

```json
{
  "recording_id": "rec_001",
  "status": "completed",
  "file_name": "rec_001.webm",
  "duration_seconds": 1825,
  "file_size_bytes": 12456789,
  "message": "Recording finalized successfully"
}
```

---

# 7. Database Design

Use SQLite for the initial application.

Database location:

D:\MeetingRecordings\database\recordings.db

## 7.1 Recordings Table

Table: recordings

| Column | Type | Description |
|---|---|---|
| id | TEXT | Primary key |
| meeting_title | TEXT | Meeting name |
| platform | TEXT | Google Meet / Teams |
| file_name | TEXT | Audio filename |
| file_path | TEXT | Local file path |
| audio_format | TEXT | WebM |
| audio_mode | TEXT | Combined |
| duration_seconds | INTEGER | Duration |
| file_size_bytes | INTEGER | File size |
| status | TEXT | Recording status |
| session_token_hash | TEXT | SHA-256 hash of session token |
| created_at | DATETIME | Creation timestamp |
| completed_at | DATETIME | Completion timestamp |

## 7.2 Recording Chunks Table

Table: recording_chunks

| Column | Type | Description |
|---|---|---|
| id | INTEGER | Primary key |
| recording_id | TEXT | Recording reference |
| sequence_number | INTEGER | Chunk sequence |
| file_path | TEXT | Temporary chunk path |
| size_bytes | INTEGER | Chunk size |
| uploaded_at | DATETIME | Upload timestamp |

This table supports chunk recovery and duplicate detection.

After successful finalization, temporary chunk files can be removed.

---

# 8. Windows Storage Management

Default storage directory:

`D:\MeetingRecordings` when a `D:` drive is present, or `%USERPROFILE%\MeetingRecordings` otherwise (configurable via `LOCALMEETRECORDER_STORAGE_DIR`).

Recommended directory structure:

```text
D:\MeetingRecordings\
│
├── recordings\
│   ├── 2026\
│   │   ├── 12\
│   │   │   ├── rec_001.webm
│   │   │   ├── rec_002.webm
│   │   │   └── rec_003.webm
│
├── temp\
│   └── Active recording chunks
│
├── database\
│   └── recordings.db
│
├── logs\
│   └── application.log
│
└── backups\
    └── Optional database backups
```

## Storage Requirements

- Save completed recordings permanently.
- Delete temporary chunks after successful finalization.
- Check available disk space before recording.
- Warn when free disk space is low.
- Prevent accidental deletion.
- Allow configurable storage directory.
- Provide an optional backup mechanism.

Never automatically delete old recordings without user confirmation.

---

# 9. React Dashboard

Build a simple personal dashboard.

## 9.1 Dashboard Features

**Dashboard Overview**
- Total recordings.
- Total recording duration.
- Total storage consumed.
- Recent recordings.
- Available disk space.

**Recording Library**
- Search by meeting title.
- Filter by platform.
- Filter by date.
- Sort by newest or oldest.
- Display recording duration.
- Display file size.

**Recording Player**
- Play/pause.
- Audio progress.
- Volume control.
- Playback speed.
- Download.
- Rename.
- Delete.

## 9.2 Dashboard Layout

```text
------------------------------------------------
              LocalMeetRecorder
------------------------------------------------

Dashboard

Total Recordings: 25
Total Duration: 18 Hours
Storage Used: 1.8 GB

------------------------------------------------
Recent Recordings

Search: [_____________________]

Date         Meeting              Duration

11-Dec-2026  Python Lead Interview  45:30
10-Dec-2026  GenAI Interview        55:12
09-Dec-2026  Backend Interview      32:18

------------------------------------------------

[Play] [Download] [Rename] [Delete]

------------------------------------------------
```

---

# 10. Recommended Project Structure

```text
LocalMeetRecorder/
│
├── chrome-extension/
│   ├── manifest.json
│   ├── background.js
│   ├── popup.html
│   ├── popup.js
│   ├── offscreen.html
│   ├── offscreen.js
│   ├── permissions.html
│   ├── permissions.js
│   ├── recorder.js
│   ├── styles.css
│   └── icons/
│
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   │
│   │   ├── api/
│   │   │   ├── health.py
│   │   │   ├── recordings.py
│   │   │   └── storage.py
│   │   │
│   │   ├── services/
│   │   │   ├── recording_service.py
│   │   │   ├── chunk_service.py
│   │   │   └── storage_service.py
│   │   │
│   │   ├── database/
│   │   │   ├── connection.py
│   │   │   └── models.py
│   │   │
│   │   └── utils/
│   │       ├── file_utils.py
│   │       └── validation.py
│   │
│   ├── tests/
│   ├── requirements.txt
│   └── run.py
│
├── dashboard/
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   ├── services/
│   │   ├── hooks/
│   │   └── App.jsx
│   │
│   ├── package.json
│   └── vite.config.js
│
├── docs/
│   ├── ARCHITECTURE.md
│   ├── API_DOCUMENTATION.md
│   └── TESTING.md
│
├── scripts/
│   ├── setup.ps1
│   ├── start.ps1
│   └── stop.ps1
│
├── .gitignore
├── README.md
└── PROJECT_PLAN.md
```

Do not commit personal recordings, database files, microphone data, or temporary audio chunks to Git.

---

# 11. Development Roadmap

Development should happen in small milestones.

## Milestone 1: Environment Setup

Tasks:
- Create project directory.
- Create Python virtual environment.
- Install FastAPI and Uvicorn.
- Initialize React + Vite.
- Create extension manifest.
- Create initial SQLite database.
- Verify Chrome Developer Mode.

Deliverable: All three application components initialized.

## Milestone 2: Backend Foundation

Tasks:
- Implement FastAPI application.
- Implement SQLite connection.
- Implement recording model.
- Implement health endpoint.
- Implement recording start endpoint.
- Implement local directory configuration.
- Test APIs using Swagger UI.

Deliverable: Working local backend.

## Milestone 3: Chrome Audio Capture

Tasks:
- Implement Manifest V3.
- Implement popup.
- Implement tab audio capture.
- Implement microphone capture.
- Implement Web Audio mixing.
- Implement MediaRecorder.
- Verify combined recording.

Deliverable: A playable combined WebM recording.

## Milestone 4: Backend Integration

Tasks:
- Generate recording session.
- Upload 5-second chunks.
- Implement chunk sequencing.
- Implement upload retries.
- Save chunks to temporary storage.
- Finalize recording.
- Update SQLite metadata.

Deliverable: Recording saved directly to Windows disk.

## Milestone 5: Dashboard

Tasks:
- Initialize React dashboard.
- Implement recording listing.
- Implement audio player.
- Implement download.
- Implement rename.
- Implement delete.
- Implement storage usage.

Deliverable: Complete recording management interface.

## Milestone 6: Reliability

Tasks:
- Test long recordings.
- Test multiple recording sessions.
- Test permission failures.
- Test browser restart.
- Test backend restart.
- Test interrupted uploads.
- Test disk-full conditions.
- Verify playable final files.

Deliverable: Reliable personal MVP.

## Milestone 7: Windows Startup Integration

Tasks:
- Create PowerShell setup script.
- Create backend startup script.
- Create dashboard startup script.
- Configure local application launch.
- Add extension installation instructions.
- Document recovery and backup.

Deliverable: Application can be started conveniently on Windows.

---

# 12. Testing Strategy

## Functional Testing

| Test Case | Expected Result |
|---|---|
| Start recording | Recording begins |
| Stop recording | WebM is finalized |
| Microphone denied | Clear error displayed |
| Tab audio unavailable | Clear error displayed |
| Backend unavailable | Recording failure/recovery warning |
| Upload chunk | Chunk stored correctly |
| Duplicate chunk | No duplicate data |
| Rename recording | Metadata updated |
| Delete recording | File and metadata deleted |
| Play recording | Audio plays correctly |

## Integration Testing

- Google Meet with microphone enabled.
- Google Meet with microphone muted.
- Teams Web with microphone enabled.
- Long meeting recording.
- Pause and resume.
- Stop and restart recording.
- Backend restart during recording.
- Browser closing unexpectedly.
- Storage capacity reached.

## Acceptance Criteria

The MVP is complete when:

1. Chrome extension works in Developer Mode.
2. Meeting audio is captured.
3. Microphone audio is captured.
4. Both sources are combined.
5. Recording is playable.
6. Audio chunks are stored incrementally.
7. Final recording is saved to the configured Windows directory.
8. SQLite metadata is correct.
9. Dashboard displays recordings.
10. Playback, download, rename, and delete work.
11. No cloud storage is used.
12. No paid third-party service is required.

---

# 13. Security and Privacy

Since this is a local personal application, security should still be implemented properly.

Requirements:

- Backend listens only on 127.0.0.1.
- Do not expose FastAPI on 0.0.0.0.
- Validate extension origin.
- Use a locally generated session token.
- Validate recording IDs and file paths.
- Prevent directory traversal.
- Limit upload chunk size.
- Restrict CORS to the extension and local dashboard origins.
- Validate allowed HTTP methods.
- Do not allow arbitrary website requests to control recording.
- Do not log audio content.
- Keep recordings private.
- Obtain necessary participant consent.

Use Chrome's explicit recording permissions and visible recording indicators.

---

# 14. Cost Estimation

## Initial MVP

| Item | Cost |
|---|---:|
| Chrome extension development | Free |
| Chrome Developer Mode | Free |
| FastAPI | Free |
| React | Free |
| SQLite | Free |
| Local filesystem | Existing hardware |
| VS Code | Free |
| Git | Free |
| Local testing | Free |
| Cloud hosting | Not required |
| Cloud storage | Not required |
| AI API | Not required |

**Expected initial software expenditure: ₹0.**

Optional costs:
- Chrome Web Store registration if you choose to publish.
- Additional SSD/HDD if storage becomes insufficient.
- Electricity and hardware maintenance.
- Optional backup storage.

---

# 15. Future Enhancements (Not MVP)

Do not implement these in the first version.

### Version 2 – AI Transcription
- Local Whisper.
- Speech-to-text.
- Interviewer question extraction.
- Candidate answer extraction.

### Version 3 – Interview Intelligence
- AI interview summaries.
- Technical question categorization.
- Python, FastAPI, GenAI and SQL topic classification.
- Weak-topic identification.
- Preparation recommendations.

### Version 4 – Searchable Interview Knowledge Base
- Local embedding model.
- FAISS or ChromaDB.
- Semantic search.
- Retrieve previous interview questions.
- Search historical interview conversations.

### Version 5 – Advanced Recording
- Separate interviewer and microphone audio tracks.
- Export audio to WAV.
- Optional audio noise reduction.
- Speaker diarization.
- Recording backup and recovery.

---

# 16. Development Rules

Follow these engineering principles:

1. Build one milestone at a time.
2. Keep extension, backend, and dashboard independently testable.
3. Use asynchronous FastAPI endpoints for I/O operations.
4. Never load the complete recording into memory.
5. Use chunk-based uploads.
6. Use structured logging.
7. Implement exception handling.
8. Write unit and integration tests.
9. Keep configuration outside source code.
10. Use Git for version control.
11. Keep permanent recordings outside the project directory.
12. Do not introduce Docker or Kubernetes unnecessarily.
13. Avoid cloud dependencies.
14. Document all API contracts.
15. Validate recording integrity before marking a recording completed.

---

# 17. First Development Target

**Start with Milestone 1 and Milestone 2, then build the audio capture independently.**

The first end-to-end demo should be:

1. Open Chrome.
2. Open Google Meet.
3. Click LocalMeetRecorder.
4. Start recording.
5. Speak through your microphone.
6. Hear meeting participants in the captured tab audio.
7. Stop recording.
8. Verify the WebM file exists at:

`D:\MeetingRecordings\recordings\`

9. Open the file and verify both voices are audible.

Only after this works should dashboard development begin.

---

# 18. Official Technical References

- Chrome Extensions: https://developer.chrome.com/docs/extensions/
- Chrome Tab Capture: https://developer.chrome.com/docs/extensions/reference/api/tabCapture
- Chrome Offscreen API: https://developer.chrome.com/docs/extensions/reference/api/offscreen
- MediaRecorder: https://developer.mozilla.org/en-US/docs/Web/API/MediaRecorder
- Web Audio API: https://developer.mozilla.org/en-US/docs/Web/API/Web_Audio_API
- FastAPI: https://fastapi.tiangolo.com/
- React: https://react.dev/
- SQLite: https://www.sqlite.org/docs.html
- Vite: https://vite.dev/

---

**Final Project Vision**

LocalMeetRecorder should be a completely local, private, and reliable personal interview recording application.

The initial goal is not to build a complicated AI product. The first priority is reliable audio capture, local storage, recording management, and playback.

Once that foundation is stable, AI-powered interview intelligence can be added without changing the core recording architecture.