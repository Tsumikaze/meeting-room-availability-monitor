"""Local web server for the kiosk browser + background calendar poller.

GET  /                 -> the touch display page
GET  /api/status       -> JSON room status (recomputed on every request from cached events)
GET  /api/day?offset=N -> events of today + N days for the calendar screen
POST /api/book         -> {"minutes": 30}  book the room now
POST /api/end          -> end the running meeting (only meetings booked at the panel)
POST /api/extend       -> extend the running meeting by 15 min (only meetings booked at the panel)
GET  /healthz          -> "ok"
"""

from __future__ import annotations

import json
import logging
import mimetypes
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from .config import Config
from .demo import DemoCalendar
from .graph import GraphClient
from .status import (EXTEND_MINUTES, Event, compute_status, current_event, day_view,
                     floor_minute, fmt_time, overlaps)

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).parent / "web"


class BookingError(Exception):
    """A booking request that can't be fulfilled; the message is shown on screen (German)."""


class GraphCalendar:
    """Adapter so GraphClient and DemoCalendar look the same to CalendarCache."""

    def __init__(self, cfg: Config, tz: ZoneInfo):
        self.client = GraphClient(cfg.tenant_id, cfg.client_id, cfg.client_secret)
        self.mailbox = cfg.mailbox
        self.tz = tz

    def get_events(self, start, end):
        return self.client.get_events(self.mailbox, start, end, self.tz)

    def create_event(self, subject, start, end):
        return self.client.create_event(self.mailbox, subject, start, end, self.tz)

    def update_end(self, event_id, end):
        self.client.update_end(self.mailbox, event_id, end)

    def delete_event(self, event_id):
        self.client.delete_event(self.mailbox, event_id)


