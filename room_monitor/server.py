"""Local web server for the kiosk browser + background calendar poller.

GET /             -> the display page
GET /api/status   -> JSON room status (recomputed on every request from cached events)
GET /healthz      -> "ok"
"""

from __future__ import annotations

import json
import logging
import mimetypes
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import Config
from .demo import demo_events
from .graph import GraphClient
from .status import Event, compute_status

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).parent / "web"


class CalendarCache:
    """Polls Graph in the background; keeps the last good result if a poll fails."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.tz = ZoneInfo(cfg.timezone)
        self.client = None if cfg.demo else GraphClient(cfg.tenant_id, cfg.client_id, cfg.client_secret)
        self._lock = threading.Lock()
        self._events: list[Event] | None = None
        self._last_success: datetime | None = None
        self._last_error: str | None = None
        self._wake = threading.Event()

    def refresh(self) -> None:
        now = datetime.now(self.tz)
        if self.cfg.demo:
            with self._lock:
                self._events, self._last_success, self._last_error = demo_events(now, self.tz), now, None
            return
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=self.cfg.lookahead_days)
        try:
            events = self.client.get_events(self.cfg.mailbox, start, end, self.tz)
        except Exception as exc:  # network down, token expired, ...
            log.warning("Calendar refresh failed: %s", exc)
            with self._lock:
                self._last_error = str(exc)
            return
        with self._lock:
            self._events, self._last_success, self._last_error = events, now, None
        log.info("Loaded %d events", len(events))

    def run_forever(self) -> None:
        while True:
            self.refresh()
            # Retry sooner after an error.
            delay = 15 if self._last_error else self.cfg.poll_seconds
            self._wake.wait(delay)
            self._wake.clear()

    def status(self) -> dict:
        now = datetime.now(self.tz)
        with self._lock:
            events, last_success, last_error = self._events, self._last_success, self._last_error
        if events is None:
            return {
                "room_name": self.cfg.room_name,
                "status": "unknown",
                "status_label": "Keine Daten",
                "headline": "Kalender wird geladen …",
                "subline": "Verbindung zu Microsoft 365 wird hergestellt",
                "now": now.isoformat(),
                "current": None, "next": None, "later_today": [],
                "error": last_error,
                "updated_at": None,
            }
        result = compute_status(events, now, self.cfg.room_name, self.tz)
        result["error"] = last_error
        result["updated_at"] = last_success.strftime("%H:%M") if last_success else None
        result["stale"] = bool(last_success and now - last_success > timedelta(minutes=10))
        return result


def make_handler(cache: CalendarCache):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep journal quiet
            log.debug(fmt, *args)

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/api/status":
                body = json.dumps(cache.status(), ensure_ascii=False).encode("utf-8")
                return self._send(200, body, "application/json; charset=utf-8")
            if path == "/healthz":
                return self._send(200, b"ok", "text/plain")
            if path == "/":
                path = "/index.html"
            file = (WEB_DIR / path.lstrip("/")).resolve()
            if WEB_DIR.resolve() not in file.parents or not file.is_file():
                return self._send(404, b"Not found", "text/plain")
            ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype == "application/javascript":
                ctype += "; charset=utf-8"
            return self._send(200, file.read_bytes(), ctype)

    return Handler


def serve(cfg: Config) -> None:
    cache = CalendarCache(cfg)
    threading.Thread(target=cache.run_forever, daemon=True, name="poller").start()
    httpd = ThreadingHTTPServer((cfg.host, cfg.port), make_handler(cache))
    log.info("Serving %s on http://%s:%d (demo=%s)", cfg.room_name, cfg.host, cfg.port, cfg.demo)
    httpd.serve_forever()
