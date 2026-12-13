"""Google Drive OAuth setup, folder configuration, and live transcript sync service."""

import json
import logging
import os
import re
import threading
from pathlib import Path

from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from app.config import Settings
from app.utils.validation import ValidationError

logger = logging.getLogger(__name__)

DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]
FOLDER_URL_RE = re.compile(r"/folders/([a-zA-Z0-9_-]{10,})")
FOLDER_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{10,}$")


def extract_folder_id(folder_id_or_url: str) -> str:
    """Extract a Google Drive folder ID from a URL or raw ID string."""
    raw = (folder_id_or_url or "").strip()
    if not raw:
        raise ValidationError("Google Drive folder ID or URL cannot be empty.")
    match = FOLDER_URL_RE.search(raw)
    if match:
        return match.group(1)
    if FOLDER_ID_RE.match(raw):
        return raw
    raise ValidationError(
        "Invalid Google Drive folder URL or ID. Paste a URL like https://drive.google.com/drive/folders/<ID>."
    )


class GoogleDriveService:
    """Manages one-time Google Drive OAuth, target folder, and live transcript file sync."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._io_lock = threading.Lock()

    @property
    def config_path(self) -> Path:
        return self.settings.config_dir / "gdrive_config.json"

    @property
    def token_path(self) -> Path:
        return self.settings.config_dir / "gdrive_token.json"

    def _load_config(self) -> dict:
        if not self.config_path.exists():
            return {}
        try:
            return json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_config(self, data: dict) -> None:
        self.settings.config_dir.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(data, indent=2), encoding="utf-8"
        )

    def _load_credentials(self) -> Credentials | None:
        if not self.token_path.exists():
            return None
        try:
            creds = Credentials.from_authorized_user_file(
                str(self.token_path), DRIVE_SCOPES
            )
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(GoogleAuthRequest())
                self.token_path.write_text(creds.to_json(), encoding="utf-8")
            return creds if creds and creds.valid else None
        except Exception as exc:
            logger.warning("Unable to load/refresh Google Drive credentials: %s", exc)
            return None

    def _build_client(self):
        creds = self._load_credentials()
        if creds is None:
            raise ValidationError(
                "Google Drive is not connected. Complete one-time sign-in in the Dashboard."
            )
        return build("drive", "v3", credentials=creds, cache_discovery=False)

    @staticmethod
    def detect_drive_desktop_root() -> str | None:
        for candidate in (Path("G:/My Drive"), Path("D:/My Drive")):
            if candidate.exists() and candidate.is_dir():
                return str(candidate)
        return None

    def get_status(self) -> dict:
        cfg = self._load_config()
        creds = self._load_credentials()
        has_client = bool(cfg.get("client_id") and cfg.get("client_secret"))
        connected = creds is not None
        folder_id = cfg.get("folder_id")
        desktop_folder = cfg.get("desktop_folder_path")
        desktop_ready = bool(desktop_folder and Path(desktop_folder).exists())
        oauth_ready = bool(connected and folder_id)
        sync_mode = cfg.get("sync_mode") or ("oauth_api" if oauth_ready else "desktop_folder")
        return {
            "sync_mode": sync_mode,
            "desktop_folder_path": desktop_folder,
            "shared_folder_url": cfg.get("shared_folder_url"),
            "detected_drive_desktop_root": self.detect_drive_desktop_root(),
            "credentials_configured": has_client,
            "connected": connected,
            "ready_for_sync": desktop_ready or oauth_ready,
            "user_email": cfg.get("user_email"),
            "folder_id": folder_id,
            "folder_name": (
                Path(desktop_folder).name
                if desktop_ready and sync_mode == "desktop_folder"
                else cfg.get("folder_name")
            ),
            "folder_url": cfg.get("shared_folder_url") or cfg.get("folder_url"),
        }

    def configure_desktop_folder(
        self, folder_path: str, shared_folder_url: str | None = None
    ) -> dict:
        """Configure one-time Google Drive Desktop synced local folder (no Cloud Console required)."""
        cleaned = (folder_path or "").strip()
        if not cleaned:
            raise ValidationError("Synced folder path cannot be empty.")
        target = Path(cleaned).expanduser()
        try:
            target.mkdir(parents=True, exist_ok=True)
            probe = target / ".lmr_write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError as exc:
            raise ValidationError(
                f"Cannot write to folder '{target}': {exc}"
            ) from exc

        cleaned_url = (shared_folder_url or "").strip() or None
        if cleaned_url and not (
            cleaned_url.startswith("https://") or cleaned_url.startswith("http://")
        ):
            raise ValidationError("Shared folder URL must start with https:// or http://.")

        cfg = self._load_config()
        cfg["sync_mode"] = "desktop_folder"
        cfg["desktop_folder_path"] = str(target)
        if cleaned_url is not None:
            cfg["shared_folder_url"] = cleaned_url
        else:
            cfg.pop("shared_folder_url", None)
        self._save_config(cfg)
        return self.get_status()

    def clear_desktop_folder(self) -> dict:
        cfg = self._load_config()
        cfg.pop("desktop_folder_path", None)
        cfg.pop("shared_folder_url", None)
        if cfg.get("sync_mode") == "desktop_folder":
            cfg.pop("sync_mode", None)
        self._save_config(cfg)
        return self.get_status()

    def mirror_transcript_to_desktop_folder(
        self, local_path: Path, display_name: str
    ) -> Path | None:
        """Write/update transcript inside Google Drive Desktop synced folder for live auto-sync."""
        cfg = self._load_config()
        desktop_folder = cfg.get("desktop_folder_path")
        if not desktop_folder or not local_path.exists():
            return None
        folder = Path(desktop_folder)
        folder.mkdir(parents=True, exist_ok=True)
        safe_name = re.sub(r'[<>:"/\\|?*]+', "_", display_name).strip() or local_path.name
        dest = folder / safe_name
        part = folder / f".{safe_name}.part"
        data = local_path.read_bytes()
        with self._io_lock:
            part.write_bytes(data)
            os.replace(part, dest)
        return dest

    def save_oauth_client(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        raw_credentials_json: str | None = None,
    ) -> dict:
        """Save Google OAuth Desktop App client credentials locally."""
        if raw_credentials_json:
            try:
                parsed = json.loads(raw_credentials_json)
            except json.JSONDecodeError as exc:
                raise ValidationError("Invalid JSON in credentials payload.") from exc
            section = parsed.get("installed") or parsed.get("web") or parsed
            client_id = (section.get("client_id") or "").strip()
            client_secret = (section.get("client_secret") or "").strip()

        cid = (client_id or "").strip()
        csec = (client_secret or "").strip()
        if not cid or not csec:
            raise ValidationError("Both client_id and client_secret are required.")

        cfg = self._load_config()
        cfg["client_id"] = cid
        cfg["client_secret"] = csec
        self._save_config(cfg)
        return self.get_status()

    def connect_interactive(self) -> dict:
        """Launch local OAuth browser flow once and store refresh token + user email."""
        cfg = self._load_config()
        cid = cfg.get("client_id")
        csec = cfg.get("client_secret")
        if not cid or not csec:
            raise ValidationError(
                "Save your Google OAuth Client ID and Secret before connecting."
            )

        client_config = {
            "installed": {
                "client_id": cid,
                "client_secret": csec,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": ["http://127.0.0.1", "http://localhost"],
            }
        }
        flow = InstalledAppFlow.from_client_config(client_config, DRIVE_SCOPES)
        creds = flow.run_local_server(
            host="127.0.0.1",
            port=0,
            open_browser=True,
            authorization_prompt_message="",
            success_message="LocalMeetRecorder connected to Google Drive! You may close this tab.",
        )
        self.settings.config_dir.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(creds.to_json(), encoding="utf-8")

        drive = build("drive", "v3", credentials=creds, cache_discovery=False)
        about = drive.about().get(fields="user(emailAddress)").execute()
        cfg["user_email"] = about.get("user", {}).get("emailAddress")
        self._save_config(cfg)
        return self.get_status()

    def disconnect(self) -> dict:
        if self.token_path.exists():
            self.token_path.unlink(missing_ok=True)
        cfg = self._load_config()
        cfg.pop("user_email", None)
        self._save_config(cfg)
        return self.get_status()

    def list_folders(self) -> list[dict]:
        drive = self._build_client()
        res = (
            drive.files()
            .list(
                q="mimeType='application/vnd.google-apps.folder' and trashed=false",
                spaces="drive",
                fields="files(id, name, webViewLink)",
                orderBy="modifiedTime desc",
                pageSize=50,
            )
            .execute()
        )
        return [
            {
                "id": f["id"],
                "name": f.get("name", "Folder"),
                "url": f.get("webViewLink")
                or f"https://drive.google.com/drive/folders/{f['id']}",
            }
            for f in res.get("files", [])
        ]

    def create_and_select_folder(self, folder_name: str) -> dict:
        name = (folder_name or "").strip()
        if not name:
            raise ValidationError("Folder name cannot be empty.")
        drive = self._build_client()
        created = (
            drive.files()
            .create(
                body={
                    "name": name,
                    "mimeType": "application/vnd.google-apps.folder",
                },
                fields="id, name, webViewLink",
            )
            .execute()
        )
        cfg = self._load_config()
        cfg["folder_id"] = created["id"]
        cfg["folder_name"] = created.get("name", name)
        cfg["folder_url"] = (
            created.get("webViewLink")
            or f"https://drive.google.com/drive/folders/{created['id']}"
        )
        self._save_config(cfg)
        return self.get_status()

    def select_folder(self, folder_id_or_url: str) -> dict:
        folder_id = extract_folder_id(folder_id_or_url)
        drive = self._build_client()
        try:
            meta = (
                drive.files()
                .get(fileId=folder_id, fields="id, name, mimeType, webViewLink")
                .execute()
            )
        except Exception as exc:
            raise ValidationError(
                f"Cannot access Google Drive folder '{folder_id}': {exc}"
            ) from exc

        if meta.get("mimeType") != "application/vnd.google-apps.folder":
            raise ValidationError("Selected Google Drive item is not a folder.")

        cfg = self._load_config()
        cfg["folder_id"] = meta["id"]
        cfg["folder_name"] = meta.get("name", folder_id)
        cfg["folder_url"] = (
            meta.get("webViewLink")
            or f"https://drive.google.com/drive/folders/{meta['id']}"
        )
        self._save_config(cfg)
        return self.get_status()

    def create_public_transcript_file(
        self, local_path: Path, display_name: str
    ) -> tuple[str, str]:
        """Upload initial transcript file to configured folder and grant anyone-reader link."""
        cfg = self._load_config()
        folder_id = cfg.get("folder_id")
        if not folder_id:
            raise ValidationError(
                "No Google Drive folder configured. Select a folder in the Dashboard."
            )

        mime = "text/markdown" if local_path.suffix.lower() == ".md" else "text/plain"
        with self._io_lock:
            drive = self._build_client()
            media = MediaFileUpload(str(local_path), mimetype=mime, resumable=False)
            created = (
                drive.files()
                .create(
                    body={"name": display_name, "parents": [folder_id]},
                    media_body=media,
                    fields="id, webViewLink",
                )
                .execute()
            )
            file_id = created["id"]
            drive.permissions().create(
                fileId=file_id,
                body={"type": "anyone", "role": "reader"},
                fields="id",
            ).execute()
            public_url = (
                created.get("webViewLink")
                or f"https://drive.google.com/file/d/{file_id}/view?usp=sharing"
            )
        logger.info("Created public Drive transcript file_id=%s", file_id)
        return file_id, public_url

    def update_transcript_file(self, file_id: str, local_path: Path) -> None:
        """Update existing Google Drive transcript file in place so public URL stays identical."""
        if not file_id or not local_path.exists():
            return
        mime = "text/markdown" if local_path.suffix.lower() == ".md" else "text/plain"
        with self._io_lock:
            drive = self._build_client()
            media = MediaFileUpload(str(local_path), mimetype=mime, resumable=False)
            drive.files().update(fileId=file_id, media_body=media).execute()
