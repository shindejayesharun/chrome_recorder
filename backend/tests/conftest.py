"""Pytest fixtures for isolated backend API and service testing."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture()
def temp_settings(tmp_path: Path) -> Settings:
    """Create isolated Settings pointing to a temporary directory."""
    return Settings(
        storage_dir=tmp_path / "MeetingRecordings",
        max_chunk_bytes=1024 * 1024,
        min_free_space_bytes=1024,
        low_disk_warning_bytes=1024 * 1024,
        log_level="INFO",
    )


@pytest.fixture()
def client(temp_settings: Settings):
    """Yield a FastAPI TestClient with initialized lifespan."""
    app = create_app(temp_settings)
    with TestClient(app) as test_client:
        yield test_client
