"""SQLite connection manager and schema initialization."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import aiosqlite

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS recordings (
    id TEXT PRIMARY KEY,
    meeting_title TEXT NOT NULL,
    platform TEXT NOT NULL,
    file_name TEXT,
    file_path TEXT,
    audio_format TEXT NOT NULL DEFAULT 'webm',
    audio_mode TEXT NOT NULL DEFAULT 'combined',
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    file_size_bytes INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'recording',
    session_token_hash TEXT,
    transcript_enabled INTEGER NOT NULL DEFAULT 0,
    transcript_source TEXT NOT NULL DEFAULT 'none',
    transcript_format TEXT NOT NULL DEFAULT 'md',
    transcript_path TEXT,
    transcript_status TEXT NOT NULL DEFAULT 'disabled',
    gdrive_sync_enabled INTEGER NOT NULL DEFAULT 0,
    gdrive_file_id TEXT,
    gdrive_public_url TEXT,
    public_share_enabled INTEGER NOT NULL DEFAULT 0,
    public_share_token TEXT,
    public_share_url TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS recording_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recording_id TEXT NOT NULL,
    track TEXT NOT NULL DEFAULT 'combined',
    sequence_number INTEGER NOT NULL,
    file_path TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    uploaded_at TEXT NOT NULL,
    FOREIGN KEY (recording_id) REFERENCES recordings(id) ON DELETE CASCADE,
    UNIQUE (recording_id, track, sequence_number)
);

CREATE TABLE IF NOT EXISTS recording_tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recording_id TEXT NOT NULL,
    track_type TEXT NOT NULL,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (recording_id) REFERENCES recordings(id) ON DELETE CASCADE,
    UNIQUE (recording_id, track_type)
);

CREATE INDEX IF NOT EXISTS idx_recordings_created_at ON recordings(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_recordings_status ON recordings(status);
CREATE INDEX IF NOT EXISTS idx_chunks_recording_seq ON recording_chunks(recording_id, track, sequence_number);
CREATE INDEX IF NOT EXISTS idx_tracks_recording ON recording_tracks(recording_id);
"""


class DatabaseManager:
    """Manages async SQLite connections and schema migrations."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    async def initialize(self) -> None:
        """Create database file, enable WAL/FKs, and ensure tables exist."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("PRAGMA journal_mode=WAL;")
            await conn.execute("PRAGMA foreign_keys=ON;")
            await self._migrate_chunks_table_if_needed(conn)
            await conn.executescript(SCHEMA_SQL)
            await self._ensure_columns(conn)
            await conn.commit()

    async def _migrate_chunks_table_if_needed(self, conn: aiosqlite.Connection) -> None:
        """Upgrade legacy recording_chunks table (without track column) safely."""
        cursor = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='recording_chunks';"
        )
        if await cursor.fetchone() is None:
            return
        col_cursor = await conn.execute("PRAGMA table_info(recording_chunks);")
        cols = {row[1] for row in await col_cursor.fetchall()}
        if "track" in cols:
            return
        await conn.executescript(
            """
            ALTER TABLE recording_chunks RENAME TO recording_chunks_legacy;
            CREATE TABLE recording_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recording_id TEXT NOT NULL,
                track TEXT NOT NULL DEFAULT 'combined',
                sequence_number INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                uploaded_at TEXT NOT NULL,
                FOREIGN KEY (recording_id) REFERENCES recordings(id) ON DELETE CASCADE,
                UNIQUE (recording_id, track, sequence_number)
            );
            INSERT INTO recording_chunks (id, recording_id, track, sequence_number, file_path, size_bytes, uploaded_at)
            SELECT id, recording_id, 'combined', sequence_number, file_path, size_bytes, uploaded_at
            FROM recording_chunks_legacy;
            DROP TABLE recording_chunks_legacy;
            """
        )

    async def _ensure_columns(self, conn: aiosqlite.Connection) -> None:
        """Apply safe additive column migrations if upgrading from an older DB."""
        cursor = await conn.execute("PRAGMA table_info(recordings);")
        existing = {row[1] for row in await cursor.fetchall()}
        additions = {
            "session_token_hash": "TEXT",
            "transcript_enabled": "INTEGER NOT NULL DEFAULT 0",
            "transcript_source": "TEXT NOT NULL DEFAULT 'none'",
            "transcript_format": "TEXT NOT NULL DEFAULT 'md'",
            "transcript_path": "TEXT",
            "transcript_status": "TEXT NOT NULL DEFAULT 'disabled'",
            "gdrive_sync_enabled": "INTEGER NOT NULL DEFAULT 0",
            "gdrive_file_id": "TEXT",
            "gdrive_public_url": "TEXT",
            "public_share_enabled": "INTEGER NOT NULL DEFAULT 0",
            "public_share_token": "TEXT",
            "public_share_url": "TEXT",
        }
        for col, col_def in additions.items():
            if col not in existing:
                await conn.execute(f"ALTER TABLE recordings ADD COLUMN {col} {col_def};")

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[aiosqlite.Connection]:
        """Yield a configured aiosqlite connection with Row factory enabled."""
        conn = await aiosqlite.connect(self.db_path)
        conn.row_factory = aiosqlite.Row
        try:
            await conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
        finally:
            await conn.close()
