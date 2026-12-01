"""Fake events for trying the display without a Microsoft 365 connection."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .status import Event


def demo_events(now: datetime, tz: ZoneInfo) -> list[Event]:
    """A meeting is running for the first half of every hour, plus a few later ones."""
    now = now.astimezone(tz)
    hour = now.replace(minute=0, second=0, microsecond=0)
    return [
        Event("Board Meeting", hour, hour + timedelta(minutes=30), "Anna Schmidt", attendee_count=8),
        Event("Projekt-Update Q1", hour + timedelta(hours=1), hour + timedelta(hours=2),
              "Max Müller", attendee_count=5),
        Event("Kundentermin", hour + timedelta(hours=3), hour + timedelta(hours=3, minutes=45),
              "Lena Weber", attendee_count=3),
        Event("Vertraulich", hour + timedelta(hours=4), hour + timedelta(hours=5),
              "Geschäftsführung", is_private=True),
    ]
