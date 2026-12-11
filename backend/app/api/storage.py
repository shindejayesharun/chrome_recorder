"""Storage usage and SQLite backup API endpoints."""

from fastapi import APIRouter, Depends

from app.api.deps import get_storage_service
from app.database.models import BackupResponse, StorageUsageResponse
from app.services.storage_service import StorageService

router = APIRouter(prefix="/api/storage", tags=["storage"])


@router.get("/usage", response_model=StorageUsageResponse)
async def get_storage_usage(
    storage: StorageService = Depends(get_storage_service),
) -> StorageUsageResponse:
    """Return disk capacity, recordings storage consumption, and low-space warning."""
    return await storage.get_storage_usage()


@router.post("/backup", response_model=BackupResponse)
async def create_backup(
    storage: StorageService = Depends(get_storage_service),
) -> BackupResponse:
    """Create a local SQLite database backup inside backups/."""
    return storage.create_database_backup()
