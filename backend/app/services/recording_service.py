"""Recording lifecycle, multi-track finalization, recovery, and library management service."""

import asyncio
import logging
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

from app.config import Settings
from app.database.connection import DatabaseManager
from app.database.models import (
    DeleteRecordingResponse,
    RecordingItem,
    RecordingListResponse,
    RecordingQueryParams,
    RecordingStatusResponse,
    RecordingSummary,
    RecordingTrackItem,
    StartRecordingRequest,
    StartRecordingResponse,
    StopRecordingResponse,
    TranscriptResponse,
)
from app.services.chunk_service import ChunkService
from app.services.gdrive_service import GoogleDriveService
from app.services.public_share_service import PublicShareService
from app.services.storage_service import StorageService
from app.services.transcript_service import TranscriptService
from app.utils.file_utils import (
    ensure_storage_directories,
    has_webm_ebml_header,
    safe_resolve_within,
)
from app.utils.validation import (
    ValidationError,
    generate_recording_token,
    hash_token,
    normalize_platform,
    sanitize_meeting_title,
    validate_audio_format,
    validate_audio_mode,
    validate_recording_id,
    validate_track_type,
    validate_transcript_format,
    validate_transcript_source,
    verify_token,
)

logger = logging.getLogger(__name__)
STREAM_COPY_BUFFER_BYTES = 64 * 1024


class UnauthorizedRecordingError(PermissionError):
    """Raised when X-Recording-Token is missing or does not match session."""


