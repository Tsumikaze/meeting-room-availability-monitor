"""Turns a list of calendar events into what the screens show.

Pure logic, no network access, so it can be unit tested easily.
All user-facing text is German.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

WEEKDAYS_SHORT = ["Mo.", "Di.", "Mi.", "Do.", "Fr.", "Sa.", "So."]
WEEKDAYS_LONG = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
          "August", "September", "Oktober", "November", "Dezember"]

# Back-to-back meetings with a gap smaller than this count as one busy block.
MERGE_GAP = timedelta(minutes=1)
# "+15 Min." extension offered for meetings booked at the panel.
EXTEND_MINUTES = 15


@dataclass(frozen=True)
class Event:
    subject: str
    start: datetime  # timezone-aware
    end: datetime  # timezone-aware
    organizer: str = ""
    is_all_day: bool = False
    is_private: bool = False
    attendee_count: int = 0
    id: str = ""
    booked_here: bool = False  # created via the "Raum buchen" button on the panel

    @property
    def display_subject(self) -> str:
        if self.is_private:
            return "Privater Termin"
        return self.subject.strip() or "Ohne Titel"


def floor_minute(dt: datetime) -> datetime:
    return dt.replace(second=0, microsecond=0)


def overlaps(ev: Event, start: datetime, end: datetime) -> bool:
    return ev.start < end and ev.end > start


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


def fmt_long_date(d: date) -> str:
    return f"{WEEKDAYS_LONG[d.weekday()]}, {d.day}. {MONTHS[d.month - 1]}"


def fmt_range(ev: Event, tz: ZoneInfo) -> str:
    if ev.is_all_day:
        return "Ganztägig"
    start, end = ev.start.astimezone(tz), ev.end.astimezone(tz)
    ends_at_midnight = end.date() == start.date() + timedelta(days=1) and end.hour == 0 and end.minute == 0
    if start.date() != end.date() and not ends_at_midnight:
        return f"{start.strftime('%d.%m. %H:%M')} – {end.strftime('%d.%m. %H:%M')}"
    return f"{fmt_time(start)} – {fmt_time(end)}"


def _event_dict(ev: Event, tz: ZoneInfo, today: date) -> dict:
    return {
        "subject": ev.display_subject,
        "organizer": ("" if ev.is_private else "Am Raum gebucht" if ev.booked_here else ev.organizer),
        "time_range": fmt_range(ev, tz),
        "day_label": fmt_day(ev.start.astimezone(tz).date(), today),
        "start": ev.start.isoformat(),
        "end": ev.end.isoformat(),
        "attendee_count": ev.attendee_count,
        "is_all_day": ev.is_all_day,
        "booked_here": ev.booked_here,
    }


def current_event(events: list[Event], now: datetime) -> Event | None:
    running = [e for e in events if e.start <= now < e.end]
    return min(running, key=lambda e: e.start) if running else None


def compute_status(events: list[Event], now: datetime, room_name: str, tz: ZoneInfo) -> dict:
    """Return the JSON-serialisable status for the main screen."""
    now = now.astimezone(tz)
    today = now.date()
    events = sorted((e for e in events if e.end > now), key=lambda e: (e.start, e.end))

    current = current_event(events, now)
    upcoming = [e for e in events if e.start > now]
    nxt = upcoming[0] if upcoming else None

    result: dict = {
        "room_name": room_name,
        "now": now.isoformat(),
        "date_label": fmt_long_date(today),
        "current": None,
        "next": None,
        "today": [_event_dict(e, tz, today) for e in events
                  if e.start.astimezone(tz).date() <= today][:8],
        "free_minutes": None,
        "can_book": False,
    }

    if current:
        # Follow back-to-back bookings to find when the room really becomes free.
        busy_until = current.end
        for e in events:
            if e is not current and e.start <= busy_until + MERGE_GAP and e.end > busy_until:
                busy_until = e.end
        bu = busy_until.astimezone(tz)
        cur = _event_dict(current, tz, today)
        total = (current.end - current.start).total_seconds()
        cur["progress"] = round((now - current.start).total_seconds() / total, 3) if total > 0 else 0
        cur["remaining"] = f"noch {fmt_duration(current.end - now)}"
        # True when back-to-back meetings keep the room busy past this meeting's end.
        cur["busy_longer"] = busy_until > current.end
        ext_end = current.end + timedelta(minutes=EXTEND_MINUTES)
        cur["can_extend"] = current.booked_here and not any(
            e is not current and overlaps(e, current.end, ext_end) for e in events)
        result.update(
            status="busy",
            status_label="Gebucht",
            current=cur,
            headline=current.display_subject,
            subline=(f"Belegt bis {fmt_time(bu)}" if bu.date() == today
                     else f"Belegt bis {fmt_day(bu.date(), today)}, {fmt_time(bu)}"),
        )
    else:
        if nxt and nxt.start.astimezone(tz).date() == today:
            subline = f"Frei bis {fmt_time(nxt.start.astimezone(tz))}"
            result["free_for"] = fmt_duration(nxt.start - now)
        else:
            subline = "Heute keine weiteren Termine"
        if nxt:
            result["free_minutes"] = int((nxt.start - floor_minute(now)).total_seconds() // 60)
        result.update(status="free", status_label="Verfügbar", headline="Verfügbar",
                      subline=subline, can_book=True)

    if nxt:
        n = _event_dict(nxt, tz, today)
        n["starts_in"] = f"in {fmt_duration(nxt.start - now)}"
        result["next"] = n

    return result


def day_view(events: list[Event], day: date, now: datetime, tz: ZoneInfo) -> dict:
    """Events of one day for the calendar screen, positioned in minutes since midnight."""
    now = now.astimezone(tz)
    day_start = datetime(day.year, day.month, day.day, tzinfo=tz)
    day_end = day_start + timedelta(days=1)
    items = []
    for e in sorted(events, key=lambda e: (e.start, e.end)):
        if not overlaps(e, day_start, day_end):
            continue
        s = max(e.start, day_start).astimezone(tz)
        en = min(e.end, day_end).astimezone(tz)
        d = _event_dict(e, tz, now.date())
        d["start_min"] = 0 if e.is_all_day else (s - day_start).total_seconds() // 60
        d["end_min"] = 24 * 60 if e.is_all_day else (en - day_start).total_seconds() // 60
        d["is_now"] = e.start <= now < e.end
        items.append(d)
    return {
        "date": day.isoformat(),
        "label": f"{fmt_day(day, now.date())}, {fmt_long_date(day)}" if day - now.date() < timedelta(days=2)
                 else fmt_long_date(day),
        "now_min": (now - day_start).total_seconds() // 60 if now.date() == day else None,
        "events": items,
    }
