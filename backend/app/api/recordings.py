"""Recording session, multi-track chunk upload, streaming, transcript, and CRUD API endpoints."""

import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Body, Depends, Header, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import (
    get_chunk_service,
    get_recording_service,
    get_settings_dep,
    get_transcript_service,
)
from app.config import Settings
from app.database.models import (
    ChunkUploadResponse,
    DeleteRecordingResponse,
    RecordingItem,
    RecordingListResponse,
    RecordingQueryParams,
    RecordingStatusResponse,
    RenameRecordingRequest,
    StartRecordingRequest,
    StartRecordingResponse,
    StopRecordingRequest,
    StopRecordingResponse,
    TranscriptResponse,
)
from app.services.chunk_service import ChunkService
from app.services.recording_service import RecordingService
from app.services.transcript_service import TranscriptService
from app.utils.file_utils import parse_range_header
from app.utils.validation import ValidationError

router = APIRouter(prefix="/api/recordings", tags=["recordings"])


class GenerateTranscriptRequest(BaseModel):
    source: str = Field(default="interviewer")
    format: str = Field(default="md")


def _safe_download_filename(title: str, fallback_name: str) -> str:
    """Build a clean, filesystem-safe filename for Content-Disposition downloads."""
    cleaned = re.sub(r"[^a-zA-Z0-9._ -]+", "_", title).strip(" ._")
    ext = Path(fallback_name).suffix or ".webm"
    return f"{cleaned}{ext}" if cleaned else fallback_name


def _iter_file_range(file_path: Path, start: int, end: int, chunk_size: int = 64 * 1024):
    """Stream a byte range from file_path without loading the file into RAM."""
    remaining = end - start + 1
    with file_path.open("rb") as handle:
        handle.seek(start)
        while remaining > 0:
            to_read = min(chunk_size, remaining)
            data = handle.read(to_read)
            if not data:
                break
            remaining -= len(data)
            yield data


@router.post("/start", response_model=StartRecordingResponse, status_code=201)
async def start_recording(
    payload: StartRecordingRequest,
    service: RecordingService = Depends(get_recording_service),
) -> StartRecordingResponse:
    """Initialize a new multi-track recording session and optional runtime transcript."""
    return await service.start_recording(payload)


@router.post("/{recording_id}/chunks", response_model=ChunkUploadResponse)
async def upload_chunk(
    recording_id: str,
    request: Request,
    x_chunk_sequence: int = Header(..., alias="X-Chunk-Sequence"),
    x_recording_token: str | None = Header(default=None, alias="X-Recording-Token"),
    x_audio_track: str = Header(default="combined", alias="X-Audio-Track"),
    service: RecordingService = Depends(get_recording_service),
    chunks: ChunkService = Depends(get_chunk_service),
    transcripts: TranscriptService = Depends(get_transcript_service),
    settings: Settings = Depends(get_settings_dep),
) -> ChunkUploadResponse:
    """Receive and store a single binary WebM audio chunk for a specific track."""
    await service.verify_session_token(recording_id, x_recording_token)

    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            declared = int(content_length)
        except ValueError as exc:
            raise ValidationError("Invalid Content-Length header.") from exc
        if declared > settings.max_chunk_bytes:
            raise ValidationError(
                f"Chunk exceeds maximum size of {settings.max_chunk_bytes} bytes."
            )

    body = await request.body()
    resp, chunk_path = await chunks.save_chunk(
        recording_id, x_chunk_sequence, body, track=x_audio_track
    )
    if not resp.duplicate:
        transcripts.schedule_chunk_transcription(
            recording_id=recording_id,
            track=resp.track,
            sequence_number=resp.chunk_sequence,
            chunk_path=chunk_path,
        )
    return resp


@router.post("/{recording_id}/pause", response_model=RecordingStatusResponse)
async def pause_recording(
    recording_id: str,
    x_recording_token: str | None = Header(default=None, alias="X-Recording-Token"),
    service: RecordingService = Depends(get_recording_service),
) -> RecordingStatusResponse:
    return await service.pause_recording(recording_id, x_recording_token)


@router.post("/{recording_id}/resume", response_model=RecordingStatusResponse)
async def resume_recording(
    recording_id: str,
    x_recording_token: str | None = Header(default=None, alias="X-Recording-Token"),
    service: RecordingService = Depends(get_recording_service),
) -> RecordingStatusResponse:
    return await service.resume_recording(recording_id, x_recording_token)


@router.post("/{recording_id}/stop", response_model=StopRecordingResponse)
async def stop_recording(
    recording_id: str,
    x_recording_token: str | None = Header(default=None, alias="X-Recording-Token"),
    payload: StopRecordingRequest | None = Body(default=None),
    service: RecordingService = Depends(get_recording_service),
) -> StopRecordingResponse:
    duration_seconds = payload.duration_seconds if payload else None
    return await service.stop_recording(
        recording_id, x_recording_token, duration_seconds=duration_seconds
    )


