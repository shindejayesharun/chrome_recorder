"""Application configuration loaded from environment variables or .env."""

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def default_storage_directory() -> Path:
    """Return D:\\MeetingRecordings if D:\\ exists on Windows, else ~/MeetingRecordings."""
    d_drive = Path("D:/")
    if d_drive.exists():
        return Path("D:/MeetingRecordings")
    return Path.home() / "MeetingRecordings"


class Settings(BaseSettings):
    """Runtime settings for the local FastAPI backend."""

    model_config = SettingsConfigDict(
        env_prefix="LOCALMEETRECORDER_",
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "LocalMeetRecorder Backend"
    app_version: str = "1.0.0"

    host: str = "127.0.0.1"
    port: int = 8000
    public_share_port: int = 8010

    storage_dir: Path = default_storage_directory()

    max_chunk_bytes: int = 25 * 1024 * 1024  # 25 MB
    min_free_space_bytes: int = 200 * 1024 * 1024  # 200 MB
    low_disk_warning_bytes: int = 2 * 1024 * 1024 * 1024  # 2 GB
    log_level: str = "INFO"
    whisper_model: str = "small.en"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_language: str = "en"
    whisper_initial_prompt: str = (
        "Technical software engineering interview in Indian English. "
        "Common terms: Python, list, tuple, dictionary, set, Django, FastAPI, Flask, "
        "SQL, PostgreSQL, SQLite, GenAI, LLM, RAG, LangChain, React, Docker, Kubernetes, "
        "REST API, async, microservices, architecture, experience, projects."
    )

    allowed_origins: list[str] = [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ]
    allowed_origin_regex: str = r"^chrome-extension://[a-p]{32}$"

    @field_validator("host")
    @classmethod
    def ensure_loopback_host(cls, value: str) -> str:
        """Enforce Section 13 requirement: never bind FastAPI on 0.0.0.0 or public hosts."""
        allowed_hosts = {"127.0.0.1", "localhost", "::1"}
        if value not in allowed_hosts:
            raise ValueError(
                f"Host '{value}' is not permitted; backend must listen only on loopback ({', '.join(sorted(allowed_hosts))})."
            )
        return value

    @property
    def recordings_dir(self) -> Path:
        return self.storage_dir / "recordings"

    @property
    def temp_dir(self) -> Path:
        return self.storage_dir / "temp"

    @property
    def database_dir(self) -> Path:
        return self.storage_dir / "database"

    @property
    def logs_dir(self) -> Path:
        return self.storage_dir / "logs"

    @property
    def backups_dir(self) -> Path:
        return self.storage_dir / "backups"

    @property
    def config_dir(self) -> Path:
        return self.storage_dir / "config"

    @property
    def db_path(self) -> Path:
        return self.database_dir / "recordings.db"

    @property
    def log_file_path(self) -> Path:
        return self.logs_dir / "application.log"


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
