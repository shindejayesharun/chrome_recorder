"""End-to-end API tests for LocalMeetRecorder backend."""

from pathlib import Path

from app.config import Settings
from app.main import create_app
from app.utils.file_utils import WEBM_EBML_MAGIC
from fastapi.testclient import TestClient

SAMPLE_CHUNK_1 = WEBM_EBML_MAGIC + b"\x42\x86\x81\x01" + b"audio-chunk-one-" * 16
SAMPLE_CHUNK_2 = b"audio-chunk-two-" * 20


def test_health_endpoint(client: TestClient, temp_settings: Settings):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["database_connected"] is True
    assert data["storage_dir"] == str(temp_settings.storage_dir)


def test_dashboard_root_served_when_built(client: TestClient):
    dist_index = Path(__file__).resolve().parents[2] / "dashboard" / "dist" / "index.html"
    if dist_index.exists():
        resp = client.get("/")
        assert resp.status_code == 200
        assert "LocalMeetRecorder" in resp.text


def test_full_recording_lifecycle_and_streaming(
    client: TestClient, temp_settings: Settings
):
    # 1. Start session
    start_resp = client.post(
        "/api/recordings/start",
        json={
            "meeting_title": "Python Lead Interview",
            "platform": "google_meet",
            "audio_format": "webm",
            "audio_mode": "combined",
            "transcript_enabled": False,
        },
    )
    assert start_resp.status_code == 201
    start_data = start_resp.json()
    rec_id = start_data["recording_id"]
    token = start_data["recording_token"]
    assert rec_id.startswith("rec_")
    assert token

    headers_1 = {
        "Content-Type": "application/octet-stream",
        "X-Chunk-Sequence": "1",
        "X-Recording-Token": token,
    }
    chunk_resp_1 = client.post(
        f"/api/recordings/{rec_id}/chunks", headers=headers_1, content=SAMPLE_CHUNK_1
    )
    assert chunk_resp_1.status_code == 200
    assert chunk_resp_1.json()["duplicate"] is False

    # 2. Duplicate chunk should be idempotent
    dup_resp = client.post(
        f"/api/recordings/{rec_id}/chunks", headers=headers_1, content=SAMPLE_CHUNK_1
    )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["duplicate"] is True

    # 3. Pause & Resume
    pause_resp = client.post(
        f"/api/recordings/{rec_id}/pause", headers={"X-Recording-Token": token}
    )
    assert pause_resp.status_code == 200
    assert pause_resp.json()["status"] == "paused"

    resume_resp = client.post(
        f"/api/recordings/{rec_id}/resume", headers={"X-Recording-Token": token}
    )
    assert resume_resp.status_code == 200
    assert resume_resp.json()["status"] == "recording"

    # 4. Upload second chunk
    chunk_resp_2 = client.post(
        f"/api/recordings/{rec_id}/chunks",
        headers={
            "Content-Type": "application/octet-stream",
            "X-Chunk-Sequence": "2",
            "X-Recording-Token": token,
        },
        content=SAMPLE_CHUNK_2,
    )
    assert chunk_resp_2.status_code == 200

    # 5. Stop & Finalize
    stop_resp = client.post(
        f"/api/recordings/{rec_id}/stop",
        headers={"X-Recording-Token": token},
        json={"duration_seconds": 125},
    )
    assert stop_resp.status_code == 200
    stop_data = stop_resp.json()
    assert stop_data["status"] == "completed"
    assert stop_data["duration_seconds"] == 125
    assert stop_data["file_size_bytes"] == len(SAMPLE_CHUNK_1) + len(SAMPLE_CHUNK_2)
    assert stop_data["webm_header_valid"] is True

    # Temporary chunks removed after finalization
    assert not (temp_settings.temp_dir / rec_id).exists()

    # 6. List & search recordings
    list_resp = client.get("/api/recordings", params={"search": "Python Lead"})
    assert list_resp.status_code == 200
    listing = list_resp.json()
    assert len(listing["recordings"]) == 1
    assert listing["summary"]["total_recordings"] == 1
    assert listing["summary"]["total_duration_seconds"] == 125

    # 7. Stream audio (full + Range 206)
    audio_resp = client.get(f"/api/recordings/{rec_id}/audio")
    assert audio_resp.status_code == 200
    assert audio_resp.content == SAMPLE_CHUNK_1 + SAMPLE_CHUNK_2

    range_resp = client.get(
        f"/api/recordings/{rec_id}/audio", headers={"Range": "bytes=0-15"}
    )
    assert range_resp.status_code == 206
    assert range_resp.content == (SAMPLE_CHUNK_1 + SAMPLE_CHUNK_2)[:16]
    assert range_resp.headers["content-range"].startswith("bytes 0-15/")

    # 8. Download
    dl_resp = client.get(f"/api/recordings/{rec_id}/download")
    assert dl_resp.status_code == 200
    assert "attachment" in dl_resp.headers["content-disposition"]

    # 9. Rename
    rename_resp = client.patch(
        f"/api/recordings/{rec_id}",
        json={"meeting_title": "Senior Backend Interview"},
    )
    assert rename_resp.status_code == 200
    assert rename_resp.json()["meeting_title"] == "Senior Backend Interview"

    # 10. Storage usage & backup
    storage_resp = client.get("/api/storage/usage")
    assert storage_resp.status_code == 200
    assert storage_resp.json()["total_recordings"] == 1
    assert storage_resp.json()["recordings_bytes"] == len(SAMPLE_CHUNK_1) + len(
        SAMPLE_CHUNK_2
    )

    backup_resp = client.post("/api/storage/backup")
    assert backup_resp.status_code == 200
    assert Path(backup_resp.json()["backup_file"]).exists()

    # 11. Delete
    del_resp = client.delete(f"/api/recordings/{rec_id}")
    assert del_resp.status_code == 200
    assert client.get(f"/api/recordings/{rec_id}").status_code == 404


def test_security_token_and_origin_enforcement(client: TestClient):
    start_resp = client.post(
        "/api/recordings/start",
        json={"meeting_title": "Security Check", "platform": "microsoft_teams"},
    )
    rec_id = start_resp.json()["recording_id"]

    # Wrong token rejected
    bad_chunk = client.post(
        f"/api/recordings/{rec_id}/chunks",
        headers={
            "X-Chunk-Sequence": "1",
            "X-Recording-Token": "wrong-token",
        },
        content=SAMPLE_CHUNK_1,
    )
    assert bad_chunk.status_code == 401

    # Arbitrary website origin blocked
    evil_req = client.post(
        "/api/recordings/start",
        headers={"Origin": "https://evil-site.example"},
        json={"meeting_title": "Blocked"},
    )
    assert evil_req.status_code == 403

    # Valid Chrome extension origin allowed
    ext_req = client.post(
        "/api/recordings/start",
        headers={"Origin": "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
        json={"meeting_title": "Extension Allowed"},
    )
    assert ext_req.status_code == 201


def test_chunk_size_limit_and_empty_stop_rejected(
    client: TestClient, temp_settings: Settings
):
    start_resp = client.post(
        "/api/recordings/start",
        json={"meeting_title": "Limit Test", "platform": "google_meet"},
    )
    rec_id = start_resp.json()["recording_id"]
    token = start_resp.json()["recording_token"]

    oversized = b"x" * (temp_settings.max_chunk_bytes + 1)
    chunk_resp = client.post(
        f"/api/recordings/{rec_id}/chunks",
        headers={"X-Chunk-Sequence": "1", "X-Recording-Token": token},
        content=oversized,
    )
    assert chunk_resp.status_code == 400

    stop_resp = client.post(
        f"/api/recordings/{rec_id}/stop",
        headers={"X-Recording-Token": token},
    )
    assert stop_resp.status_code == 400


def test_interrupted_session_recovery_across_backend_restart(tmp_path: Path):
    settings = Settings(
        storage_dir=tmp_path / "MeetingRecordings",
        min_free_space_bytes=1024,
    )
    app1 = create_app(settings)
    with TestClient(app1) as c1:
        start = c1.post(
            "/api/recordings/start",
            json={"meeting_title": "Crash Recovery Call", "platform": "google_meet"},
        ).json()
        rec_id = start["recording_id"]
        token = start["recording_token"]
        c1.post(
            f"/api/recordings/{rec_id}/chunks",
            headers={"X-Chunk-Sequence": "1", "X-Recording-Token": token},
            content=SAMPLE_CHUNK_1,
        )

    # Simulate backend restart
    app2 = create_app(settings)
    with TestClient(app2) as c2:
        # Either continue uploading after restart...
        cont = c2.post(
            f"/api/recordings/{rec_id}/chunks",
            headers={"X-Chunk-Sequence": "2", "X-Recording-Token": token},
            content=SAMPLE_CHUNK_2,
        )
        assert cont.status_code == 200

        # Active chunk upload rejects non-forced recover to prevent premature finalization
        blocked_rec = c2.post(
            f"/api/recordings/{rec_id}/recover",
            json={"duration_seconds": 30},
        )
        assert blocked_rec.status_code == 400

        # ...or force-recover from dashboard without token
        rec_resp = c2.post(
            f"/api/recordings/{rec_id}/recover",
            params={"force": "true"},
            json={"duration_seconds": 30},
        )
        assert rec_resp.status_code == 200
        assert rec_resp.json()["status"] == "completed"
        assert rec_resp.json()["file_size_bytes"] == len(SAMPLE_CHUNK_1) + len(
            SAMPLE_CHUNK_2
        )


def test_multi_track_both_mode_and_runtime_transcript_files(
    client: TestClient, temp_settings: Settings
):
    # Start in 'both' mode with runtime transcript enabled (.md on interviewer)
    start_resp = client.post(
        "/api/recordings/start",
        json={
            "meeting_title": "Multi Track System Design",
            "platform": "google_meet",
            "audio_format": "webm",
            "audio_mode": "both",
            "transcript_enabled": True,
            "transcript_source": "interviewer",
            "transcript_format": "md",
        },
    )
    assert start_resp.status_code == 201
    start_data = start_resp.json()
    rec_id = start_data["recording_id"]
    token = start_data["recording_token"]
    assert start_data["audio_mode"] == "both"
    assert start_data["transcript_path"].endswith(".md")
    assert Path(start_data["transcript_path"]).exists()

    # Upload separate chunks for combined, interviewer, and me tracks
    for track, payload in [
        ("combined", SAMPLE_CHUNK_1),
        ("interviewer", SAMPLE_CHUNK_1 + b"int"),
        ("me", SAMPLE_CHUNK_2),
    ]:
        up = client.post(
            f"/api/recordings/{rec_id}/chunks",
            headers={
                "X-Chunk-Sequence": "1",
                "X-Audio-Track": track,
                "X-Recording-Token": token,
            },
            content=payload,
        )
        assert up.status_code == 200
        assert up.json()["track"] == track

    # Live transcript endpoint works even before stop
    live_t = client.get(f"/api/recordings/{rec_id}/transcript")
    assert live_t.status_code == 200
    assert "Multi Track System Design" in live_t.json()["content"]

    stop_resp = client.post(
        f"/api/recordings/{rec_id}/stop",
        headers={"X-Recording-Token": token},
        json={"duration_seconds": 42},
    )
    assert stop_resp.status_code == 200
    stop_data = stop_resp.json()
    track_names = {t["track_type"] for t in stop_data["tracks"]}
    assert track_names == {"combined", "interviewer", "me"}
    for t in stop_data["tracks"]:
        assert Path(t["file_path"]).exists()

    # Verify per-track audio streaming & download
    int_audio = client.get(
        f"/api/recordings/{rec_id}/audio", params={"track": "interviewer"}
    )
    assert int_audio.status_code == 200
    assert int_audio.content == SAMPLE_CHUNK_1 + b"int"

    me_dl = client.get(
        f"/api/recordings/{rec_id}/download", params={"track": "me"}
    )
    assert me_dl.status_code == 200
    assert me_dl.content == SAMPLE_CHUNK_2

    t_dl = client.get(f"/api/recordings/{rec_id}/transcript/download")
    assert t_dl.status_code == 200
    assert "Multi Track System Design" in t_dl.text

    # Delete removes all track files and transcript file
    del_resp = client.delete(f"/api/recordings/{rec_id}")
    assert del_resp.status_code == 200
    assert not Path(start_data["transcript_path"]).exists()
    for t in stop_data["tracks"]:
        assert not Path(t["file_path"]).exists()


def test_interviewer_only_and_me_only_modes_with_txt_transcript(
    client: TestClient,
):
    for mode, expected_track, expected_source in [
        ("interviewer_only", "interviewer", "interviewer"),
        ("me_only", "me", "me"),
    ]:
        start = client.post(
            "/api/recordings/start",
            json={
                "meeting_title": f"Mode {mode}",
                "platform": "microsoft_teams",
                "audio_mode": mode,
                "transcript_enabled": True,
                "transcript_source": "combined",
                "transcript_format": "txt",
            },
        ).json()
        rec_id = start["recording_id"]
        token = start["recording_token"]
        assert start["transcript_source"] == expected_source
        assert start["transcript_format"] == "txt"
        assert start["transcript_path"].endswith(".txt")

        up = client.post(
            f"/api/recordings/{rec_id}/chunks",
            headers={
                "X-Chunk-Sequence": "1",
                "X-Audio-Track": expected_track,
                "X-Recording-Token": token,
            },
            content=SAMPLE_CHUNK_1,
        )
        assert up.status_code == 200

        stop = client.post(
            f"/api/recordings/{rec_id}/stop",
            headers={"X-Recording-Token": token},
            json={"duration_seconds": 10},
        )
        assert stop.status_code == 200
        tracks = stop.json()["tracks"]
        assert len(tracks) == 1
        assert tracks[0]["track_type"] == expected_track
        assert tracks[0]["file_name"] == f"{rec_id}_{expected_track}.webm"


def test_gdrive_status_credentials_and_live_sync_public_url(
    client: TestClient, monkeypatch
):
    # Initially unconfigured
    st0 = client.get("/api/gdrive/status")
    assert st0.status_code == 200
    assert st0.json()["ready_for_sync"] is False

    # Save OAuth client JSON
    cred_resp = client.post(
        "/api/gdrive/credentials",
        json={
            "raw_credentials_json": '{"installed":{"client_id":"cid-123","client_secret":"csec-456"}}'
        },
    )
    assert cred_resp.status_code == 200
    assert cred_resp.json()["credentials_configured"] is True

    # Mock Google Drive file creation & update so no live network/OAuth browser is needed
    gdrive_svc = client.app.state.gdrive_service
    updates_called = []

    def fake_create(local_path: Path, display_name: str):
        assert local_path.exists()
        return "drv_file_999", "https://drive.google.com/file/d/drv_file_999/view?usp=sharing"

    def fake_update(file_id: str, local_path: Path):
        updates_called.append((file_id, local_path.exists()))

    monkeypatch.setattr(gdrive_svc, "create_public_transcript_file", fake_create)
    monkeypatch.setattr(gdrive_svc, "update_transcript_file", fake_update)

    start_resp = client.post(
        "/api/recordings/start",
        json={
            "meeting_title": "Drive Sync Interview",
            "platform": "google_meet",
            "audio_mode": "both",
            "transcript_enabled": True,
            "transcript_source": "interviewer",
            "transcript_format": "md",
            "gdrive_sync_enabled": True,
        },
    )
    assert start_resp.status_code == 201
    start_data = start_resp.json()
    assert start_data["gdrive_sync_enabled"] is True
    assert start_data["gdrive_file_id"] == "drv_file_999"
    assert (
        start_data["gdrive_public_url"]
        == "https://drive.google.com/file/d/drv_file_999/view?usp=sharing"
    )

    rec_id = start_data["recording_id"]
    token = start_data["recording_token"]
    client.post(
        f"/api/recordings/{rec_id}/chunks",
        headers={
            "X-Chunk-Sequence": "1",
            "X-Audio-Track": "interviewer",
            "X-Recording-Token": token,
        },
        content=SAMPLE_CHUNK_1,
    )
    stop_resp = client.post(
        f"/api/recordings/{rec_id}/stop",
        headers={"X-Recording-Token": token},
        json={"duration_seconds": 15},
    )
    assert stop_resp.status_code == 200
    assert (
        stop_resp.json()["gdrive_public_url"]
        == "https://drive.google.com/file/d/drv_file_999/view?usp=sharing"
    )
    assert any(fid == "drv_file_999" and ok for fid, ok in updates_called)


def test_desktop_drive_folder_sync_and_isolated_public_share(
    client: TestClient, tmp_path: Path, monkeypatch
):
    # 1. Configure Google Drive Desktop folder (no Cloud Console needed)
    sync_dir = tmp_path / "MyDrive" / "Transcripts"
    cfg_resp = client.post(
        "/api/gdrive/desktop-folder",
        json={
            "folder_path": str(sync_dir),
            "shared_folder_url": "https://drive.google.com/drive/folders/sharedFolder123",
        },
    )
    assert cfg_resp.status_code == 200
    cfg_data = cfg_resp.json()
    assert cfg_data["ready_for_sync"] is True
    assert cfg_data["sync_mode"] == "desktop_folder"

    # Mock cloudflared tunnel URL creation while using real isolated FastAPI transcript app
    share_svc = client.app.state.public_share_service
    monkeypatch.setattr(
        share_svc,
        "ensure_tunnel_started",
        lambda timeout_seconds=12.0: "https://test-live.trycloudflare.com",
    )

    start_resp = client.post(
        "/api/recordings/start",
        json={
            "meeting_title": "Public Live Test",
            "platform": "google_meet",
            "audio_mode": "both",
            "transcript_enabled": True,
            "transcript_source": "interviewer",
            "transcript_format": "md",
            "gdrive_sync_enabled": True,
            "public_share_enabled": True,
        },
    )
    assert start_resp.status_code == 201
    start_data = start_resp.json()
    rec_id = start_data["recording_id"]
    token = start_data["recording_token"]

    assert start_data["gdrive_public_url"] == "https://drive.google.com/drive/folders/sharedFolder123"
    assert start_data["public_share_url"].startswith("https://test-live.trycloudflare.com/t/")
    share_token = start_data["public_share_url"].rsplit("/", 1)[-1]

    # Verify transcript file was mirrored immediately into Drive Desktop folder
    mirrored_files = list(sync_dir.glob(f"*{rec_id}_transcript.md"))
    assert len(mirrored_files) == 1
    assert "Public Live Test" in mirrored_files[0].read_text(encoding="utf-8")

    # Verify isolated read-only app serves ONLY tokenized transcript and hides private APIs
    isolated_client = TestClient(share_svc._create_isolated_app())
    assert isolated_client.get("/").status_code == 404
    assert isolated_client.get("/api/recordings").status_code == 404
    assert isolated_client.get("/t/wrong-token").status_code == 404

    view_resp = isolated_client.get(f"/t/{share_token}")
    assert view_resp.status_code == 200
    assert "Public Live Test" in view_resp.text

    raw_resp = isolated_client.get(f"/t/{share_token}/raw")
    assert raw_resp.status_code == 200
    assert "Public Live Test" in raw_resp.json()["content"]

    dl_resp = isolated_client.get(f"/t/{share_token}/download")
    assert dl_resp.status_code == 200
    assert "Public Live Test" in dl_resp.text

    # Revoking link immediately invalidates the public URL
    revoke_resp = client.post(f"/api/recordings/{rec_id}/share/revoke")
    assert revoke_resp.status_code == 200
    assert revoke_resp.json()["public_share_url"] is None
    assert isolated_client.get(f"/t/{share_token}/raw").status_code == 404

    client.post(
        f"/api/recordings/{rec_id}/chunks",
        headers={
            "X-Chunk-Sequence": "1",
            "X-Audio-Track": "interviewer",
            "X-Recording-Token": token,
        },
        content=SAMPLE_CHUNK_1,
    )
    assert (
        client.post(
            f"/api/recordings/{rec_id}/stop",
            headers={"X-Recording-Token": token},
        ).status_code
        == 200
    )
