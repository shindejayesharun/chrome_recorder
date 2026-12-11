"""Health check API endpoint."""

from fastapi import APIRouter, Depends

from app.api.deps import get_db_dep, get_settings_dep, get_storage_service
from app.config import Settings
from app.database.connection import DatabaseManager
from app.database.models import HealthResponse
from app.services.storage_service import StorageService

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check(
    settings: Settings = Depends(get_settings_dep),
    db: DatabaseManager = Depends(get_db_dep),
    storage: StorageService = Depends(get_storage_service),
) -> HealthResponse:
    """Return backend health, DB connectivity, and available local disk space."""
    db_ok = False
    async with db.connection() as conn:
        cursor = await conn.execute("SELECT 1;")
        row = await cursor.fetchone()
        db_ok = row is not None

    _, _, free_bytes = storage.get_disk_usage()
    return HealthResponse(
        status="healthy" if db_ok else "degraded",
        app_name=settings.app_name,
        version=settings.app_version,
        storage_dir=str(settings.storage_dir),
        database_connected=db_ok,
        free_space_bytes=free_bytes,
        low_disk_warning=storage.is_low_disk_warning(free_bytes),
    )