@router.post("/{recording_id}/recover", response_model=StopRecordingResponse)
async def recover_recording(
    recording_id: str,
    force: bool = Query(default=False),
    payload: StopRecordingRequest | None = Body(default=None),
    service: RecordingService = Depends(get_recording_service),
) -> StopRecordingResponse:
    duration_seconds = payload.duration_seconds if payload else None
    return await service.recover_recording(
        recording_id, duration_seconds=duration_seconds, force=force
    )


@router.get("", response_model=RecordingListResponse)
async def list_recordings(
    search: str | None = Query(default=None),
    platform: str | None = Query(default=None),
    status: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    sort: Literal["newest", "oldest"] = Query(default="newest"),
    service: RecordingService = Depends(get_recording_service),
) -> RecordingListResponse:
    params = RecordingQueryParams(
        search=search,
        platform=platform,
        status=status,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
    )
    return await service.list_recordings(params)


@router.get("/{recording_id}", response_model=RecordingItem)
async def get_recording(
    recording_id: str,
    service: RecordingService = Depends(get_recording_service),
) -> RecordingItem:
    return await service.get_recording(recording_id)


@router.get("/{recording_id}/audio")
async def stream_recording_audio(
    recording_id: str,
    request: Request,
    track: str | None = Query(default=None),
    service: RecordingService = Depends(get_recording_service),
) -> Response:
    """Stream finalized audio (or specific track) with HTTP Range support."""
    file_path, file_name, _ = await service.get_recording_file_path(
        recording_id, track=track
    )
    file_size = file_path.stat().st_size
    range_header = request.headers.get("range")

    if not range_header:
        return FileResponse(
            path=file_path,
            media_type="audio/webm",
            filename=file_name,
            headers={"Accept-Ranges": "bytes"},
        )

    start, end = parse_range_header(range_header, file_size)
    content_length = end - start + 1
    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
    }
    return StreamingResponse(
        _iter_file_range(file_path, start, end),
        status_code=206,
        media_type="audio/webm",
        headers=headers,
    )


@router.get("/{recording_id}/download")
async def download_recording(
    recording_id: str,
    track: str | None = Query(default=None),
    service: RecordingService = Depends(get_recording_service),
) -> FileResponse:
    """Download finalized WebM track as an attachment."""
    file_path, file_name, title = await service.get_recording_file_path(
        recording_id, track=track
    )
    suffix = f"_{track}" if track else ""
    download_name = _safe_download_filename(f"{title}{suffix}", file_name)
    return FileResponse(
        path=file_path,
        media_type="audio/webm",
        filename=download_name,
    )


@router.get("/{recording_id}/transcript", response_model=TranscriptResponse)
async def get_recording_transcript(
    recording_id: str,
    service: RecordingService = Depends(get_recording_service),
) -> TranscriptResponse:
    """Fetch runtime or completed transcript text (.md or .txt)."""
    return await service.get_transcript(recording_id)


@router.post("/{recording_id}/transcript", response_model=TranscriptResponse)
async def generate_recording_transcript(
    recording_id: str,
    payload: GenerateTranscriptRequest,
    service: RecordingService = Depends(get_recording_service),
) -> TranscriptResponse:
    """Generate or regenerate a .md/.txt transcript from a completed recording track."""
    return await service.generate_transcript(
        recording_id, source=payload.source, fmt=payload.format
    )


@router.get("/{recording_id}/transcript/download")
async def download_recording_transcript(
    recording_id: str,
    service: RecordingService = Depends(get_recording_service),
) -> FileResponse:
    """Download the .md or .txt transcript file."""
    file_path, file_name = await service.get_transcript_file_path(recording_id)
    media_type = "text/markdown; charset=utf-8" if file_path.suffix == ".md" else "text/plain; charset=utf-8"
    return FileResponse(path=file_path, media_type=media_type, filename=file_name)


@router.post("/{recording_id}/share/enable", response_model=RecordingItem)
async def enable_public_transcript_share(
    recording_id: str,
    service: RecordingService = Depends(get_recording_service),
) -> RecordingItem:
    return await service.enable_public_share(recording_id)


@router.post("/{recording_id}/share/revoke", response_model=RecordingItem)
async def revoke_public_transcript_share(
    recording_id: str,
    service: RecordingService = Depends(get_recording_service),
) -> RecordingItem:
    return await service.revoke_public_share(recording_id)


@router.patch("/{recording_id}", response_model=RecordingItem)
async def rename_recording(
    recording_id: str,
    payload: RenameRecordingRequest,
    service: RecordingService = Depends(get_recording_service),
) -> RecordingItem:
    return await service.rename_recording(recording_id, payload.meeting_title)


@router.delete("/{recording_id}", response_model=DeleteRecordingResponse)
async def delete_recording(
    recording_id: str,
    service: RecordingService = Depends(get_recording_service),
) -> DeleteRecordingResponse:
    return await service.delete_recording(recording_id)
