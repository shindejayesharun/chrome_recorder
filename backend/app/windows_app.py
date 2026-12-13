"""Windows system tray background application for LocalMeetRecorder."""

import ctypes
import json
import logging
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from PIL import Image, ImageDraw
import pystray
import uvicorn

from app.config import Settings, get_settings
from app.utils.file_utils import ensure_storage_directories

logger = logging.getLogger(__name__)

ERROR_ALREADY_EXISTS = 183
CREATE_NO_WINDOW = 0x08000000
MUTEX_NAME = "Local\\LocalMeetRecorder_BackgroundApp_Mutex"


def get_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def get_pids_file() -> Path:
    return get_repo_root() / "scripts" / ".pids.json"


def get_startup_shortcut_path() -> Path:
    appdata = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    return (
        appdata
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / "Startup"
        / "LocalMeetRecorder.lnk"
    )


def get_icon_ico_path() -> Path:
    return get_repo_root() / "scripts" / "app_icon.ico"


def ensure_app_ico() -> Path:
    """Generate scripts/app_icon.ico from the extension PNG icon if needed."""
    ico_path = get_icon_ico_path()
    if ico_path.exists():
        return ico_path

    ico_path.parent.mkdir(parents=True, exist_ok=True)
    png_path = get_repo_root() / "chrome-extension" / "icons" / "icon128.png"
    if png_path.exists():
        img = Image.open(png_path).convert("RGBA")
    else:
        img = _draw_fallback_icon(128)
    img.save(ico_path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (128, 128)])
    return ico_path


def _draw_fallback_icon(size: int = 64) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = int(size * 0.08)
    draw.ellipse((pad, pad, size - pad, size - pad), fill=(30, 41, 59, 255))
    inner_pad = int(size * 0.28)
    draw.ellipse(
        (inner_pad, inner_pad, size - inner_pad, size - inner_pad),
        fill=(239, 68, 68, 255),
    )
    return img


def load_tray_image() -> Image.Image:
    png_path = get_repo_root() / "chrome-extension" / "icons" / "icon128.png"
    if png_path.exists():
        return Image.open(png_path).convert("RGBA")
    return _draw_fallback_icon(64)


def acquire_single_instance_mutex():
    """Acquire a Windows named mutex; return handle or None if already running."""
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        if handle:
            kernel32.CloseHandle(handle)
        return None
    return handle


def is_startup_enabled() -> bool:
    return get_startup_shortcut_path().exists()


def set_startup_enabled(enabled: bool) -> None:
    """Enable or disable automatic background launch when signing into Windows."""
    shortcut_path = get_startup_shortcut_path()
    if not enabled:
        if shortcut_path.exists():
            shortcut_path.unlink(missing_ok=True)
        return

    shortcut_path.parent.mkdir(parents=True, exist_ok=True)
    backend_dir = get_repo_root() / "backend"
    pythonw = backend_dir / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        pythonw = Path(sys.executable)
    target_script = backend_dir / "LocalMeetRecorder.pyw"
    ico_path = ensure_app_ico()

    ps_cmd = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{str(shortcut_path)}'); "
        f"$s.TargetPath = '{str(pythonw)}'; "
        f"$s.Arguments = '\"{str(target_script)}\" --silent'; "
        f"$s.WorkingDirectory = '{str(backend_dir)}'; "
        f"$s.IconLocation = '{str(ico_path)}'; "
        "$s.Description = 'LocalMeetRecorder Background Service'; "
        "$s.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
        check=True,
        creationflags=CREATE_NO_WINDOW,
    )


def write_pid_file() -> None:
    pid_file = get_pids_file()
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "tray_pid": os.getpid(),
        "mode": "windows_tray",
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    pid_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def remove_pid_file() -> None:
    pid_file = get_pids_file()
    if pid_file.exists():
        try:
            data = json.loads(pid_file.read_text(encoding="utf-8"))
            if data.get("tray_pid") == os.getpid():
                pid_file.unlink(missing_ok=True)
        except Exception:
            pass


class BackgroundServerController:
    """Runs FastAPI/Uvicorn inside a daemon thread with clean shutdown support."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.server: uvicorn.Server | None = None
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        config = uvicorn.Config(
            "app.main:app",
            host=self.settings.host,
            port=self.settings.port,
            log_level=self.settings.log_level.lower(),
            log_config=None,
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=5)


def run_windows_tray_app(silent: bool = False) -> None:
    """Launch the single-instance Windows system tray background app."""
    settings = get_settings()
    base_url = f"http://{settings.host}:{settings.port}"

    mutex = acquire_single_instance_mutex()
    if mutex is None:
        if not silent:
            webbrowser.open(base_url)
        return

    ensure_storage_directories(settings)
    ensure_app_ico()
    write_pid_file()

    controller = BackgroundServerController(settings)
    controller.start()

    def open_dashboard(_icon=None, _item=None) -> None:
        webbrowser.open(base_url)

    def open_api_docs(_icon=None, _item=None) -> None:
        webbrowser.open(f"{base_url}/docs")

    def open_recordings_folder(_icon=None, _item=None) -> None:
        ensure_storage_directories(settings)
        os.startfile(str(settings.recordings_dir))

    def open_storage_root(_icon=None, _item=None) -> None:
        ensure_storage_directories(settings)
        os.startfile(str(settings.storage_dir))

    def toggle_startup(icon, _item) -> None:
        try:
            set_startup_enabled(not is_startup_enabled())
            icon.update_menu()
        except Exception as exc:
            logger.exception("Failed to toggle startup shortcut: %s", exc)

    def exit_app(icon, _item) -> None:
        controller.stop()
        remove_pid_file()
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("Open Dashboard", open_dashboard, default=True),
        pystray.MenuItem("Open Recordings Folder", open_recordings_folder),
        pystray.MenuItem("Open Storage Folder", open_storage_root),
        pystray.MenuItem("Open API Docs", open_api_docs),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(
            f"Running on {settings.host}:{settings.port}",
            None,
            enabled=False,
        ),
        pystray.MenuItem(
            "Start with Windows",
            toggle_startup,
            checked=lambda _item: is_startup_enabled(),
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Exit LocalMeetRecorder", exit_app),
    )

    tray_icon = pystray.Icon(
        "LocalMeetRecorder",
        load_tray_image(),
        "LocalMeetRecorder (Running in Background)",
        menu=menu,
    )

    def notify_ready() -> None:
        if not silent:
            time.sleep(0.8)
            try:
                tray_icon.notify(
                    f"Running in background at {base_url}",
                    "LocalMeetRecorder",
                )
            except Exception:
                pass

    threading.Thread(target=notify_ready, daemon=True).start()

    try:
        tray_icon.run()
    finally:
        controller.stop()
        remove_pid_file()
        ctypes.windll.kernel32.CloseHandle(mutex)
