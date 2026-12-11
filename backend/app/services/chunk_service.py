"""Chunk upload, deduplication, and temporary storage management."""

import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from app.config import Settings
from app.database.connection import DatabaseManager
from app.database.models import ChunkUploadResponse
from app.services.storage_service import StorageService
from app.utils.file_utils import safe_resolve_within
from app.utils.validation import ValidationError, validate_recording_id

logger = logging.getLogger(__name__)


class ChunkService:
    """Handles incremental audio chunk persistence and deduplication."""

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        storage: StorageService,
    ) -> None:
        self.settings = settings
        self.db = db
        self.storage = storage

    def get_recording_temp_dir(self, recording_id: str) -> Path:
        validate_recording_id(recording_id)
        return safe_resolve_within(
            self.settings.temp_dir, self.settings.temp_dir / recording_id
        )

    async def save_chunk(
        self,
        recording_id: str,
        sequence_number: int,
        payload: bytes,
    ) -> ChunkUploadResponse:
        """Persist an uploaded audio chunk idempotently."""
        validate_recording_id(recording_id)
        if sequence_number < 1:
            raise ValidationError("X-Chunk-Sequence must be >= 1.")
        if not payload:
            raise ValidationError("Chunk payload cannot be empty.")
        if len(payload) > self.settings.max_chunk_bytes:
            raise ValidationError(
                f"Chunk exceeds maximum size of {self.settings.max_chunk_bytes} bytes."
            )

        self.storage.ensure_sufficient_space(required_bytes=len(payload))

        async with self.db.connection() as conn:
            cursor = await conn.execute(
                "SELECT id, status FROM recordings WHERE id = ?;",
                (recording_id,),
            )
            rec = await cursor.fetchone()
            if rec is None:
                raise LookupError(f"Recording '{recording_id}' not found.")
            if rec["status"] not in ("recording", "paused"):
                raise ValidationError(
                    f"Cannot upload chunks when recording status is '{rec['status']}'."
                )

            dup_cursor = await conn.execute(
                """
                SELECT file_path, size_bytes
                FROM recording_chunks
                WHERE recording_id = ? AND sequence_number = ?;
                """,
                (recording_id, sequence_number),
            )
            existing = await dup_cursor.fetchone()
            if existing is not None:
                existing_path = Path(existing["file_path"])
                if existing_path.exists():
                    logger.info(
                        "Duplicate chunk ignored: recording_id=%s seq=%d",
                        recording_id,
                        sequence_number,
                    )
                    return ChunkUploadResponse(
                        success=True,
                        recording_id=recording_id,
                        chunk_sequence=sequence_number,
                        size_bytes=int(existing["size_bytes"]),
                        duplicate=True,
                    )

            temp_dir = self.get_recording_temp_dir(recording_id)
            temp_dir.mkdir(parents=True, exist_ok=True)
            chunk_path = safe_resolve_within(
                temp_dir, temp_dir / f"chunk_{sequence_number:06d}.webm"
            )
            part_path = safe_resolve_within(
                temp_dir, temp_dir / f"chunk_{sequence_number:06d}.webm.part"
            )

            with part_path.open("wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(part_path, chunk_path)

            uploaded_at = datetime.now(timezone.utc).isoformat()
            size_bytes = len(payload)

            if existing is None:
                await conn.execute(
                    """
                    INSERT INTO recording_chunks (
                        recording_id, sequence_number, file_path, size_bytes, uploaded_at
                    ) VALUES (?, ?, ?, ?, ?);
                    """,
                    (
                        recording_id,
                        sequence_number,
                        str(chunk_path),
                        size_bytes,
                        uploaded_at,
                    ),
                )
            else:
                await conn.execute(
                    """
                    UPDATE recording_chunks
                    SET file_path = ?, size_bytes = ?, uploaded_at = ?
                    WHERE recording_id = ? AND sequence_number = ?;
                    """,
                    (
                        str(chunk_path),
                        size_bytes,
                        uploaded_at,
                        recording_id,
                        sequence_number,
                    ),
                )

            await conn.execute(
                """
                UPDATE recordings
                SET file_size_bytes = (
                    SELECT COALESCE(SUM(size_bytes), 0)
                    FROM recording_chunks
                    WHERE recording_id = ?
                )
                WHERE id = ?;
                """,
                (recording_id, recording_id),
            )
            await conn.commit()

        logger.info(
            "Stored chunk: recording_id=%s seq=%d size_bytes=%d",
            recording_id,
            sequence_number,
            size_bytes,
        )
        return ChunkUploadResponse(
            success=True,
            recording_id=recording_id,
            chunk_sequence=sequence_number,
            size_bytes=size_bytes,
            duplicate=False,
        )

    def cleanup_temp_chunks(self, recording_id: str) -> None:
        """Delete temporary chunk directory for a recording if it exists."""
        temp_dir = self.get_recording_temp_dir(recording_id)
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
