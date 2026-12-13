"""Local runtime and post-hoc transcription service with Indian-English accuracy & Drive sync."""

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
from app.services.gdrive_service import GoogleDriveService
from app.utils.file_utils import safe_resolve_within
from app.utils.validation import (
    validate_recording_id,
    validate_transcript_format,
    validate_transcript_source,
)

logger = logging.getLogger(__name__)

TARGET_SAMPLE_RATE = 16000
MIN_LIVE_WINDOW_SECONDS = 1.5
HOLD_EDGE_MARGIN_SECONDS = 1.2
MAX_HOLD_WINDOW_SECONDS = 18.0


@dataclass
class _RuntimeTranscriptSession:
    recording_id: str
    track: str
    transcript_format: str
    transcript_path: Path
    stream_path: Path
    gdrive_file_id: str | None = None
    desktop_mirror_name: str | None = None
    last_sequence: int = 0
    committed_seconds: float = 0.0
    context_tail: str = ""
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
    """Transcribes WebM audio chunks incrementally in Indian English and syncs to Google Drive."""

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        gdrive: GoogleDriveService | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.gdrive = gdrive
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
        gdrive_file_id: str | None = None,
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
            gdrive_file_id=gdrive_file_id,
            lock=asyncio.Lock(),
        )
        return transcript_path

    def attach_gdrive_file(self, recording_id: str, gdrive_file_id: str) -> None:
        session = self._sessions.get(recording_id)
        if session is not None:
            session.gdrive_file_id = gdrive_file_id

    def attach_desktop_mirror(self, recording_id: str, display_name: str) -> None:
        session = self._sessions.get(recording_id)
        if session is not None:
            session.desktop_mirror_name = display_name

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

                lines, next_committed, next_tail = await asyncio.to_thread(
                    self._transcribe_stream_window,
                    session.stream_path,
                    session.committed_seconds,
                    session.track,
                    session.transcript_format,
                    session.context_tail,
                    False,
                )
                session.committed_seconds = next_committed
                session.context_tail = next_tail
                if lines:
                    with session.transcript_path.open("a", encoding="utf-8") as out:
                        out.write("\n".join(lines) + "\n")
                        out.flush()
                    await self._sync_external_mirrors(session)
            except Exception as exc:
                logger.warning(
                    "Runtime transcription warning: recording_id=%s seq=%d err=%s",
                    session.recording_id,
                    sequence_number,
                    exc,
                )

    async def _sync_external_mirrors(
        self, session: _RuntimeTranscriptSession
    ) -> None:
        if self.gdrive is None:
            return
        if session.desktop_mirror_name:
            try:
                await asyncio.to_thread(
                    self.gdrive.mirror_transcript_to_desktop_folder,
                    session.transcript_path,
                    session.desktop_mirror_name,
                )
            except Exception as d_exc:
                logger.warning(
                    "Drive Desktop folder mirror warning: recording_id=%s err=%s",
                    session.recording_id,
                    d_exc,
                )
        if session.gdrive_file_id:
            try:
                await asyncio.to_thread(
                    self.gdrive.update_transcript_file,
                    session.gdrive_file_id,
                    session.transcript_path,
                )
            except Exception as g_exc:
                logger.warning(
                    "Live Google Drive sync warning: recording_id=%s err=%s",
                    session.recording_id,
                    g_exc,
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
        committed_seconds: float,
        track: str,
        fmt: str,
        context_tail: str = "",
        final_flush: bool = False,
    ) -> tuple[list[str], float, str]:
        """Decode uncommitted audio window and transcribe with Indian-English optimization."""
        audio_arr, total_end_seconds = self._decode_audio_slice(
            stream_path, committed_seconds
        )
        duration_sec = len(audio_arr) / float(TARGET_SAMPLE_RATE)
        min_req = 0.4 if final_flush else MIN_LIVE_WINDOW_SECONDS
        if duration_sec < min_req:
            return [], committed_seconds, context_tail

        prompt = self.settings.whisper_initial_prompt
        if context_tail:
            prompt = f"{prompt} {context_tail}".strip()

        model = self._get_model()
        segments, _ = model.transcribe(
            audio_arr,
            language=self.settings.whisper_language,
            beam_size=3,
            condition_on_previous_text=True,
            initial_prompt=prompt,
            vad_filter=True,
            vad_parameters={
                "threshold": 0.35,
                "min_speech_duration_ms": 150,
                "min_silence_duration_ms": 350,
                "speech_pad_ms": 300,
            },
        )
        raw_segments = list(segments)
        label = _speaker_label(track)
        lines: list[str] = []
        new_committed = committed_seconds
        new_tail = context_tail

        force_all = final_flush or (
            total_end_seconds - committed_seconds >= MAX_HOLD_WINDOW_SECONDS
        )
        cutoff_edge = total_end_seconds - HOLD_EDGE_MARGIN_SECONDS

        for seg in raw_segments:
            text = seg.text.strip()
            if not text:
                continue
            abs_start = committed_seconds + seg.start
            abs_end = committed_seconds + seg.end
            if not force_all and abs_end > cutoff_edge:
                # Hold trailing edge segment until next chunk completes the word/phrase
                break

            ts = f"{_format_mm_ss(abs_start)} - {_format_mm_ss(abs_end)}"
            if fmt == "md":
                lines.append(f"- **[{ts}] {label}:** {text}")
            else:
                lines.append(f"[{ts}] {label}: {text}")

            new_committed = max(new_committed, abs_end)
            new_tail = f"{new_tail} {text}".strip()[-180:]

        # If window had only silence/noise according to VAD, advance committed cursor safely
        if not raw_segments and (
            final_flush or duration_sec > MAX_HOLD_WINDOW_SECONDS / 2
        ):
            safe_advance = (
                total_end_seconds
                if final_flush
                else max(committed_seconds, total_end_seconds - HOLD_EDGE_MARGIN_SECONDS)
            )
            new_committed = safe_advance

        return lines, new_committed, new_tail

    async def finalize_runtime_transcript(self, recording_id: str) -> str:
        """Wait for pending chunk tasks, flush any remaining trailing audio, and sync Drive."""
        task = self._pending_tasks.pop(recording_id, None)
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(task, timeout=20.0)
            except Exception as exc:
                logger.warning(
                    "Pending transcript task timed out/errored for %s: %s",
                    recording_id,
                    exc,
                )

        session = self._sessions.pop(recording_id, None)
        if session is None:
            return "disabled"

        try:
            if session.stream_path.exists() and session.stream_path.stat().st_size > 0:
                lines, next_committed, _ = await asyncio.to_thread(
                    self._transcribe_stream_window,
                    session.stream_path,
                    session.committed_seconds,
                    session.track,
                    session.transcript_format,
                    session.context_tail,
                    True,
                )
                session.committed_seconds = next_committed
                if lines:
                    with session.transcript_path.open("a", encoding="utf-8") as out:
                        out.write("\n".join(lines) + "\n")
                        out.flush()
        except Exception as exc:
            logger.warning(
                "Final transcript flush warning for %s: %s", recording_id, exc
            )

        await self._sync_external_mirrors(session)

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

        lines, _, _ = await asyncio.to_thread(
            self._transcribe_stream_window,
            audio_file_path,
            0.0,
            clean_source,
            clean_fmt,
            "",
            True,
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
            cursor = await conn.execute(
                "SELECT gdrive_file_id FROM recordings WHERE id = ?;", (recording_id,)
            )
            row = await cursor.fetchone()
            gdrive_file_id = row["gdrive_file_id"] if row else None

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

        if gdrive_file_id and self.gdrive is not None:
            try:
                await asyncio.to_thread(
                    self.gdrive.update_transcript_file, gdrive_file_id, transcript_path
                )
            except Exception as g_exc:
                logger.warning("Drive update failed after regenerate: %s", g_exc)

        return transcript_path

    async def extract_latest_interviewer_text(
        self,
        recording_id: str,
        audio_mode: str,
        since_seconds: float = 0.0,
    ) -> dict:
        """Extract the interviewer's most recent spoken utterance from the active session."""
        # 1. Flush pending chunk task if one is currently running
        task = self._pending_tasks.get(recording_id)
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=6.0)
            except Exception:
                pass

        session = self._sessions.get(recording_id)

        # Case A: Active runtime transcript is already tracking 'interviewer'
        if session is not None and session.track == "interviewer" and session.stream_path.exists():
            start_from = max(0.0, since_seconds)
            result = await asyncio.to_thread(
                self._transcribe_recent_utterances,
                session.stream_path,
                start_from,
            )
            if result["text"]:
                return {
                    "recording_id": recording_id,
                    "source": "interviewer",
                    **result,
                }
            # Fallback to reading last committed interviewer line from transcript file
            tail_text, tail_ts = self._read_last_transcript_line(session.transcript_path)
            return {
                "recording_id": recording_id,
                "source": "interviewer",
                "text": tail_text,
                "timestamp_range": tail_ts,
                "audio_end_seconds": max(session.committed_seconds, start_from),
            }

        # Case B: 'both' or 'interviewer_only' has interviewer chunks on disk even if transcript_source != 'interviewer'
        interviewer_dir = self.settings.temp_dir / recording_id / "interviewer"
        if interviewer_dir.exists():
            chunk_files = sorted(interviewer_dir.glob("chunk_*.webm"))
            if chunk_files:
                probe_path = self.settings.temp_dir / recording_id / "_latest_interviewer_probe.webm"
                # Always keep chunk 1 (WebM EBML header) + last 4 chunks (~20s)
                selected = [chunk_files[0]]
                if len(chunk_files) > 1:
                    selected.extend(chunk_files[-4:] if len(chunk_files) > 4 else chunk_files[1:])
                # Deduplicate while preserving order
                seen = set()
                ordered = []
                for cf in selected:
                    if cf not in seen:
                        seen.add(cf)
                        ordered.append(cf)
                with probe_path.open("wb") as out:
                    for cf in ordered:
                        out.write(cf.read_bytes())

                result = await asyncio.to_thread(
                    self._transcribe_recent_utterances,
                    probe_path,
                    max(0.0, since_seconds),
                )
                probe_path.unlink(missing_ok=True)
                return {
                    "recording_id": recording_id,
                    "source": "interviewer",
                    **result,
                }

        # Case C: Only combined track exists (or completed recording transcript)
        if session is not None and session.stream_path.exists():
            result = await asyncio.to_thread(
                self._transcribe_recent_utterances,
                session.stream_path,
                max(0.0, since_seconds),
            )
            if result["text"]:
                return {
                    "recording_id": recording_id,
                    "source": session.track,
                    **result,
                }
            tail_text, tail_ts = self._read_last_transcript_line(session.transcript_path)
            return {
                "recording_id": recording_id,
                "source": session.track,
                "text": tail_text,
                "timestamp_range": tail_ts,
                "audio_end_seconds": session.committed_seconds,
            }

        return {
            "recording_id": recording_id,
            "source": "interviewer" if audio_mode in ("both", "interviewer_only") else "combined",
            "text": "",
            "timestamp_range": None,
            "audio_end_seconds": since_seconds,
        }

    def _transcribe_recent_utterances(
        self, audio_path: Path, since_seconds: float
    ) -> dict:
        """Decode audio after since_seconds (or last 20s) and return latest spoken text."""
        if not audio_path.exists() or audio_path.stat().st_size == 0:
            return {"text": "", "timestamp_range": None, "audio_end_seconds": since_seconds}

        audio_arr, total_end = self._decode_audio_slice(audio_path, since_seconds)
        if len(audio_arr) / float(TARGET_SAMPLE_RATE) < 0.4:
            return {"text": "", "timestamp_range": None, "audio_end_seconds": total_end}

        # Limit to at most last 25 seconds for fast interactive response
        max_samples = 25 * TARGET_SAMPLE_RATE
        offset_base = since_seconds
        if len(audio_arr) > max_samples:
            trimmed = len(audio_arr) - max_samples
            audio_arr = audio_arr[-max_samples:]
            offset_base = max(since_seconds, total_end - 25.0)

        model = self._get_model()
        segments, _ = model.transcribe(
            audio_arr,
            language=self.settings.whisper_language,
            beam_size=3,
            condition_on_previous_text=True,
            initial_prompt=self.settings.whisper_initial_prompt,
            vad_filter=True,
            vad_parameters={
                "threshold": 0.35,
                "min_speech_duration_ms": 150,
                "min_silence_duration_ms": 350,
                "speech_pad_ms": 300,
            },
        )
        items = [s for s in segments if s.text.strip()]
        if not items:
            return {"text": "", "timestamp_range": None, "audio_end_seconds": total_end}

        # Return all newly spoken text since since_seconds (or last 2 segments if full buffer)
        chosen = items if since_seconds > 0 else items[-2:]
        text = " ".join(s.text.strip() for s in chosen).strip()
        ts_start = offset_base + chosen[0].start
        ts_end = offset_base + chosen[-1].end
        return {
            "text": text,
            "timestamp_range": f"{_format_mm_ss(ts_start)} - {_format_mm_ss(ts_end)}",
            "audio_end_seconds": total_end,
        }

    @staticmethod
    def _read_last_transcript_line(transcript_path: Path) -> tuple[str, str | None]:
        if not transcript_path.exists():
            return "", None
        lines = [
            ln.strip()
            for ln in transcript_path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("#") and not ln.startswith("- **Recording") and not ln.startswith("- **Platform") and not ln.startswith("- **Audio") and not ln.startswith("- **Transcribed") and not ln.startswith("- **Started") and ln.strip() != "---"
        ]
        for ln in reversed(lines):
            if "**[" in ln and ":**" in ln:
                # Format: - **[00:12 - 00:18] Interviewer:** text
                ts_part = ln.split("**[", 1)[1].split("]", 1)[0]
                text_part = ln.split(":**", 1)[1].strip()
                return text_part, ts_part
            if ln.startswith("[") and "]:" in ln:
                ts_part = ln[1:].split("]", 1)[0]
                text_part = ln.split(":", 2)[-1].strip()
                return text_part, ts_part
            if ln.startswith("[") and "] " in ln and ":" in ln:
                # Format: [00:12 - 00:18] Interviewer: text
                ts_part = ln[1:].split("]", 1)[0]
                text_part = ln.split("]", 1)[1].split(":", 1)[1].strip()
                return text_part, ts_part
        return "", None
