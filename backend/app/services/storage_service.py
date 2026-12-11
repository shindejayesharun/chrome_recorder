"""Storage monitoring, disk space guards, and SQLite backup service."""

import shutil
import sqlite3
from datetime import datetime, timezone

from app.config import Settings
from app.database.connection import DatabaseManager
from app.database.models import BackupResponse, StorageUsageResponse
from app.utils.file_utils import ensure_storage_directories, get_directory_size_bytes


class InsufficientStorageError(RuntimeError):
    """Raised when disk free space falls below the configured minimum threshold."""


class StorageService:
    """Monitors disk space and performs local SQLite database backups."""

    def __init__(self, settings: Settings, db: DatabaseManager) -> None:
        self.settings = settings
        self.db = db

    def get_disk_usage(self) -> tuple[int, int, int]:
        """Return (total_bytes, used_bytes, free_bytes) for the configured storage drive."""
        ensure_storage_directories(self.settings)
        usage = shutil.disk_usage(self.settings.storage_dir)
        return usage.total, usage.used, usage.free

    def ensure_sufficient_space(self, required_bytes: int = 0) -> None:
        """Raise InsufficientStorageError if available disk space is below safe minimum."""
        _, _, free = self.get_disk_usage()
        threshold = max(self.settings.min_free_space_bytes, required_bytes)
        if free < threshold:
            raise InsufficientStorageError(
                f"Insufficient free disk space ({free // (1024 * 1024)} MB available; "
                f"at least {threshold // (1024 * 1024)} MB required)."
            )

    def is_low_disk_warning(self, free_bytes: int | None = None) -> bool:
        """Return True if free space is below the warning threshold."""
        if free_bytes is None:
            _, _, free_bytes = self.get_disk_usage()
        return free_bytes < self.settings.low_disk_warning_bytes

    async def get_storage_usage(self) -> StorageUsageResponse:
        """Collect complete storage, disk, and recording count metrics."""
        total, used, free = self.get_disk_usage()
        recordings_bytes = get_directory_size_bytes(self.settings.recordings_dir)
        temp_bytes = get_directory_size_bytes(self.settings.temp_dir)
        backups_bytes = get_directory_size_bytes(self.settings.backups_dir)
        db_bytes = (
            self.settings.db_path.stat().st_size if self.settings.db_path.exists() else 0
        )

        async with self.db.connection() as conn:
            cursor = await conn.execute(
                "SELECT COUNT(*) AS cnt FROM recordings WHERE status = 'completed';"
            )
            row = await cursor.fetchone()
            total_recordings = int(row["cnt"]) if row else 0

        return StorageUsageResponse(
            storage_dir=str(self.settings.storage_dir),
            recordings_dir=str(self.settings.recordings_dir),
            disk_total_bytes=total,
            disk_used_bytes=used,
            disk_free_bytes=free,
            recordings_bytes=recordings_bytes,
            temp_bytes=temp_bytes,
            backups_bytes=backups_bytes,
            database_bytes=db_bytes,
            total_recordings=total_recordings,
            low_disk_warning=self.is_low_disk_warning(free),
            min_free_space_bytes=self.settings.min_free_space_bytes,
            low_disk_warning_bytes=self.settings.low_disk_warning_bytes,
        )

    def create_database_backup(self) -> BackupResponse:
        """Create a consistent SQLite backup inside backups/ using sqlite3.backup()."""
        ensure_storage_directories(self.settings)
        now = datetime.now(timezone.utc)
        stamp = now.strftime("%Y%m%d_%H%M%S_%f")
        backup_path = self.settings.backups_dir / f"recordings_{stamp}.db"

        with sqlite3.connect(self.settings.db_path) as src_conn:
            with sqlite3.connect(backup_path) as dst_conn:
                src_conn.backup(dst_conn)

        return BackupResponse(
            success=True,
            backup_file=str(backup_path),
            size_bytes=backup_path.stat().st_size,
            created_at=now.isoformat(),
        )
