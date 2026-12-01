"""In-memory calendar for trying the display (incl. booking) without Microsoft 365."""

from __future__ import annotations

import itertools
import threading
from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .status import Event, overlaps


def demo_events(now: datetime, tz: ZoneInfo) -> list[Event]:
    """A meeting runs for the first half of the current hour, plus a few later ones."""
    hour = now.astimezone(tz).replace(minute=0, second=0, microsecond=0)
    day = hour.replace(hour=0)
    return [
        Event("Board Meeting", hour, hour + timedelta(minutes=30), "Anna Schmidt", attendee_count=8, id="d1"),
        Event("Projekt-Update Q1", hour + timedelta(hours=1), hour + timedelta(hours=2),
              "Max Müller", attendee_count=5, id="d2"),
        Event("Kundentermin", hour + timedelta(hours=3), hour + timedelta(hours=3, minutes=45),
              "Lena Weber", attendee_count=3, id="d3"),
        Event("Vertraulich", hour + timedelta(hours=4), hour + timedelta(hours=5),
              "Geschäftsführung", is_private=True, id="d4"),
        Event("Team-Weekly", day + timedelta(days=1, hours=9), day + timedelta(days=1, hours=10),
              "Jonas Fischer", attendee_count=12, id="d5"),
        Event("Strategie-Workshop", day + timedelta(days=2, hours=13), day + timedelta(days=2, hours=17),
              "Anna Schmidt", attendee_count=6, id="d6"),
    ]


class DemoCalendar:
    def __init__(self, tz: ZoneInfo, now: datetime | None = None):
        self.tz = tz
        self._lock = threading.Lock()
        self._events = demo_events(now or datetime.now(tz), tz)
        self._ids = itertools.count(100)

    def get_events(self, start: datetime, end: datetime) -> list[Event]:
        with self._lock:
            return [e for e in self._events if overlaps(e, start, end)]

    def create_event(self, subject: str, start: datetime, end: datetime) -> Event:
        ev = Event(subject, start, end, "", id=f"d{next(self._ids)}", booked_here=True)
        with self._lock:
            self._events.append(ev)
        return ev

    def update_end(self, event_id: str, end: datetime) -> None:
        with self._lock:
            self._events = [replace(e, end=end) if e.id == event_id else e for e in self._events]

    def delete_event(self, event_id: str) -> None:
        with self._lock:
            self._events = [e for e in self._events if e.id != event_id]
