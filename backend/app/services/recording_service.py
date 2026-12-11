"""Recording lifecycle, finalization, recovery, and library management service."""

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
    StartRecordingRequest,
    StartRecordingResponse,
    StopRecordingResponse,
)
from app.services.chunk_service import ChunkService
from app.services.storage_service import StorageService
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
    verify_token,
)

logger = logging.getLogger(__name__)
STREAM_COPY_BUFFER_BYTES = 64 * 1024


class UnauthorizedRecordingError(PermissionError):
    """Raised when X-Recording-Token is missing or does not match session."""


class RecordingService:
    """Manages recording sessions, file finalization, metadata queries, and deletion."""

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        storage: StorageService,
        chunks: ChunkService,
    ) -> None:
        self.settings = settings
        self.db = db
        self.storage = storage
        self.chunks = chunks

    async def start_recording(
        self, payload: StartRecordingRequest
    ) -> StartRecordingResponse:
        """Create a new recording session and return its ID and session token."""
        title = sanitize_meeting_title(payload.meeting_title)
        platform = normalize_platform(payload.platform)
        audio_format = validate_audio_format(payload.audio_format)
        audio_mode = validate_audio_mode(payload.audio_mode)

        ensure_storage_directories(self.settings)
        self.storage.ensure_sufficient_space()

        now = datetime.now(timezone.utc)
        recording_id = f"rec_{now.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(3)}"
        raw_token = generate_recording_token()
        token_hash = hash_token(raw_token)
        created_at = now.isoformat()

        async with self.db.connection() as conn:
            await conn.execute(
                """
                INSERT INTO recordings (
                    id, meeting_title, platform, audio_format, audio_mode,
                    duration_seconds, file_size_bytes, status, session_token_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, 0, 0, 'recording', ?, ?);
                """,
                (
                    recording_id,
                    title,
                    platform,
                    audio_format,
                    audio_mode,
                    token_hash,
                    created_at,
                ),
            )
            await conn.commit()

        logger.info(
            "Started recording session: recording_id=%s platform=%s",
            recording_id,
            platform,
        )
        return StartRecordingResponse(
            recording_id=recording_id,
            recording_token=raw_token,
            status="recording",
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
        """Transition an active recording to paused state."""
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
        """Transition a paused recording back to recording state."""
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
        """Verify session token and finalize uploaded chunks into a permanent WebM file."""
        await self.verify_session_token(recording_id, provided_token)
        return await self._finalize_recording(
            recording_id=recording_id, duration_seconds=duration_seconds
        )

    async def recover_recording(
        self, recording_id: str, duration_seconds: int | None = None
    ) -> StopRecordingResponse:
        """Recover and finalize an interrupted session that still has uploaded chunks."""
        validate_recording_id(recording_id)
        return await self._finalize_recording(
            recording_id=recording_id, duration_seconds=duration_seconds
        )

    async def _finalize_recording(
        self, recording_id: str, duration_seconds: int | None = None
    ) -> StopRecordingResponse:
        """Stream-concatenate temporary chunks into permanent storage and update SQLite."""
        validate_recording_id(recording_id)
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
                    return StopRecordingResponse(
                        recording_id=recording_id,
                        status="completed",
                        file_name=rec["file_name"] or existing_file.name,
                        duration_seconds=int(rec["duration_seconds"]),
                        file_size_bytes=int(rec["file_size_bytes"]),
                        webm_header_valid=has_webm_ebml_header(existing_file),
                        message="Recording already finalized",
                    )

            chunk_cursor = await conn.execute(
                """
                SELECT sequence_number, file_path, size_bytes
                FROM recording_chunks
                WHERE recording_id = ?
                ORDER BY sequence_number ASC;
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

            expected_total_bytes = sum(int(row["size_bytes"]) for row in chunk_rows)
            if expected_total_bytes <= 0:
                raise ValidationError("Uploaded audio chunks have zero total size.")

            self.storage.ensure_sufficient_space(required_bytes=expected_total_bytes)

            created_dt = datetime.fromisoformat(rec["created_at"])
            target_dir = safe_resolve_within(
                self.settings.recordings_dir,
                self.settings.recordings_dir
                / created_dt.strftime("%Y")
                / created_dt.strftime("%m"),
            )
            target_dir.mkdir(parents=True, exist_ok=True)

            audio_format = rec["audio_format"] or "webm"
            file_name = f"{recording_id}.{audio_format}"
            final_path = safe_resolve_within(target_dir, target_dir / file_name)
            part_path = safe_resolve_within(target_dir, target_dir / f"{file_name}.part")

            written_bytes = 0
            try:
                with part_path.open("wb") as out_handle:
                    for chunk in chunk_rows:
                        chunk_path = Path(chunk["file_path"])
                        if not chunk_path.exists():
                            raise FileNotFoundError(
                                f"Missing chunk file sequence {chunk['sequence_number']}."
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

            if written_bytes <= 0 or written_bytes != expected_total_bytes:
                part_path.unlink(missing_ok=True)
                raise RuntimeError(
                    f"Integrity check failed: expected {expected_total_bytes} bytes, wrote {written_bytes} bytes."
                )

            os.replace(part_path, final_path)
            webm_valid = has_webm_ebml_header(final_path)
            if not webm_valid:
                logger.warning(
                    "Finalized file lacks WebM EBML header: recording_id=%s",
                    recording_id,
                )

            completed_at = datetime.now(timezone.utc).isoformat()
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
                    file_name,
                    str(final_path),
                    final_duration,
                    written_bytes,
                    completed_at,
                    recording_id,
                ),
            )
            await conn.execute(
                "DELETE FROM recording_chunks WHERE recording_id = ?;",
                (recording_id,),
            )
            await conn.commit()

        self.chunks.cleanup_temp_chunks(recording_id)
        logger.info(
            "Finalized recording: recording_id=%s file_size_bytes=%d duration_seconds=%d",
            recording_id,
            written_bytes,
            final_duration,
        )
        return StopRecordingResponse(
            recording_id=recording_id,
            status="completed",
            file_name=file_name,
            duration_seconds=final_duration,
            file_size_bytes=written_bytes,
            webm_header_valid=webm_valid,
            message="Recording finalized successfully",
        )

    async def list_recordings(
        self, params: RecordingQueryParams
    ) -> RecordingListResponse:
        """Return filtered/sorted recordings plus aggregate library totals."""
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

        items = [self._row_to_item(row) for row in rows]
        summary = RecordingSummary(
            total_recordings=int(summary_row["total_recordings"]) if summary_row else 0,
            total_duration_seconds=(
                int(summary_row["total_duration_seconds"]) if summary_row else 0
            ),
            total_size_bytes=int(summary_row["total_size_bytes"]) if summary_row else 0,
        )
        return RecordingListResponse(recordings=items, summary=summary)

    async def get_recording(self, recording_id: str) -> RecordingItem:
        """Fetch single recording details by ID."""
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
        return self._row_to_item(row)

    async def get_recording_file_path(self, recording_id: str) -> tuple[Path, str, str]:
        """Resolve and verify the finalized recording path inside recordings_dir."""
        item = await self.get_recording(recording_id)
        if item.status != "completed" or not item.file_path:
            raise ValidationError(
                f"Recording '{recording_id}' is not finalized for playback or download."
            )
        resolved = safe_resolve_within(self.settings.recordings_dir, Path(item.file_path))
        if not resolved.exists():
            raise FileNotFoundError(
                f"Audio file for recording '{recording_id}' is missing on disk."
            )
        file_name = item.file_name or resolved.name
        return resolved, file_name, item.meeting_title

    async def rename_recording(
        self, recording_id: str, new_title: str
    ) -> RecordingItem:
        """Update meeting_title metadata for an existing recording."""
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
        """Delete recording file, temporary chunks, and SQLite metadata."""
        item = await self.get_recording(recording_id)
        if item.file_path:
            candidate = Path(item.file_path)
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
    def _row_to_item(row) -> RecordingItem:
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
            created_at=row["created_at"],
            completed_at=row["completed_at"],
        )
