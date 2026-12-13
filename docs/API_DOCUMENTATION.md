# LocalMeetRecorder — API Documentation

Base URL: `http://127.0.0.1:8000`  
Interactive Swagger UI: `http://127.0.0.1:8000/docs`

---

## Health & Storage

### `GET /health`
Returns backend health, SQLite connection status, storage root path, free disk bytes, and low-disk warning boolean.

### `GET /api/storage/usage`
Returns disk capacity (`disk_total_bytes`, `disk_used_bytes`, `disk_free_bytes`), folder sizes (`recordings_bytes`, `temp_bytes`, `backups_bytes`, `database_bytes`), completed recording count, and `low_disk_warning`.

### `POST /api/storage/backup`
Creates a consistent SQLite online backup in `<storage_dir>/backups/recordings_<timestamp>.db`.

---

## Recording Lifecycle

### `POST /api/recordings/start`
Request JSON:
```json
{
  "meeting_title": "Python Lead Interview",
  "platform": "google_meet",
  "audio_format": "webm",
  "audio_mode": "both",
  "transcript_enabled": true,
  "transcript_source": "interviewer",
  "transcript_format": "md"
}
```
Supported `audio_mode` values: `both` (stores separate `combined`, `interviewer`, and `me` files), `interviewer_only`, `me_only`, `combined`.

Response (`201 Created`):
```json
{
  "recording_id": "rec_20261211_143000_a1b2c3",
  "recording_token": "<session-token>",
  "status": "recording",
  "audio_mode": "both",
  "transcript_enabled": true,
  "transcript_source": "interviewer",
  "transcript_format": "md",
  "transcript_path": "..._transcript.md",
  "message": "Recording session started"
}
```

### `POST /api/recordings/{recording_id}/chunks`
Headers:
- `Content-Type: application/octet-stream`
- `X-Chunk-Sequence: <1-based integer>`
- `X-Audio-Track: combined | interviewer | me` (optional, defaults to `combined`)
- `X-Recording-Token: <session-token>`

Body: Raw binary WebM chunk (max 25 MB by default). Idempotent for duplicate `(recording_id, track, sequence_number)`. If runtime transcription is enabled and the chunk matches `transcript_source`, it is transcribed asynchronously via `faster-whisper` and appended to the `.md` or `.txt` file.

### `POST /api/recordings/{recording_id}/pause`
Header: `X-Recording-Token: <session-token>`

### `POST /api/recordings/{recording_id}/resume`
Header: `X-Recording-Token: <session-token>`

### `POST /api/recordings/{recording_id}/stop`
Header: `X-Recording-Token: <session-token>`  
Optional JSON body:
```json
{
  "duration_seconds": 1825
}
```
Stream-concatenates all uploaded chunks, verifies integrity (`written_bytes == expected_total_bytes > 0` and checks WebM EBML header), updates SQLite, and removes temporary chunk files.

### `POST /api/recordings/{recording_id}/recover`
Finalizes an interrupted session from its stored temporary chunks without requiring the lost in-memory extension session token.

---

## Library & Playback

### `GET /api/recordings`
Query parameters: `search`, `platform`, `status`, `date_from` (`YYYY-MM-DD`), `date_to` (`YYYY-MM-DD`), `sort` (`newest` | `oldest`).

### `GET /api/recordings/{recording_id}`
Returns recording metadata and pending `chunk_count`.

### `GET /api/recordings/{recording_id}/audio`
Streams the finalized WebM file with `Accept-Ranges: bytes` and HTTP `206 Partial Content` support for browser audio seeking.

### `GET /api/recordings/{recording_id}/download`
Downloads the finalized WebM file as an attachment named after the sanitized meeting title.

### `PATCH /api/recordings/{recording_id}`
Request JSON:
```json
{
  "meeting_title": "Updated Meeting Title"
}
```

### `DELETE /api/recordings/{recording_id}`
Deletes the permanent `.webm` file, any temporary chunk folder, and the SQLite row.
