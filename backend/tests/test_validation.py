"""Unit tests for validation, configuration, and security utilities."""

import pytest

from app.config import Settings
from app.services.gdrive_service import extract_folder_id
from app.utils.file_utils import parse_range_header, safe_resolve_within
from app.utils.validation import (
    ValidationError,
    normalize_platform,
    sanitize_meeting_title,
    validate_recording_id,
)


def test_settings_rejects_non_loopback_host(tmp_path):
    with pytest.raises(ValueError):
        Settings(host="0.0.0.0", storage_dir=tmp_path)


def test_validate_recording_id_blocks_traversal():
    assert validate_recording_id("rec_20261211_001") == "rec_20261211_001"
    for bad in ["../etc/passwd", "rec_1/../../x", "bad_id", "rec_", ""]:
        with pytest.raises(ValidationError):
            validate_recording_id(bad)


def test_safe_resolve_within_blocks_escape(tmp_path):
    base = tmp_path / "recordings"
    base.mkdir()
    inside = safe_resolve_within(base, base / "2026" / "12" / "rec_1.webm")
    assert inside.is_relative_to(base.resolve())

    with pytest.raises(ValidationError):
        safe_resolve_within(base, base / ".." / "secret.txt")


def test_normalize_platform_aliases():
    assert normalize_platform("Google Meet") == "google_meet"
    assert normalize_platform("teams") == "microsoft_teams"
    assert normalize_platform("zoom_web") == "zoom_web"
    with pytest.raises(ValidationError):
        normalize_platform("unknown_app")


def test_sanitize_meeting_title():
    assert sanitize_meeting_title("  Python\tLead\nInterview  ") == "Python Lead Interview"
    with pytest.raises(ValidationError):
        sanitize_meeting_title("   ")


def test_parse_range_header():
    assert parse_range_header("bytes=0-99", 500) == (0, 99)
    assert parse_range_header("bytes=100-", 500) == (100, 499)
    assert parse_range_header("bytes=-50", 500) == (450, 499)
    with pytest.raises(ValidationError):
        parse_range_header("bytes=600-700", 500)


def test_extract_google_drive_folder_id():
    assert (
        extract_folder_id("https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrSt")
        == "1AbCdEfGhIjKlMnOpQrSt"
    )
    assert (
        extract_folder_id("https://drive.google.com/drive/u/0/folders/1AbCdEfGhIjKlMnOpQrSt?usp=sharing")
        == "1AbCdEfGhIjKlMnOpQrSt"
    )
    assert extract_folder_id("1AbCdEfGhIjKlMnOpQrSt") == "1AbCdEfGhIjKlMnOpQrSt"
    with pytest.raises(ValidationError):
        extract_folder_id("https://example.com/not-a-folder")
