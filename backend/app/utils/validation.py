"""Validation and security helper utilities."""

import hashlib
import re
import secrets

RECORDING_ID_PATTERN = re.compile(r"^rec_[a-zA-Z0-9_-]{3,64}$")
ALLOWED_PLATFORMS = {"google_meet", "microsoft_teams", "zoom_web", "other"}
ALLOWED_AUDIO_FORMATS = {"webm"}
ALLOWED_AUDIO_MODES = {"combined", "both", "interviewer_only", "me_only"}
ALLOWED_TRACK_TYPES = {"combined", "interviewer", "me"}
ALLOWED_TRANSCRIPT_SOURCES = {"interviewer", "combined", "me", "none"}
ALLOWED_TRANSCRIPT_FORMATS = {"md", "txt"}


class ValidationError(ValueError):
    """Domain validation error converted to HTTP 400."""


def validate_recording_id(recording_id: str) -> str:
    """Validate recording ID format to prevent path traversal or injection."""
    if not recording_id or not RECORDING_ID_PATTERN.match(recording_id):
        raise ValidationError(
            "Invalid recording_id format. Expected 'rec_<alphanumeric/underscore/hyphen>'."
        )
    return recording_id


def normalize_platform(platform: str) -> str:
    """Normalize and validate meeting platform identifier."""
    cleaned = (platform or "other").strip().lower().replace(" ", "_")
    aliases = {
        "google_meet": "google_meet",
        "meet": "google_meet",
        "teams": "microsoft_teams",
        "microsoft_teams": "microsoft_teams",
        "ms_teams": "microsoft_teams",
        "zoom": "zoom_web",
        "zoom_web": "zoom_web",
        "other": "other",
    }
    normalized = aliases.get(cleaned)
    if normalized is None:
        raise ValidationError(
            f"Unsupported platform '{platform}'. Supported: {', '.join(sorted(ALLOWED_PLATFORMS))}."
        )
    return normalized


def validate_audio_format(audio_format: str) -> str:
    """Validate requested audio container format."""
    cleaned = (audio_format or "").strip().lower()
    if cleaned not in ALLOWED_AUDIO_FORMATS:
        raise ValidationError(
            f"Unsupported audio_format '{audio_format}'. Supported: {', '.join(sorted(ALLOWED_AUDIO_FORMATS))}."
        )
    return cleaned


def validate_audio_mode(audio_mode: str) -> str:
    """Validate requested audio mixing/track mode."""
    cleaned = (audio_mode or "").strip().lower()
    if cleaned not in ALLOWED_AUDIO_MODES:
        raise ValidationError(
            f"Unsupported audio_mode '{audio_mode}'. Supported: {', '.join(sorted(ALLOWED_AUDIO_MODES))}."
        )
    return cleaned


def validate_track_type(track: str) -> str:
    """Validate audio track identifier."""
    cleaned = (track or "combined").strip().lower()
    if cleaned not in ALLOWED_TRACK_TYPES:
        raise ValidationError(
            f"Unsupported track '{track}'. Supported: {', '.join(sorted(ALLOWED_TRACK_TYPES))}."
        )
    return cleaned


def validate_transcript_source(source: str) -> str:
    """Validate runtime transcription source track."""
    cleaned = (source or "interviewer").strip().lower()
    if cleaned not in ALLOWED_TRANSCRIPT_SOURCES:
        raise ValidationError(
            f"Unsupported transcript_source '{source}'. Supported: {', '.join(sorted(ALLOWED_TRANSCRIPT_SOURCES))}."
        )
    return cleaned


def validate_transcript_format(fmt: str) -> str:
    """Validate transcript output file format (.md or .txt)."""
    cleaned = (fmt or "md").strip().lower().lstrip(".")
    if cleaned not in ALLOWED_TRANSCRIPT_FORMATS:
        raise ValidationError(
            f"Unsupported transcript_format '{fmt}'. Supported: {', '.join(sorted(ALLOWED_TRANSCRIPT_FORMATS))}."
        )
    return cleaned


def sanitize_meeting_title(title: str) -> str:
    """Trim and sanitize meeting title, rejecting empty or excessively long titles."""
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", (title or "")).strip()
    if not cleaned:
        raise ValidationError("meeting_title cannot be empty.")
    if len(cleaned) > 200:
        raise ValidationError("meeting_title cannot exceed 200 characters.")
    return cleaned


def generate_recording_token() -> str:
    """Generate a high-entropy session token for authenticating chunk/control requests."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Return SHA-256 hex digest of a session token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_token(provided_token: str | None, expected_hash: str | None) -> bool:
    """Constant-time check verifying provided session token against stored SHA-256 hash."""
    if not provided_token or not expected_hash:
        return False
    return secrets.compare_digest(hash_token(provided_token), expected_hash)
