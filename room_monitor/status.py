"""Turns a list of calendar events into the room status shown on the screens.

Pure logic, no network access, so it can be unit tested easily.
All user-facing text is German.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

WEEKDAYS_SHORT = ["Mo.", "Di.", "Mi.", "Do.", "Fr.", "Sa.", "So."]

# Back-to-back meetings with a gap smaller than this count as one busy block.
MERGE_GAP = timedelta(minutes=1)


@dataclass(frozen=True)
class Event:
    subject: str
    start: datetime  # timezone-aware
    end: datetime  # timezone-aware
    organizer: str = ""
    is_all_day: bool = False
    is_private: bool = False
    attendee_count: int = 0

    @property
    def display_subject(self) -> str:
        if self.is_private:
            return "Privater Termin"
        return self.subject.strip() or "Ohne Titel"


def fmt_time(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def fmt_duration(delta: timedelta) -> str:
    """German short duration, e.g. '25 Min.', '1 Std.', '2 Std. 5 Min.'."""
    minutes = max(0, int((delta.total_seconds() + 59) // 60))  # round up
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours} Std. {mins} Min."
    if hours:
        return f"{hours} Std."
    return f"{mins} Min."


def fmt_day(d: date, today: date) -> str:
    if d == today:
        return "Heute"
    if d == today + timedelta(days=1):
        return "Morgen"
    return f"{WEEKDAYS_SHORT[d.weekday()]}, {d.strftime('%d.%m.')}"


def fmt_range(ev: Event, tz: ZoneInfo) -> str:
    if ev.is_all_day:
        return "Ganztägig"
    start, end = ev.start.astimezone(tz), ev.end.astimezone(tz)
    if start.date() != end.date() and not (end.time().hour == 0 and end.time().minute == 0
                                           and end.date() == start.date() + timedelta(days=1)):
        return f"{start.strftime('%d.%m. %H:%M')} – {end.strftime('%d.%m. %H:%M')}"
    return f"{fmt_time(start)} – {fmt_time(end)}"


def _event_dict(ev: Event, tz: ZoneInfo, today: date) -> dict:
    return {
        "subject": ev.display_subject,
        "organizer": "" if ev.is_private else ev.organizer,
        "time_range": fmt_range(ev, tz),
        "day_label": fmt_day(ev.start.astimezone(tz).date(), today),
        "start": ev.start.isoformat(),
        "end": ev.end.isoformat(),
        "attendee_count": ev.attendee_count,
        "is_all_day": ev.is_all_day,
    }


def compute_status(events: list[Event], now: datetime, room_name: str, tz: ZoneInfo) -> dict:
    """Return the JSON-serialisable status for the display."""
    now = now.astimezone(tz)
    today = now.date()
    events = sorted((e for e in events if e.end > now), key=lambda e: (e.start, e.end))

    current = next((e for e in events if e.start <= now < e.end), None)
    upcoming = [e for e in events if e.start > now]
    nxt = upcoming[0] if upcoming else None

    result: dict = {
        "room_name": room_name,
        "now": now.isoformat(),
        "current": None,
        "next": None,
        "later_today": [],
    }

    if current:
        # Follow back-to-back bookings to find when the room really becomes free.
        busy_until = current.end
        for e in events:
            if e is current:
                continue
            if e.start <= busy_until + MERGE_GAP and e.end > busy_until:
                busy_until = e.end
        cur = _event_dict(current, tz, today)
        total = (current.end - current.start).total_seconds()
        cur["progress"] = round((now - current.start).total_seconds() / total, 3) if total > 0 else 0
        cur["remaining"] = f"noch {fmt_duration(current.end - now)}"
        result.update(
            status="busy",
            status_label="Gebucht",
            current=cur,
            headline=current.display_subject,
            subline=(f"Belegt bis {fmt_time(busy_until.astimezone(tz))}"
                     if busy_until.astimezone(tz).date() == today
                     else f"Belegt bis {fmt_day(busy_until.astimezone(tz).date(), today)}, "
                          f"{fmt_time(busy_until.astimezone(tz))}"),
        )
    else:
        if nxt and nxt.start.astimezone(tz).date() == today:
            subline = f"Frei bis {fmt_time(nxt.start.astimezone(tz))} ({fmt_duration(nxt.start - now)})"
        else:
            subline = "Heute keine weiteren Termine"
        result.update(status="free", status_label="Verfügbar", headline="Raum ist frei", subline=subline)

    if nxt:
        n = _event_dict(nxt, tz, today)
        n["starts_in"] = f"in {fmt_duration(nxt.start - now)}"
        result["next"] = n
        # Remaining meetings today after the "next" one (for a short agenda list).
        result["later_today"] = [
            _event_dict(e, tz, today)
            for e in upcoming[1:]
            if e.start.astimezone(tz).date() == today
        ][:4]

    return result
