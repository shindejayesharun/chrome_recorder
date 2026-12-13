"""Isolated read-only live transcript server + Cloudflare Quick Tunnel manager."""

import html
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
import uvicorn

from app.config import Settings
from app.database.connection import DatabaseManager
from app.utils.file_utils import safe_resolve_within

logger = logging.getLogger(__name__)

TRYCLOUDFLARE_URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
CREATE_NO_WINDOW = 0x08000000

LIVE_VIEWER_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>__TITLE__ — Live Transcript</title>
  <style>
    :root { --bg:#0b1120; --card:#111827; --border:#334155; --text:#f8fafc; --muted:#94a3b8; --live:#ef4444; --ok:#22c55e; --btn:#2563eb; }
    * { box-sizing: border-box; }
    body { margin:0; background:var(--bg); color:var(--text); font-family:"Segoe UI",system-ui,sans-serif; padding:24px 16px; }
    .wrap { max-width:900px; margin:0 auto; display:flex; flex-direction:column; gap:14px; }
    .card { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:18px; }
    .top { display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; }
    h1 { margin:0; font-size:20px; }
    .meta { color:var(--muted); font-size:13px; margin-top:4px; }
    .pill { display:inline-flex; align-items:center; gap:6px; padding:4px 10px; border-radius:999px; font-size:12px; font-weight:700; border:1px solid var(--border); }
    .dot { width:8px; height:8px; border-radius:50%; background:var(--ok); }
    .dot.live { background:var(--live); box-shadow:0 0 8px var(--live); }
    .actions { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
    .btn { background:var(--btn); color:#fff; border:none; border-radius:7px; padding:7px 12px; font-size:12px; font-weight:600; cursor:pointer; text-decoration:none; }
    .btn-outline { background:transparent; border:1px solid var(--border); color:#cbd5e1; }
    pre { margin:0; white-space:pre-wrap; font-family:ui-monospace,Consolas,monospace; font-size:13.5px; line-height:1.65; color:#e2e8f0; min-height:240px; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card top">
      <div>
        <h1 id="title">__TITLE__</h1>
        <div class="meta" id="meta">Live Meeting Transcript &bull; Auto-updates every 2s</div>
      </div>
      <div class="actions">
        <span class="pill"><span id="dot" class="dot live"></span><span id="statusText">LIVE</span></span>
        <button id="copyBtn" class="btn btn-outline" type="button">Copy Text</button>
        <a class="btn" href="/t/__TOKEN__/download">Download</a>
      </div>
    </div>
    <div class="card">
      <pre id="content">Loading live transcript...</pre>
    </div>
  </div>
  <script>
    const rawUrl = "/t/__TOKEN__/raw";
    const contentEl = document.getElementById("content");
    const statusEl = document.getElementById("statusText");
    const dotEl = document.getElementById("dot");
    const copyBtn = document.getElementById("copyBtn");
    let timerId = null;

    copyBtn.addEventListener("click", async () => {
      await navigator.clipboard.writeText(contentEl.textContent || "");
      copyBtn.textContent = "Copied!";
      setTimeout(() => (copyBtn.textContent = "Copy Text"), 1500);
    });

    async function poll() {
      try {
        const res = await fetch(rawUrl, { cache: "no-store" });
        if (!res.ok) {
          statusEl.textContent = "UNAVAILABLE";
          dotEl.className = "dot";
          clearInterval(timerId);
          return;
        }
        const data = await res.json();
        document.getElementById("title").textContent = data.meeting_title || "Live Transcript";
        contentEl.textContent = data.content || "(Waiting for speech...)";
        const isLive = data.status === "recording" || data.status === "paused" || data.transcript_status === "active";
        statusEl.textContent = isLive ? "LIVE" : "COMPLETED";
        dotEl.className = isLive ? "dot live" : "dot";
        if (!isLive && timerId) {
          clearInterval(timerId);
          timerId = null;
        }
      } catch {}
    }

    poll();
    timerId = setInterval(poll, 2000);
  </script>
</body>
</html>
"""


def find_cloudflared_binary() -> str | None:
    """Locate cloudflared.exe on PATH or standard Windows install locations."""
    found = shutil.which("cloudflared")
    if found:
        return found
    for candidate in (
        Path("C:/Program Files (x86)/cloudflared/cloudflared.exe"),
        Path("C:/Program Files/cloudflared/cloudflared.exe"),
    ):
        if candidate.exists():
            return str(candidate)
    return None


class PublicShareService:
    """Hosts an isolated read-only server on 127.0.0.1:8010 + Cloudflare Quick Tunnel."""

    def __init__(self, settings: Settings, db: DatabaseManager) -> None:
        self.settings = settings
        self.db = db
        self._lock = threading.Lock()
        self._server: uvicorn.Server | None = None
        self._server_thread: threading.Thread | None = None
        self._tunnel_proc: subprocess.Popen | None = None
        self._tunnel_base_url: str | None = None

    @staticmethod
    def generate_share_token() -> str:
        return secrets.token_urlsafe(24)

    def _create_isolated_app(self) -> FastAPI:
        """Create a minimal read-only app exposing ONLY tokenized transcript routes."""
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        async def _load_shared_recording(share_token: str):
            if not share_token or len(share_token) < 16:
                return None
            async with self.db.connection() as conn:
                cur = await conn.execute(
                    """
                    SELECT id, meeting_title, status, transcript_status,
                           transcript_format, transcript_path
                    FROM recordings
                    WHERE public_share_token = ? AND public_share_enabled = 1;
                    """,
                    (share_token,),
                )
                return await cur.fetchone()

        @app.get("/t/{share_token}")
        async def view_live_transcript(share_token: str):
            row = await _load_shared_recording(share_token)
            if row is None:
                return HTMLResponse(
                    "<h3>Transcript link expired or not found.</h3>", status_code=404
                )
            safe_title = html.escape(row["meeting_title"] or "Live Transcript")
            safe_token = html.escape(share_token)
            page = LIVE_VIEWER_HTML.replace("__TITLE__", safe_title).replace(
                "__TOKEN__", safe_token
            )
            return HTMLResponse(page)

        @app.get("/t/{share_token}/raw")
        async def raw_live_transcript(share_token: str):
            row = await _load_shared_recording(share_token)
            if row is None:
                return JSONResponse({"detail": "Not found"}, status_code=404)
            content = ""
            if row["transcript_path"]:
                p = safe_resolve_within(
                    self.settings.recordings_dir, Path(row["transcript_path"])
                )
                if p.exists():
                    content = p.read_text(encoding="utf-8")
            return JSONResponse(
                {
                    "recording_id": row["id"],
                    "meeting_title": row["meeting_title"],
                    "status": row["status"],
                    "transcript_status": row["transcript_status"],
                    "format": row["transcript_format"],
                    "content": content,
                }
            )

        @app.get("/t/{share_token}/download")
        async def download_shared_transcript(share_token: str):
            row = await _load_shared_recording(share_token)
            if row is None or not row["transcript_path"]:
                return JSONResponse({"detail": "Not found"}, status_code=404)
            p = safe_resolve_within(
                self.settings.recordings_dir, Path(row["transcript_path"])
            )
            if not p.exists():
                return JSONResponse({"detail": "Not found"}, status_code=404)
            media = (
                "text/markdown; charset=utf-8"
                if p.suffix == ".md"
                else "text/plain; charset=utf-8"
            )
            return FileResponse(path=p, media_type=media, filename=p.name)

        return app

    def _ensure_local_share_server(self) -> None:
        if self._server_thread is not None and self._server_thread.is_alive():
            return
        isolated_app = self._create_isolated_app()
        cfg = uvicorn.Config(
            isolated_app,
            host="127.0.0.1",
            port=self.settings.public_share_port,
            log_level="warning",
            log_config=None,
        )
        self._server = uvicorn.Server(cfg)
        self._server_thread = threading.Thread(
            target=self._server.run, daemon=True
        )
        self._server_thread.start()

    def ensure_tunnel_started(self, timeout_seconds: float = 12.0) -> str:
        """Ensure isolated server and Cloudflare Quick Tunnel are running; return base URL."""
        with self._lock:
            self._ensure_local_share_server()
            if (
                self._tunnel_base_url
                and self._tunnel_proc is not None
                and self._tunnel_proc.poll() is None
            ):
                return self._tunnel_base_url

            binary = find_cloudflared_binary()
            if not binary:
                raise RuntimeError(
                    "cloudflared.exe was not found. Install Cloudflare.cloudflared to generate public live links."
                )

            cmd = [
                binary,
                "tunnel",
                "--url",
                f"http://127.0.0.1:{self.settings.public_share_port}",
                "--no-autoupdate",
            ]
            flags = CREATE_NO_WINDOW if os.name == "nt" else 0
            self._tunnel_proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=flags,
            )

            discovered: list[str] = []
            url_event = threading.Event()

            def _reader():
                assert self._tunnel_proc is not None and self._tunnel_proc.stdout is not None
                for line in self._tunnel_proc.stdout:
                    match = TRYCLOUDFLARE_URL_RE.search(line)
                    if match and not discovered:
                        discovered.append(match.group(0))
                        url_event.set()

            threading.Thread(target=_reader, daemon=True).start()

            if not url_event.wait(timeout=timeout_seconds) or not discovered:
                self.stop_tunnel_only()
                raise RuntimeError(
                    "Timed out waiting for Cloudflare Quick Tunnel public URL. Check internet connection."
                )

            self._tunnel_base_url = discovered[0]
            logger.info("Public live transcript tunnel ready: %s", self._tunnel_base_url)
            return self._tunnel_base_url

    def build_public_url(self, share_token: str) -> str:
        base = self.ensure_tunnel_started()
        return f"{base}/t/{share_token}"

    def get_status(self) -> dict:
        binary = find_cloudflared_binary()
        running = (
            self._tunnel_proc is not None and self._tunnel_proc.poll() is None
        )
        return {
            "cloudflared_installed": binary is not None,
            "tunnel_running": running,
            "tunnel_base_url": self._tunnel_base_url if running else None,
            "share_port": self.settings.public_share_port,
        }

    def stop_tunnel_only(self) -> None:
        if self._tunnel_proc is not None:
            try:
                self._tunnel_proc.terminate()
                self._tunnel_proc.wait(timeout=3)
            except Exception:
                try:
                    self._tunnel_proc.kill()
                except Exception:
                    pass
            self._tunnel_proc = None
        self._tunnel_base_url = None

    def shutdown(self) -> None:
        with self._lock:
            self.stop_tunnel_only()
            if self._server is not None:
                self._server.should_exit = True
                self._server = None
            if self._server_thread is not None and self._server_thread.is_alive():
                self._server_thread.join(timeout=3)
                self._server_thread = None
