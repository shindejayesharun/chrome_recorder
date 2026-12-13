"""Local runtime and post-hoc transcription service producing .md or .txt files."""

import asyncio
import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import av
import numpy as np

from app.config import Settings
from app.database.connection import DatabaseManager
from app.utils.file_utils import safe_resolve_within
from app.utils.validation import (
    validate_recording_id,
    validate_transcript_format,
    validate_transcript_source,
)

logger = logging.getLogger(__name__)

TARGET_SAMPLE_RATE = 16000
MIN_NEW_AUDIO_SECONDS = 0.4


@dataclass
class _RuntimeTranscriptSession:
    recording_id: str
    track: str
    transcript_format: str
    transcript_path: Path
    stream_path: Path
    last_sequence: int = 0
    last_processed_seconds: float = 0.0
    lock: asyncio.Lock | None = None


def _format_mm_ss(seconds: float) -> str:
    total = max(0, int(seconds))
    hrs = total // 3600
    mins = (total % 3600) // 60
    secs = total % 60
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _speaker_label(track: str) -> str:
    return {
        "interviewer": "Interviewer",
        "me": "Me",
        "combined": "Meeting Audio",
    }.get(track, "Audio")


class TranscriptService:
    """Transcribes WebM audio chunks incrementally at runtime into .md or .txt files."""

    def __init__(self, settings: Settings, db: DatabaseManager) -> None:
        self.settings = settings
        self.db = db
        self._model = None
        self._model_lock = threading.Lock()
        self._sessions: dict[str, _RuntimeTranscriptSession] = {}
        self._pending_tasks: dict[str, asyncio.Task] = {}

    def _get_model(self):
        """Lazy-load faster-whisper WhisperModel once per process."""
        if self._model is not None:
            return self._model
        with self._model_lock:
            if self._model is None:
                from faster_whisper import WhisperModel

                logger.info(
                    "Loading local faster-whisper model=%s device=%s compute=%s",
                    self.settings.whisper_model,
                    self.settings.whisper_device,
                    self.settings.whisper_compute_type,
                )
                self._model = WhisperModel(
                    self.settings.whisper_model,
                    device=self.settings.whisper_device,
                    compute_type=self.settings.whisper_compute_type,
                )
        return self._model

    def build_transcript_path(
        self, recording_id: str, created_at_iso: str, fmt: str
    ) -> Path:
        validate_recording_id(recording_id)
        ext = validate_transcript_format(fmt)
        dt = datetime.fromisoformat(created_at_iso)
        target_dir = safe_resolve_within(
            self.settings.recordings_dir,
            self.settings.recordings_dir / dt.strftime("%Y") / dt.strftime("%m"),
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        return safe_resolve_within(
            target_dir, target_dir / f"{recording_id}_transcript.{ext}"
        )

    def initialize_transcript_file(
        self,
        recording_id: str,
        meeting_title: str,
        platform: str,
        audio_mode: str,
        transcript_source: str,
        transcript_format: str,
        created_at_iso: str,
    ) -> Path:
        """Create initial .md or .txt transcript file with header metadata."""
        source = validate_transcript_source(transcript_source)
        fmt = validate_transcript_format(transcript_format)
        transcript_path = self.build_transcript_path(recording_id, created_at_iso, fmt)

        if fmt == "md":
            header = (
                f"# {meeting_title} — Live Transcript\n\n"
                f"- **Recording ID:** `{recording_id}`\n"
                f"- **Platform:** `{platform}`\n"
                f"- **Audio Mode:** `{audio_mode}`\n"
                f"- **Transcribed Source:** `{_speaker_label(source)}`\n"
                f"- **Started At:** `{created_at_iso}`\n\n"
                f"---\n\n"
                f"## Transcript\n\n"
            )
        else:
            header = (
                f"{meeting_title} - Live Transcript\n"
                f"Recording ID: {recording_id}\n"
                f"Platform: {platform}\n"
                f"Audio Mode: {audio_mode}\n"
                f"Transcribed Source: {_speaker_label(source)}\n"
                f"Started At: {created_at_iso}\n"
                f"{'-' * 60}\n\n"
            )

        transcript_path.write_text(header, encoding="utf-8")

        stream_dir = safe_resolve_within(
            self.settings.temp_dir, self.settings.temp_dir / recording_id
        )
        stream_dir.mkdir(parents=True, exist_ok=True)
        stream_path = safe_resolve_within(
            stream_dir, stream_dir / f"transcript_{source}.webm"
        )
        stream_path.write_bytes(b"")

        self._sessions[recording_id] = _RuntimeTranscriptSession(
            recording_id=recording_id,
            track=source,
            transcript_format=fmt,
            transcript_path=transcript_path,
            stream_path=stream_path,
            lock=asyncio.Lock(),
        )
        return transcript_path

    def schedule_chunk_transcription(
        self,
        recording_id: str,
        track: str,
        sequence_number: int,
        chunk_path: Path,
    ) -> None:
        """Queue incremental runtime transcription if this chunk matches the chosen source."""
        session = self._sessions.get(recording_id)
        if session is None or session.track != track:
            return
        if sequence_number <= session.last_sequence:
            return

        previous_task = self._pending_tasks.get(recording_id)

        async def _runner():
            if previous_task is not None and not previous_task.done():
                try:
                    await previous_task
                except Exception:
                    pass
            await self._process_chunk(session, sequence_number, chunk_path)

        self._pending_tasks[recording_id] = asyncio.create_task(_runner())

    async def _process_chunk(
        self,
        session: _RuntimeTranscriptSession,
        sequence_number: int,
        chunk_path: Path,
    ) -> None:
        if session.lock is None:
            session.lock = asyncio.Lock()
        async with session.lock:
            if sequence_number <= session.last_sequence or not chunk_path.exists():
                return
            try:
                chunk_bytes = chunk_path.read_bytes()
                with session.stream_path.open("ab") as handle:
                    handle.write(chunk_bytes)
                    handle.flush()
                session.last_sequence = sequence_number

                lines, next_offset = await asyncio.to_thread(
                    self._transcribe_stream_window,
                    session.stream_path,
                    session.last_processed_seconds,
                    session.track,
                    session.transcript_format,
                )
                session.last_processed_seconds = next_offset
                if lines:
                    with session.transcript_path.open("a", encoding="utf-8") as out:
                        out.write("\n".join(lines) + "\n")
                        out.flush()
            except Exception as exc:
                logger.warning(
                    "Runtime transcription warning: recording_id=%s seq=%d err=%s",
                    session.recording_id,
                    sequence_number,
                    exc,
                )

    def _decode_audio_slice(
        self, audio_path: Path, start_after_seconds: float
    ) -> tuple[np.ndarray, float]:
        """Decode WebM audio samples starting after start_after_seconds into 16kHz float32 mono."""
        samples: list[np.ndarray] = []
        max_end_seconds = start_after_seconds

        with av.open(str(audio_path)) as container:
            audio_streams = [s for s in container.streams if s.type == "audio"]
            if not audio_streams:
                return np.array([], dtype=np.float32), start_after_seconds
            stream = audio_streams[0]
            time_base = float(stream.time_base) if stream.time_base else 0.001
            resampler = av.AudioResampler(
                format="fltp", layout="mono", rate=TARGET_SAMPLE_RATE
            )

            for frame in container.decode(stream):
                pts_sec = (
                    float(frame.pts * time_base)
                    if frame.pts is not None
                    else max_end_seconds
                )
                frame_dur = (
                    float(frame.samples) / float(frame.sample_rate)
                    if frame.sample_rate
                    else 0.02
                )
                frame_end = pts_sec + frame_dur
                if frame_end <= start_after_seconds:
                    continue

                for resampled in resampler.resample(frame):
                    arr = resampled.to_ndarray()
                    if arr.ndim == 2:
                        arr = arr[0]
                    samples.append(arr.astype(np.float32, copy=False))
                max_end_seconds = max(max_end_seconds, frame_end)

            for resampled in resampler.resample(None):
                arr = resampled.to_ndarray()
                if arr.ndim == 2:
                    arr = arr[0]
                samples.append(arr.astype(np.float32, copy=False))

        if not samples:
            return np.array([], dtype=np.float32), start_after_seconds
        combined = np.concatenate(samples)
        return combined, max_end_seconds

    def _transcribe_stream_window(
        self,
        stream_path: Path,
        start_after_seconds: float,
        track: str,
        fmt: str,
    ) -> tuple[list[str], float]:
        """Decode newly arrived audio window and transcribe via faster-whisper."""
        audio_arr, next_offset = self._decode_audio_slice(
            stream_path, start_after_seconds
        )
        duration_sec = len(audio_arr) / float(TARGET_SAMPLE_RATE)
        if duration_sec < MIN_NEW_AUDIO_SECONDS:
            return [], start_after_seconds

        model = self._get_model()
        segments, _ = model.transcribe(
            audio_arr,
            vad_filter=True,
            beam_size=1,
        )
        label = _speaker_label(track)
        lines: list[str] = []
        for seg in segments:
            text = seg.text.strip()
            if not text:
                continue
            abs_start = start_after_seconds + seg.start
            abs_end = start_after_seconds + seg.end
            ts = f"{_format_mm_ss(abs_start)} - {_format_mm_ss(abs_end)}"
            if fmt == "md":
                lines.append(f"- **[{ts}] {label}:** {text}")
            else:
                lines.append(f"[{ts}] {label}: {text}")

        return lines, next_offset

    async def finalize_runtime_transcript(self, recording_id: str) -> str:
        """Wait for pending runtime transcription tasks and update SQLite status."""
        task = self._pending_tasks.pop(recording_id, None)
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(task, timeout=15.0)
            except Exception as exc:
                logger.warning(
                    "Pending transcript task timed out/errored for %s: %s",
                    recording_id,
                    exc,
                )

        session = self._sessions.pop(recording_id, None)
        if session is None:
            return "disabled"

        status = "completed" if session.transcript_path.exists() else "error"
        async with self.db.connection() as conn:
            await conn.execute(
                "UPDATE recordings SET transcript_status = ? WHERE id = ?;",
                (status, recording_id),
            )
            await conn.commit()
        return status

    async def generate_transcript_from_file(
        self,
        recording_id: str,
        meeting_title: str,
        platform: str,
        audio_mode: str,
        created_at_iso: str,
        audio_file_path: Path,
        source_track: str,
        fmt: str,
    ) -> Path:
        """Transcribe a finalized audio file into a .md or .txt file."""
        clean_fmt = validate_transcript_format(fmt)
        clean_source = validate_transcript_source(source_track)
        transcript_path = self.build_transcript_path(
            recording_id, created_at_iso, clean_fmt
        )

        lines, _ = await asyncio.to_thread(
            self._transcribe_stream_window,
            audio_file_path,
            0.0,
            clean_source,
            clean_fmt,
        )

        if clean_fmt == "md":
            header = (
                f"# {meeting_title} — Transcript\n\n"
                f"- **Recording ID:** `{recording_id}`\n"
                f"- **Platform:** `{platform}`\n"
                f"- **Audio Mode:** `{audio_mode}`\n"
                f"- **Transcribed Source:** `{_speaker_label(clean_source)}`\n"
                f"- **Recorded At:** `{created_at_iso}`\n\n"
                f"---\n\n"
                f"## Transcript\n\n"
            )
        else:
            header = (
                f"{meeting_title} - Transcript\n"
                f"Recording ID: {recording_id}\n"
                f"Platform: {platform}\n"
                f"Audio Mode: {audio_mode}\n"
                f"Transcribed Source: {_speaker_label(clean_source)}\n"
                f"Recorded At: {created_at_iso}\n"
                f"{'-' * 60}\n\n"
            )

        body = "\n".join(lines) + ("\n" if lines else "(No speech detected)\n")
        transcript_path.write_text(header + body, encoding="utf-8")

        async with self.db.connection() as conn:
            await conn.execute(
                """
                UPDATE recordings
                SET transcript_enabled = 1,
                    transcript_source = ?,
                    transcript_format = ?,
                    transcript_path = ?,
                    transcript_status = 'completed'
                WHERE id = ?;
                """,
                (clean_source, clean_fmt, str(transcript_path), recording_id),
            )
            await conn.commit()

        return transcript_path
