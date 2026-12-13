"""Pydantic request and response models for the LocalMeetRecorder API."""

from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    app_name: str
    version: str
    storage_dir: str
    database_connected: bool
    free_space_bytes: int
    low_disk_warning: bool


class RecordingTrackItem(BaseModel):
    track_type: str
    file_name: str
    file_path: str
    file_size_bytes: int
    created_at: str


class StartRecordingRequest(BaseModel):
    meeting_title: str = Field(..., min_length=1, max_length=200)
    platform: str = Field(default="google_meet")
    audio_format: str = Field(default="webm")
    audio_mode: str = Field(default="both")
    transcript_enabled: bool = Field(default=True)
    transcript_source: str = Field(default="interviewer")
    transcript_format: str = Field(default="md")
    gdrive_sync_enabled: bool = Field(default=False)
    public_share_enabled: bool = Field(default=False)


class StartRecordingResponse(BaseModel):
    recording_id: str
    recording_token: str
    status: str
    audio_mode: str
    transcript_enabled: bool
    transcript_source: str
    transcript_format: str
    transcript_path: str | None = None
    gdrive_sync_enabled: bool = False
    gdrive_file_id: str | None = None
    gdrive_public_url: str | None = None
    public_share_enabled: bool = False
    public_share_url: str | None = None
    message: str


class ChunkUploadResponse(BaseModel):
    success: bool
    recording_id: str
    track: str
    chunk_sequence: int
    size_bytes: int
    duplicate: bool = False


class StopRecordingRequest(BaseModel):
    duration_seconds: int | None = Field(default=None, ge=0)


class StopRecordingResponse(BaseModel):
    recording_id: str
    status: str
    file_name: str
    duration_seconds: int
    file_size_bytes: int
    webm_header_valid: bool
    tracks: list[RecordingTrackItem] = []
    transcript_path: str | None = None
    transcript_status: str = "disabled"
    gdrive_file_id: str | None = None
    gdrive_public_url: str | None = None
    public_share_url: str | None = None
    message: str


class RecordingStatusResponse(BaseModel):
    recording_id: str
    status: str
    message: str


class RenameRecordingRequest(BaseModel):
    meeting_title: str = Field(..., min_length=1, max_length=200)


class RecordingItem(BaseModel):
    id: str
    meeting_title: str
    platform: str
    file_name: str | None = None
    file_path: str | None = None
    audio_format: str
    audio_mode: str
    duration_seconds: int
    file_size_bytes: int
    status: str
    chunk_count: int = 0
    tracks: list[RecordingTrackItem] = []
    transcript_enabled: bool = False
    transcript_source: str = "none"
    transcript_format: str = "md"
    transcript_path: str | None = None
    transcript_status: str = "disabled"
    transcript_available: bool = False
    gdrive_sync_enabled: bool = False
    gdrive_file_id: str | None = None
    gdrive_public_url: str | None = None
    public_share_enabled: bool = False
    public_share_url: str | None = None
    created_at: str
    completed_at: str | None = None


class TranscriptResponse(BaseModel):
    recording_id: str
    status: str
    format: str
    source: str
    file_name: str | None = None
    file_path: str | None = None
    content: str = ""


class RecordingSummary(BaseModel):
    total_recordings: int
    total_duration_seconds: int
    total_size_bytes: int


class RecordingListResponse(BaseModel):
    recordings: list[RecordingItem]
    summary: RecordingSummary


class StorageUsageResponse(BaseModel):
    storage_dir: str
    recordings_dir: str
    disk_total_bytes: int
    disk_used_bytes: int
    disk_free_bytes: int
    recordings_bytes: int
    temp_bytes: int
    backups_bytes: int
    database_bytes: int
    total_recordings: int
    low_disk_warning: bool
    min_free_space_bytes: int
    low_disk_warning_bytes: int


class BackupResponse(BaseModel):
    success: bool
    backup_file: str
    size_bytes: int
    created_at: str


class DeleteRecordingResponse(BaseModel):
    success: bool
    recording_id: str
    message: str


class RecordingQueryParams(BaseModel):
    search: str | None = None
    platform: str | None = None
    status: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    sort: Literal["newest", "oldest"] = "newest"
