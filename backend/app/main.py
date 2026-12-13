"""FastAPI application entrypoint, middleware, and exception handlers."""

import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.gdrive import router as gdrive_router
from app.api.health import router as health_router
from app.api.recordings import router as recordings_router
from app.api.storage import router as storage_router
from app.config import Settings, get_settings
from app.database.connection import DatabaseManager
from app.logging_config import configure_logging
from app.services.chunk_service import ChunkService
from app.services.gdrive_service import GoogleDriveService
from app.services.public_share_service import PublicShareService
from app.services.recording_service import RecordingService, UnauthorizedRecordingError
from app.services.storage_service import InsufficientStorageError, StorageService
from app.services.transcript_service import TranscriptService
from app.utils.file_utils import ensure_storage_directories
from app.utils.validation import ValidationError

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    ensure_storage_directories(resolved_settings)
    configure_logging(resolved_settings.log_file_path, resolved_settings.log_level)

    db = DatabaseManager(resolved_settings.db_path)
    storage_service = StorageService(resolved_settings, db)
    chunk_service = ChunkService(resolved_settings, db, storage_service)
    gdrive_service = GoogleDriveService(resolved_settings)
    public_share_service = PublicShareService(resolved_settings, db)
    transcript_service = TranscriptService(resolved_settings, db, gdrive_service)
    recording_service = RecordingService(
        resolved_settings,
        db,
        storage_service,
        chunk_service,
        transcript_service,
        gdrive_service,
        public_share_service,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        ensure_storage_directories(resolved_settings)
        await db.initialize()
        logger.info(
            "LocalMeetRecorder backend started: storage_dir=%s",
            resolved_settings.storage_dir,
        )
        yield
        public_share_service.shutdown()
        logger.info("LocalMeetRecorder backend shutting down")

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description="Local-first meeting recording backend for Chrome extension and React dashboard.",
        lifespan=lifespan,
    )

    app.state.settings = resolved_settings
    app.state.db = db
    app.state.storage_service = storage_service
    app.state.chunk_service = chunk_service
    app.state.gdrive_service = gdrive_service
    app.state.public_share_service = public_share_service
    app.state.transcript_service = transcript_service
    app.state.recording_service = recording_service

    origin_regex = re.compile(resolved_settings.allowed_origin_regex)
    allowed_origins_set = set(resolved_settings.allowed_origins)

    @app.middleware("http")
    async def validate_origin_and_method(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin:
            if origin not in allowed_origins_set and not origin_regex.match(origin):
                logger.warning("Blocked request from disallowed origin: %s", origin)
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Origin is not authorized."},
                )
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.allowed_origins,
        allow_origin_regex=resolved_settings.allowed_origin_regex,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "X-Chunk-Sequence",
            "X-Recording-Token",
            "X-Audio-Track",
            "Range",
        ],
        expose_headers=["Content-Range", "Accept-Ranges", "Content-Length"],
    )

    @app.exception_handler(ValidationError)
    async def validation_error_handler(_: Request, exc: ValidationError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(UnauthorizedRecordingError)
    async def unauthorized_error_handler(
        _: Request, exc: UnauthorizedRecordingError
    ):
        return JSONResponse(status_code=401, content={"detail": str(exc)})

    @app.exception_handler(LookupError)
    async def not_found_handler(_: Request, exc: LookupError):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(FileNotFoundError)
    async def file_not_found_handler(_: Request, exc: FileNotFoundError):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(InsufficientStorageError)
    async def storage_full_handler(_: Request, exc: InsufficientStorageError):
        return JSONResponse(status_code=507, content={"detail": str(exc)})

    app.include_router(health_router)
    app.include_router(recordings_router)
    app.include_router(storage_router)
    app.include_router(gdrive_router)

    # Serve production React dashboard bundle if built (enables single-process Windows app)
    dashboard_dist = Path(__file__).resolve().parents[2] / "dashboard" / "dist"
    dashboard_index = dashboard_dist / "index.html"
    assets_dir = dashboard_dist / "assets"
    if dashboard_index.exists():
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="dashboard-assets")

        @app.get("/", include_in_schema=False)
        async def serve_dashboard_root():
            return FileResponse(dashboard_index)

    return app


app = create_app()