class RecordingService:
    """Manages recording sessions, multi-track finalization, metadata queries, and deletion."""

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        storage: StorageService,
        chunks: ChunkService,
        transcripts: TranscriptService | None = None,
        gdrive: GoogleDriveService | None = None,
        public_share: PublicShareService | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.storage = storage
        self.chunks = chunks
        self.transcripts = transcripts
        self.gdrive = gdrive
        self.public_share = public_share

    @staticmethod
    def _resolve_transcript_source(audio_mode: str, requested_source: str) -> str:
        """Align requested transcript source with the tracks captured by audio_mode."""
        if audio_mode == "interviewer_only":
            return "interviewer"
        if audio_mode == "me_only":
            return "me"
        if audio_mode == "combined":
            return "combined"
        # audio_mode == "both" captures combined, interviewer, and me
        cleaned = validate_transcript_source(requested_source)
        return "interviewer" if cleaned == "none" else cleaned

    async def start_recording(
        self, payload: StartRecordingRequest
    ) -> StartRecordingResponse:
        """Create a new recording session and optional runtime transcript file."""
        title = sanitize_meeting_title(payload.meeting_title)
        platform = normalize_platform(payload.platform)
        audio_format = validate_audio_format(payload.audio_format)
        audio_mode = validate_audio_mode(payload.audio_mode)

        transcript_enabled = bool(payload.transcript_enabled)
        transcript_fmt = validate_transcript_format(payload.transcript_format)
        transcript_source = (
            self._resolve_transcript_source(audio_mode, payload.transcript_source)
            if transcript_enabled
            else "none"
        )

        ensure_storage_directories(self.settings)
        self.storage.ensure_sufficient_space()

        now = datetime.now(timezone.utc)
        recording_id = f"rec_{now.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(3)}"
        raw_token = generate_recording_token()
        token_hash = hash_token(raw_token)
        created_at = now.isoformat()

        transcript_path_str: str | None = None
        transcript_status = "disabled"
        gdrive_sync = bool(payload.gdrive_sync_enabled and transcript_enabled)
        gdrive_file_id: str | None = None
        gdrive_public_url: str | None = None
        public_share = bool(payload.public_share_enabled and transcript_enabled)
        public_share_token: str | None = None
        public_share_url: str | None = None

        if transcript_enabled and self.transcripts is not None:
            t_path = self.transcripts.initialize_transcript_file(
                recording_id=recording_id,
                meeting_title=title,
                platform=platform,
                audio_mode=audio_mode,
                transcript_source=transcript_source,
                transcript_format=transcript_fmt,
                created_at_iso=created_at,
            )
            transcript_path_str = str(t_path)
            transcript_status = "active"

            if gdrive_sync and self.gdrive is not None:
                safe_base = "".join(
                    ch if ch.isalnum() or ch in (" ", "_", "-") else "_" for ch in title
                ).strip() or recording_id
                drive_name = f"{safe_base}_{recording_id}_transcript.{transcript_fmt}"
                status_info = self.gdrive.get_status()
                if status_info.get("sync_mode") == "desktop_folder" and status_info.get(
                    "desktop_folder_path"
                ):
                    await asyncio.to_thread(
                        self.gdrive.mirror_transcript_to_desktop_folder,
                        t_path,
                        drive_name,
                    )
                    self.transcripts.attach_desktop_mirror(recording_id, drive_name)
                    gdrive_public_url = status_info.get("shared_folder_url")
                else:
                    gdrive_file_id, gdrive_public_url = await asyncio.to_thread(
                        self.gdrive.create_public_transcript_file, t_path, drive_name
                    )
                    self.transcripts.attach_gdrive_file(recording_id, gdrive_file_id)

            if public_share and self.public_share is not None:
                public_share_token = self.public_share.generate_share_token()
                public_share_url = await asyncio.to_thread(
                    self.public_share.build_public_url, public_share_token
                )

        async with self.db.connection() as conn:
            await conn.execute(
                """
                INSERT INTO recordings (
                    id, meeting_title, platform, audio_format, audio_mode,
                    duration_seconds, file_size_bytes, status, session_token_hash,
                    transcript_enabled, transcript_source, transcript_format,
                    transcript_path, transcript_status,
                    gdrive_sync_enabled, gdrive_file_id, gdrive_public_url,
                    public_share_enabled, public_share_token, public_share_url, created_at
                ) VALUES (?, ?, ?, ?, ?, 0, 0, 'recording', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    recording_id,
                    title,
                    platform,
                    audio_format,
                    audio_mode,
                    token_hash,
                    1 if transcript_enabled else 0,
                    transcript_source,
                    transcript_fmt,
                    transcript_path_str,
                    transcript_status,
                    1 if gdrive_sync else 0,
                    gdrive_file_id,
                    gdrive_public_url,
                    1 if public_share else 0,
                    public_share_token,
                    public_share_url,
                    created_at,
                ),
            )
            await conn.commit()

        logger.info(
            "Started recording session: recording_id=%s platform=%s mode=%s transcript=%s(%s.%s) gdrive=%s share=%s",
            recording_id,
            platform,
            audio_mode,
            transcript_enabled,
            transcript_source,
            transcript_fmt,
            gdrive_sync,
            public_share,
        )
        return StartRecordingResponse(
            recording_id=recording_id,
            recording_token=raw_token,
            status="recording",
            audio_mode=audio_mode,
            transcript_enabled=transcript_enabled,
            transcript_source=transcript_source,
            transcript_format=transcript_fmt,
            transcript_path=transcript_path_str,
            gdrive_sync_enabled=gdrive_sync,
            gdrive_file_id=gdrive_file_id,
            gdrive_public_url=gdrive_public_url,
            public_share_enabled=public_share,
            public_share_url=public_share_url,
            message="Recording session started",
        )

    async def verify_session_token(
        self, recording_id: str, provided_token: str | None
    ) -> None:
        """Verify X-Recording-Token matches the stored session token hash."""
        validate_recording_id(recording_id)
        async with self.db.connection() as conn:
            cursor = await conn.execute(
                "SELECT id, session_token_hash FROM recordings WHERE id = ?;",
                (recording_id,),
            )
            row = await cursor.fetchone()
            if row is None:
                raise LookupError(f"Recording '{recording_id}' not found.")
            if not verify_token(provided_token, row["session_token_hash"]):
                raise UnauthorizedRecordingError(
                    "Invalid or missing X-Recording-Token."
                )

    async def pause_recording(
        self, recording_id: str, provided_token: str | None
    ) -> RecordingStatusResponse:
        await self.verify_session_token(recording_id, provided_token)
        async with self.db.connection() as conn:
            cursor = await conn.execute(
                "SELECT status FROM recordings WHERE id = ?;", (recording_id,)
            )
            row = await cursor.fetchone()
            if row is None:
                raise LookupError(f"Recording '{recording_id}' not found.")
            if row["status"] == "paused":
                return RecordingStatusResponse(
                    recording_id=recording_id,
                    status="paused",
                    message="Recording already paused",
                )
            if row["status"] != "recording":
                raise ValidationError(
                    f"Cannot pause recording in status '{row['status']}'."
                )
            await conn.execute(
                "UPDATE recordings SET status = 'paused' WHERE id = ?;",
                (recording_id,),
            )
            await conn.commit()
        return RecordingStatusResponse(
            recording_id=recording_id,
            status="paused",
            message="Recording paused",
        )

    async def resume_recording(
        self, recording_id: str, provided_token: str | None
    ) -> RecordingStatusResponse:
        await self.verify_session_token(recording_id, provided_token)
        async with self.db.connection() as conn:
            cursor = await conn.execute(
                "SELECT status FROM recordings WHERE id = ?;", (recording_id,)
            )
            row = await cursor.fetchone()
            if row is None:
                raise LookupError(f"Recording '{recording_id}' not found.")
            if row["status"] == "recording":
                return RecordingStatusResponse(
                    recording_id=recording_id,
                    status="recording",
                    message="Recording already active",
                )
            if row["status"] != "paused":
                raise ValidationError(
                    f"Cannot resume recording in status '{row['status']}'."
                )
            await conn.execute(
                "UPDATE recordings SET status = 'recording' WHERE id = ?;",
                (recording_id,),
            )
            await conn.commit()
        return RecordingStatusResponse(
            recording_id=recording_id,
            status="recording",
            message="Recording resumed",
        )

    async def stop_recording(
        self,
        recording_id: str,
        provided_token: str | None,
        duration_seconds: int | None = None,
    ) -> StopRecordingResponse:
        await self.verify_session_token(recording_id, provided_token)
        return await self._finalize_recording(
            recording_id=recording_id, duration_seconds=duration_seconds
        )

    async def recover_recording(
        self,
        recording_id: str,
        duration_seconds: int | None = None,
        force: bool = False,
    ) -> StopRecordingResponse:
        validate_recording_id(recording_id)
        if not force:
            async with self.db.connection() as conn:
                cur = await conn.execute(
                    """
                    SELECT MAX(uploaded_at) AS last_upload
                    FROM recording_chunks
                    WHERE recording_id = ?;
                    """,
                    (recording_id,),
                )
                row = await cur.fetchone()
                if row and row["last_upload"]:
                    last_dt = datetime.fromisoformat(row["last_upload"])
                    age_sec = (datetime.now(timezone.utc) - last_dt).total_seconds()
                    if age_sec < 20:
                        raise ValidationError(
                            "Recording is actively receiving chunks. Stop it from the Chrome extension instead."
                        )
        return await self._finalize_recording(
            recording_id=recording_id, duration_seconds=duration_seconds
        )

    @staticmethod
    def _track_filename(
        recording_id: str, audio_mode: str, track_type: str, audio_format: str
    ) -> str:
        # Preserve original naming for single-track legacy 'combined' mode
        if audio_mode == "combined" and track_type == "combined":
            return f"{recording_id}.{audio_format}"
        return f"{recording_id}_{track_type}.{audio_format}"

    async def _finalize_recording(
        self, recording_id: str, duration_seconds: int | None = None
    ) -> StopRecordingResponse:
        """Stream-concatenate temporary chunks per track into permanent storage."""
        validate_recording_id(recording_id)

        if self.transcripts is not None:
            await self.transcripts.finalize_runtime_transcript(recording_id)

        async with self.db.connection() as conn:
            cursor = await conn.execute(
                "SELECT * FROM recordings WHERE id = ?;", (recording_id,)
            )
            rec = await cursor.fetchone()
            if rec is None:
                raise LookupError(f"Recording '{recording_id}' not found.")

            if rec["status"] == "completed" and rec["file_path"]:
                existing_file = Path(rec["file_path"])
                if existing_file.exists():
                    tracks = await self._fetch_tracks(conn, recording_id)
                    return StopRecordingResponse(
                        recording_id=recording_id,
                        status="completed",
                        file_name=rec["file_name"] or existing_file.name,
                        duration_seconds=int(rec["duration_seconds"]),
                        file_size_bytes=int(rec["file_size_bytes"]),
                        webm_header_valid=has_webm_ebml_header(existing_file),
                        tracks=tracks,
                        transcript_path=rec["transcript_path"],
                        transcript_status=rec["transcript_status"],
                        gdrive_file_id=rec["gdrive_file_id"],
                        gdrive_public_url=rec["gdrive_public_url"],
                        public_share_url=rec["public_share_url"],
                        message="Recording already finalized",
                    )

            chunk_cursor = await conn.execute(
                """
                SELECT track, sequence_number, file_path, size_bytes
                FROM recording_chunks
                WHERE recording_id = ?
                ORDER BY track ASC, sequence_number ASC;
                """,
                (recording_id,),
            )
            chunk_rows = await chunk_cursor.fetchall()
            if not chunk_rows:
                await conn.execute(
                    "UPDATE recordings SET status = 'failed' WHERE id = ?;",
                    (recording_id,),
                )
                await conn.commit()
                raise ValidationError(
                    "No audio chunks uploaded for this recording; cannot finalize."
                )

            grouped_chunks: dict[str, list] = {}
            for row in chunk_rows:
                grouped_chunks.setdefault(row["track"], []).append(row)

            expected_total_all = sum(int(row["size_bytes"]) for row in chunk_rows)
            if expected_total_all <= 0:
                raise ValidationError("Uploaded audio chunks have zero total size.")

            self.storage.ensure_sufficient_space(required_bytes=expected_total_all)

            created_dt = datetime.fromisoformat(rec["created_at"])
            target_dir = safe_resolve_within(
                self.settings.recordings_dir,
                self.settings.recordings_dir
                / created_dt.strftime("%Y")
                / created_dt.strftime("%m"),
            )
            target_dir.mkdir(parents=True, exist_ok=True)

            audio_format = rec["audio_format"] or "webm"
            audio_mode = rec["audio_mode"] or "combined"
            completed_at = datetime.now(timezone.utc).isoformat()

            finalized_tracks: list[RecordingTrackItem] = []
            primary_track: RecordingTrackItem | None = None
            primary_webm_valid = False
            total_written_bytes = 0

            for track_type, t_chunks in grouped_chunks.items():
                expected_track_bytes = sum(int(c["size_bytes"]) for c in t_chunks)
                file_name = self._track_filename(
                    recording_id, audio_mode, track_type, audio_format
                )
                final_path = safe_resolve_within(target_dir, target_dir / file_name)
                part_path = safe_resolve_within(
                    target_dir, target_dir / f"{file_name}.part"
                )

                written_bytes = 0
                try:
                    with part_path.open("wb") as out_handle:
                        for chunk in t_chunks:
                            chunk_path = Path(chunk["file_path"])
                            if not chunk_path.exists():
                                raise FileNotFoundError(
                                    f"Missing chunk file track={track_type} sequence={chunk['sequence_number']}."
                                )
                            with chunk_path.open("rb") as in_handle:
                                while True:
                                    buf = in_handle.read(STREAM_COPY_BUFFER_BYTES)
                                    if not buf:
                                        break
                                    out_handle.write(buf)
                                    written_bytes += len(buf)
                        out_handle.flush()
                        os.fsync(out_handle.fileno())
                except Exception:
                    if part_path.exists():
                        part_path.unlink(missing_ok=True)
                    raise

                if written_bytes <= 0 or written_bytes != expected_track_bytes:
                    part_path.unlink(missing_ok=True)
                    raise RuntimeError(
                        f"Integrity check failed for track={track_type}: expected {expected_track_bytes}, wrote {written_bytes}."
                    )

                os.replace(part_path, final_path)
                total_written_bytes += written_bytes
                track_webm_valid = has_webm_ebml_header(final_path)

                track_item = RecordingTrackItem(
                    track_type=track_type,
                    file_name=file_name,
                    file_path=str(final_path),
                    file_size_bytes=written_bytes,
                    created_at=completed_at,
                )
                finalized_tracks.append(track_item)

                await conn.execute(
                    """
                    INSERT OR REPLACE INTO recording_tracks (
                        recording_id, track_type, file_name, file_path, file_size_bytes, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (
                        recording_id,
                        track_type,
                        file_name,
                        str(final_path),
                        written_bytes,
                        completed_at,
                    ),
                )

                if track_type == "combined" or primary_track is None:
                    primary_track = track_item
                    primary_webm_valid = track_webm_valid

            assert primary_track is not None
            final_duration = (
                int(duration_seconds)
                if duration_seconds is not None
                else max(int(rec["duration_seconds"]), 0)
            )

            await conn.execute(
                """
                UPDATE recordings
                SET file_name = ?,
                    file_path = ?,
                    duration_seconds = ?,
                    file_size_bytes = ?,
                    status = 'completed',
                    completed_at = ?
                WHERE id = ?;
                """,
                (
                    primary_track.file_name,
                    primary_track.file_path,
                    final_duration,
                    total_written_bytes,
                    completed_at,
                    recording_id,
                ),
            )
            await conn.execute(
                "DELETE FROM recording_chunks WHERE recording_id = ?;",
                (recording_id,),
            )
            await conn.commit()

            transcript_status = rec["transcript_status"]

        self.chunks.cleanup_temp_chunks(recording_id)
        logger.info(
            "Finalized recording: recording_id=%s tracks=%d total_bytes=%d duration_seconds=%d",
            recording_id,
            len(finalized_tracks),
            total_written_bytes,
            final_duration,
        )
        return StopRecordingResponse(
            recording_id=recording_id,
            status="completed",
            file_name=primary_track.file_name,
            duration_seconds=final_duration,
            file_size_bytes=total_written_bytes,
            webm_header_valid=primary_webm_valid,
            tracks=finalized_tracks,
            transcript_path=rec["transcript_path"],
            transcript_status=transcript_status,
            gdrive_file_id=rec["gdrive_file_id"],
            gdrive_public_url=rec["gdrive_public_url"],
            public_share_url=rec["public_share_url"],
            message="Recording finalized successfully",
        )

    async def list_recordings(
        self, params: RecordingQueryParams
    ) -> RecordingListResponse:
        """Return filtered/sorted recordings with track metadata plus aggregate library totals."""
        clauses: list[str] = []
        values: list[str] = []

        if params.search:
            clauses.append("r.meeting_title LIKE ?")
            values.append(f"%{params.search.strip()}%")
        if params.platform:
            clauses.append("r.platform = ?")
            values.append(normalize_platform(params.platform))
        if params.status:
            clauses.append("r.status = ?")
            values.append(params.status.strip().lower())
        if params.date_from:
            clauses.append("substr(r.created_at, 1, 10) >= ?")
            values.append(params.date_from.strip())
        if params.date_to:
            clauses.append("substr(r.created_at, 1, 10) <= ?")
            values.append(params.date_to.strip())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order_sql = "ASC" if params.sort == "oldest" else "DESC"

        sql = f"""
            SELECT
                r.*,
                COUNT(c.id) AS chunk_count
            FROM recordings r
            LEFT JOIN recording_chunks c ON c.recording_id = r.id
            {where_sql}
            GROUP BY r.id
            ORDER BY r.created_at {order_sql};
        """

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, values)
            rows = await cursor.fetchall()

            tracks_cursor = await conn.execute(
                "SELECT * FROM recording_tracks ORDER BY id ASC;"
            )
            track_rows = await tracks_cursor.fetchall()
            tracks_by_rec: dict[str, list[RecordingTrackItem]] = {}
            for tr in track_rows:
                tracks_by_rec.setdefault(tr["recording_id"], []).append(
                    RecordingTrackItem(
                        track_type=tr["track_type"],
                        file_name=tr["file_name"],
                        file_path=tr["file_path"],
                        file_size_bytes=int(tr["file_size_bytes"]),
                        created_at=tr["created_at"],
                    )
                )

            summary_cursor = await conn.execute(
                """
                SELECT
                    COUNT(*) AS total_recordings,
                    COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
                    COALESCE(SUM(file_size_bytes), 0) AS total_size_bytes
                FROM recordings
                WHERE status = 'completed';
                """
            )
            summary_row = await summary_cursor.fetchone()

        items = [
            self._row_to_item(row, tracks_by_rec.get(row["id"], [])) for row in rows
        ]
        summary = RecordingSummary(
            total_recordings=int(summary_row["total_recordings"]) if summary_row else 0,
            total_duration_seconds=(
                int(summary_row["total_duration_seconds"]) if summary_row else 0
            ),
            total_size_bytes=int(summary_row["total_size_bytes"]) if summary_row else 0,
        )
        return RecordingListResponse(recordings=items, summary=summary)

    async def get_recording(self, recording_id: str) -> RecordingItem:
        validate_recording_id(recording_id)
        async with self.db.connection() as conn:
            cursor = await conn.execute(
                """
                SELECT r.*, COUNT(c.id) AS chunk_count
                FROM recordings r
                LEFT JOIN recording_chunks c ON c.recording_id = r.id
                WHERE r.id = ?
                GROUP BY r.id;
                """,
                (recording_id,),
            )
            row = await cursor.fetchone()
            if row is None:
                raise LookupError(f"Recording '{recording_id}' not found.")
            tracks = await self._fetch_tracks(conn, recording_id)
        return self._row_to_item(row, tracks)

    async def get_recording_file_path(
        self, recording_id: str, track: str | None = None
    ) -> tuple[Path, str, str]:
        """Resolve and verify finalized audio path for the primary or requested track."""
        item = await self.get_recording(recording_id)
        if item.status != "completed":
            raise ValidationError(
                f"Recording '{recording_id}' is not finalized for playback or download."
            )

        selected_path: str | None = None
        selected_name: str | None = None
        if track:
            normalized_track = validate_track_type(track)
            for t in item.tracks:
                if t.track_type == normalized_track:
                    selected_path = t.file_path
                    selected_name = t.file_name
                    break
            if selected_path is None:
                # Backward compatibility: single-track legacy recordings had implicit 'combined'
                if normalized_track == "combined" and item.file_path:
                    selected_path = item.file_path
                    selected_name = item.file_name
                else:
                    raise LookupError(
                        f"Track '{normalized_track}' not found for recording '{recording_id}'."
                    )
        else:
            selected_path = item.file_path
            selected_name = item.file_name

        if not selected_path:
            raise ValidationError(
                f"Recording '{recording_id}' has no finalized audio file."
            )
        resolved = safe_resolve_within(
            self.settings.recordings_dir, Path(selected_path)
        )
        if not resolved.exists():
            raise FileNotFoundError(
                f"Audio file for recording '{recording_id}' is missing on disk."
            )
        return resolved, (selected_name or resolved.name), item.meeting_title

    async def get_transcript(self, recording_id: str) -> TranscriptResponse:
        """Read current runtime or finalized transcript file (.md or .txt)."""
        item = await self.get_recording(recording_id)
        content = ""
        file_name: str | None = None
        if item.transcript_path:
            candidate = safe_resolve_within(
                self.settings.recordings_dir, Path(item.transcript_path)
            )
            if candidate.exists():
                content = candidate.read_text(encoding="utf-8")
                file_name = candidate.name

        return TranscriptResponse(
            recording_id=item.id,
            status=item.transcript_status,
            format=item.transcript_format,
            source=item.transcript_source,
            file_name=file_name,
            file_path=item.transcript_path,
            content=content,
        )

    async def get_transcript_file_path(self, recording_id: str) -> tuple[Path, str]:
        """Return verified transcript path and safe download filename."""
        item = await self.get_recording(recording_id)
        if not item.transcript_path:
            raise LookupError(
                f"No transcript available for recording '{recording_id}'."
            )
        resolved = safe_resolve_within(
            self.settings.recordings_dir, Path(item.transcript_path)
        )
        if not resolved.exists():
            raise FileNotFoundError(
                f"Transcript file for recording '{recording_id}' was not found on disk."
            )
        return resolved, resolved.name

    async def generate_transcript(
        self, recording_id: str, source: str, fmt: str
    ) -> TranscriptResponse:
        """Generate or regenerate a .md/.txt transcript from a completed recording track."""
        if self.transcripts is None:
            raise RuntimeError("Transcript service is not configured.")
        item = await self.get_recording(recording_id)
        if item.status != "completed":
            raise ValidationError("Can only generate transcript after recording stops.")

        clean_source = validate_transcript_source(source)
        if clean_source == "none":
            clean_source = "interviewer"
        clean_fmt = validate_transcript_format(fmt)

        # Pick requested track or fall back to primary recording file
        try:
            audio_path, _, _ = await self.get_recording_file_path(
                recording_id, track=clean_source
            )
        except LookupError:
            audio_path, _, _ = await self.get_recording_file_path(recording_id)

        await self.transcripts.generate_transcript_from_file(
            recording_id=item.id,
            meeting_title=item.meeting_title,
            platform=item.platform,
            audio_mode=item.audio_mode,
            created_at_iso=item.created_at,
            audio_file_path=audio_path,
            source_track=clean_source,
            fmt=clean_fmt,
        )
        return await self.get_transcript(recording_id)

    async def enable_public_share(self, recording_id: str) -> RecordingItem:
        if self.public_share is None:
            raise RuntimeError("Public share service is not configured.")
        item = await self.get_recording(recording_id)
        if not item.transcript_path or not Path(item.transcript_path).exists():
            raise ValidationError("Generate a transcript before sharing it publicly.")
        token = self.public_share.generate_share_token()
        url = await asyncio.to_thread(self.public_share.build_public_url, token)
        async with self.db.connection() as conn:
            await conn.execute(
                """
                UPDATE recordings
                SET public_share_enabled = 1,
                    public_share_token = ?,
                    public_share_url = ?
                WHERE id = ?;
                """,
                (token, url, recording_id),
            )
            await conn.commit()
        return await self.get_recording(recording_id)

    async def revoke_public_share(self, recording_id: str) -> RecordingItem:
        validate_recording_id(recording_id)
        async with self.db.connection() as conn:
            cursor = await conn.execute(
                """
                UPDATE recordings
                SET public_share_enabled = 0,
                    public_share_token = NULL,
                    public_share_url = NULL
                WHERE id = ?;
                """,
                (recording_id,),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Recording '{recording_id}' not found.")
            await conn.commit()
        return await self.get_recording(recording_id)

    async def rename_recording(
        self, recording_id: str, new_title: str
    ) -> RecordingItem:
        validate_recording_id(recording_id)
        cleaned = sanitize_meeting_title(new_title)
        async with self.db.connection() as conn:
            cursor = await conn.execute(
                "UPDATE recordings SET meeting_title = ? WHERE id = ?;",
                (cleaned, recording_id),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Recording '{recording_id}' not found.")
            await conn.commit()
        return await self.get_recording(recording_id)

    async def delete_recording(self, recording_id: str) -> DeleteRecordingResponse:
        """Delete all track audio files, transcript file, temp chunks, and SQLite metadata."""
        item = await self.get_recording(recording_id)

        files_to_delete: set[Path] = set()
        if item.file_path:
            files_to_delete.add(Path(item.file_path))
        for track in item.tracks:
            files_to_delete.add(Path(track.file_path))
        if item.transcript_path:
            files_to_delete.add(Path(item.transcript_path))

        for candidate in files_to_delete:
            if candidate.exists():
                resolved = safe_resolve_within(self.settings.recordings_dir, candidate)
                resolved.unlink(missing_ok=True)

        self.chunks.cleanup_temp_chunks(recording_id)

        async with self.db.connection() as conn:
            await conn.execute("DELETE FROM recordings WHERE id = ?;", (recording_id,))
            await conn.commit()

        logger.info("Deleted recording: recording_id=%s", recording_id)
        return DeleteRecordingResponse(
            success=True,
            recording_id=recording_id,
            message="Recording deleted successfully",
        )

    @staticmethod
    async def _fetch_tracks(conn, recording_id: str) -> list[RecordingTrackItem]:
        cursor = await conn.execute(
            "SELECT * FROM recording_tracks WHERE recording_id = ? ORDER BY id ASC;",
            (recording_id,),
        )
        rows = await cursor.fetchall()
        return [
            RecordingTrackItem(
                track_type=r["track_type"],
                file_name=r["file_name"],
                file_path=r["file_path"],
                file_size_bytes=int(r["file_size_bytes"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    @staticmethod
    def _row_to_item(row, tracks: list[RecordingTrackItem]) -> RecordingItem:
        t_path = row["transcript_path"]
        t_avail = bool(t_path and Path(t_path).exists())
        return RecordingItem(
            id=row["id"],
            meeting_title=row["meeting_title"],
            platform=row["platform"],
            file_name=row["file_name"],
            file_path=row["file_path"],
            audio_format=row["audio_format"],
            audio_mode=row["audio_mode"],
            duration_seconds=int(row["duration_seconds"]),
            file_size_bytes=int(row["file_size_bytes"]),
            status=row["status"],
            chunk_count=int(row["chunk_count"]) if "chunk_count" in row.keys() else 0,
            tracks=tracks,
            transcript_enabled=bool(row["transcript_enabled"]),
            transcript_source=row["transcript_source"],
            transcript_format=row["transcript_format"],
            transcript_path=t_path,
            transcript_status=row["transcript_status"],
            transcript_available=t_avail,
            gdrive_sync_enabled=bool(row["gdrive_sync_enabled"]),
            gdrive_file_id=row["gdrive_file_id"],
            gdrive_public_url=row["gdrive_public_url"],
            public_share_enabled=bool(row["public_share_enabled"]),
            public_share_url=row["public_share_url"],
            created_at=row["created_at"],
            completed_at=row["completed_at"],
        )
