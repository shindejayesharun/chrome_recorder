"""Filesystem safety, range parsing, and WebM integrity utilities."""

from pathlib import Path

from app.config import Settings
from app.utils.validation import ValidationError

WEBM_EBML_MAGIC = b"\x1a\x45\xdf\xa3"


def ensure_storage_directories(settings: Settings) -> None:
    """Ensure all required local storage directories exist."""
    for directory in (
        settings.storage_dir,
        settings.recordings_dir,
        settings.temp_dir,
        settings.database_dir,
        settings.logs_dir,
        settings.backups_dir,
        settings.config_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)


def safe_resolve_within(base_dir: Path, target_path: Path) -> Path:
    """Resolve target_path and confirm it stays strictly inside base_dir."""
    resolved_base = base_dir.resolve()
    resolved_target = target_path.resolve()
    if resolved_target == resolved_base or not resolved_target.is_relative_to(resolved_base):
        raise ValidationError("Path escapes permitted storage directory.")
    return resolved_target


def get_directory_size_bytes(directory: Path) -> int:
    """Calculate total size in bytes of all regular files under directory."""
    if not directory.exists():
        return 0
    total = 0
    for entry in directory.rglob("*"):
        if entry.is_file():
            try:
                total += entry.stat().st_size
            except OSError:
                continue
    return total


def has_webm_ebml_header(file_path: Path) -> bool:
    """Return True when file begins with the standard WebM/Matroska EBML header."""
    try:
        with file_path.open("rb") as handle:
            magic = handle.read(4)
        return magic == WEBM_EBML_MAGIC
    except OSError:
        return False


def parse_range_header(range_header: str, file_size: int) -> tuple[int, int]:
    """Parse HTTP Range header ('bytes=start-end') for a file of file_size bytes."""
    if file_size <= 0:
        raise ValidationError("Cannot satisfy Range request on empty file.")
    if not range_header.startswith("bytes="):
        raise ValidationError("Only 'bytes=' Range requests are supported.")

    spec = range_header[len("bytes=") :].split(",")[0].strip()
    if "-" not in spec:
        raise ValidationError("Malformed Range header.")

    start_str, end_str = spec.split("-", 1)
    try:
        if start_str == "":
            suffix_length = int(end_str)
            if suffix_length <= 0:
                raise ValidationError("Invalid suffix byte range.")
            start = max(0, file_size - suffix_length)
            end = file_size - 1
        else:
            start = int(start_str)
            end = int(end_str) if end_str != "" else file_size - 1
    except ValueError as exc:
        raise ValidationError("Non-numeric byte range.") from exc

    if start < 0 or end < start or start >= file_size:
        raise ValidationError("Requested byte range is out of bounds.")

    end = min(end, file_size - 1)
    return start, end