class CalendarCache:
    """Polls the calendar in the background; keeps the last good result if a poll fails."""

    def __init__(self, cfg: Config, calendar=None):
        self.cfg = cfg
        self.tz = ZoneInfo(cfg.timezone)
        self.calendar = calendar or (DemoCalendar(self.tz) if cfg.demo else GraphCalendar(cfg, self.tz))
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()  # one booking action at a time
        self._events: list[Event] | None = None
        self._last_success: datetime | None = None
        self._last_error: str | None = None
        self._wake = threading.Event()

    def now(self) -> datetime:
        return datetime.now(self.tz)

    # ---------- reading ----------
    def refresh(self) -> None:
        now = self.now()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=self.cfg.lookahead_days)
        try:
            events = self.calendar.get_events(start, end)
        except Exception as exc:  # network down, token expired, ...
            log.warning("Calendar refresh failed: %s", exc)
            with self._lock:
                self._last_error = str(exc)
            return
        with self._lock:
            self._events, self._last_success, self._last_error = events, now, None
        log.debug("Loaded %d events", len(events))

    def run_forever(self) -> None:
        while True:
            self.refresh()
            delay = 15 if self._last_error else self.cfg.poll_seconds  # retry sooner after an error
            self._wake.wait(delay)
            self._wake.clear()

    def status(self) -> dict:
        now = self.now()
        with self._lock:
            events, last_success, last_error = self._events, self._last_success, self._last_error
        if events is None:
            return {
                "room_name": self.cfg.room_name,
                "status": "unknown",
                "status_label": "Keine Daten",
                "headline": "Keine Daten",
                "subline": "Kalender wird geladen …",
                "now": now.isoformat(),
                "current": None, "next": None, "today": [],
                "can_book": False, "booking_enabled": False,
                "error": last_error, "updated_at": None,
            }
        result = compute_status(events, now, self.cfg.room_name, self.tz)
        result["booking_enabled"] = self.cfg.booking_enabled
        result["can_book"] = result["can_book"] and self.cfg.booking_enabled
        result["max_minutes"] = self.cfg.booking_max_minutes
        result["error"] = last_error
        result["updated_at"] = last_success.strftime("%H:%M") if last_success else None
        result["stale"] = bool(last_success and now - last_success > timedelta(minutes=10))
        return result

    def day(self, offset: int) -> dict:
        offset = max(0, min(offset, self.cfg.lookahead_days - 1))
        now = self.now()
        with self._lock:
            events = list(self._events or [])
        result = day_view(events, now.date() + timedelta(days=offset), now, self.tz)
        result["offset"] = offset
        result["max_offset"] = self.cfg.lookahead_days - 1
        return result

    # ---------- writing (always re-checked against a fresh calendar read) ----------
    def _fresh(self, start: datetime, end: datetime) -> list[Event]:
        return self.calendar.get_events(start, end)

    def book(self, minutes: int) -> str:
        if not self.cfg.booking_enabled:
            raise BookingError("Buchen ist an diesem Display deaktiviert.")
        if not 5 <= minutes <= self.cfg.booking_max_minutes:
            raise BookingError("Ungültige Dauer.")
        with self._write_lock:
            start = floor_minute(self.now())
            end = start + timedelta(minutes=minutes)
            if any(overlaps(e, start, end) for e in self._fresh(start, end)):
                raise BookingError("Der Raum ist in diesem Zeitraum bereits belegt.")
            self.calendar.create_event(self.cfg.booking_subject, start, end)
            self.refresh()
        log.info("Booked at panel: %s - %s", start, end)
        return f"Raum gebucht bis {fmt_time(end)} Uhr"

    def _current_panel_booking(self, now: datetime) -> Event:
        cur = current_event(self._fresh(now, now + timedelta(minutes=1)), now)
        if cur is None:
            raise BookingError("Zurzeit läuft keine Besprechung.")
        if not cur.booked_here:
            raise BookingError("Nur am Display gebuchte Besprechungen können hier geändert werden.")
        return cur

    def end_current(self) -> str:
        with self._write_lock:
            now = self.now()
            cur = self._current_panel_booking(now)
            new_end = floor_minute(now)
            if new_end <= cur.start:
                self.calendar.delete_event(cur.id)
            else:
                self.calendar.update_end(cur.id, new_end)
            self.refresh()
        log.info("Ended panel booking %s", cur.id)
        return "Besprechung beendet – der Raum ist wieder frei"

    def extend(self) -> str:
        with self._write_lock:
            now = self.now()
            cur = self._current_panel_booking(now)
            new_end = cur.end + timedelta(minutes=EXTEND_MINUTES)
            others = [e for e in self._fresh(cur.end, new_end) if e.id != cur.id]
            if any(overlaps(e, cur.end, new_end) for e in others):
                raise BookingError("Verlängern nicht möglich – der Raum ist danach gebucht.")
            self.calendar.update_end(cur.id, new_end)
            self.refresh()
        return f"Verlängert bis {fmt_time(new_end.astimezone(self.tz))} Uhr"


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

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def do_GET(self):
            url = urlparse(self.path)
            path = url.path
            if path == "/api/status":
                return self._json(200, cache.status())
            if path == "/api/day":
                try:
                    offset = int(parse_qs(url.query).get("offset", ["0"])[0])
                except ValueError:
                    offset = 0
                return self._json(200, cache.day(offset))
            if path == "/healthz":
                return self._send(200, b"ok", "text/plain")
            if path == "/":
                path = "/index.html"
            file = (WEB_DIR / path.lstrip("/")).resolve()
            if WEB_DIR.resolve() not in file.parents or not file.is_file():
                return self._send(404, b"Not found", "text/plain")
            ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml"):
                ctype += "; charset=utf-8"
            return self._send(200, file.read_bytes(), ctype)

        def do_POST(self):
            # A custom header can't be sent cross-site without a CORS preflight (which we never
            # answer), so other web pages can't trigger bookings through the kiosk browser.
            if self.headers.get("X-Room-Monitor") != "1":
                return self._json(403, {"ok": False, "message": "Forbidden"})
            try:
                length = min(int(self.headers.get("Content-Length") or 0), 10_000)
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._json(400, {"ok": False, "message": "Ungültige Anfrage."})
            try:
                if self.path == "/api/book":
                    msg = cache.book(int(body.get("minutes", 0)))
                elif self.path == "/api/end":
                    msg = cache.end_current()
                elif self.path == "/api/extend":
                    msg = cache.extend()
                else:
                    return self._json(404, {"ok": False, "message": "Not found"})
            except BookingError as exc:
                return self._json(409, {"ok": False, "message": str(exc)})
            except (TypeError, ValueError):
                return self._json(400, {"ok": False, "message": "Ungültige Anfrage."})
            except Exception as exc:
                log.warning("Booking action failed: %s", exc)
                return self._json(502, {"ok": False,
                                        "message": "Kalender nicht erreichbar – bitte später erneut versuchen."})
            return self._json(200, {"ok": True, "message": msg, "status": cache.status()})

    return Handler


def serve(cfg: Config) -> None:
    cache = CalendarCache(cfg)
    threading.Thread(target=cache.run_forever, daemon=True, name="poller").start()
    httpd = ThreadingHTTPServer((cfg.host, cfg.port), make_handler(cache))
    log.info("Serving %s on http://%s:%d (demo=%s)", cfg.room_name, cfg.host, cfg.port, cfg.demo)
    httpd.serve_forever()
