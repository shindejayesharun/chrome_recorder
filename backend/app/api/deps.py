"""Dependency providers for FastAPI routes."""

from fastapi import Request

from app.config import Settings
from app.database.connection import DatabaseManager
from app.services.chunk_service import ChunkService
from app.services.gdrive_service import GoogleDriveService
from app.services.public_share_service import PublicShareService
from app.services.recording_service import RecordingService
from app.services.storage_service import StorageService
from app.services.transcript_service import TranscriptService


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_db_dep(request: Request) -> DatabaseManager:
    return request.app.state.db


def get_storage_service(request: Request) -> StorageService:
    return request.app.state.storage_service


def get_chunk_service(request: Request) -> ChunkService:
    return request.app.state.chunk_service


def get_transcript_service(request: Request) -> TranscriptService:
    return request.app.state.transcript_service


def get_gdrive_service(request: Request) -> GoogleDriveService:
    return request.app.state.gdrive_service


def get_public_share_service(request: Request) -> PublicShareService:
    return request.app.state.public_share_service


def get_recording_service(request: Request) -> RecordingService:
    return request.app.state.recording_service
