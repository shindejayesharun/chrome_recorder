"""Windowless Windows launcher for LocalMeetRecorder system tray background app."""

import os
import sys
import traceback
from pathlib import Path

# Under pythonw.exe, stdout/stderr are None; bind them to os.devnull so libraries never crash.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings  # noqa: E402
from app.windows_app import run_windows_tray_app  # noqa: E402

if __name__ == "__main__":
    try:
        silent_mode = "--silent" in sys.argv
        run_windows_tray_app(silent=silent_mode)
    except Exception:
        log_dir = get_settings().logs_dir
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "tray_error.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise
