from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from room_monitor.config import Config
from room_monitor.demo import DemoCalendar
from room_monitor.server import BookingError, CalendarCache
from room_monitor.status import Event

TZ = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 12, 3, 9, 20, 30, tzinfo=TZ)


def make_cache(events, now=NOW, **cfg_kw):
    cal = DemoCalendar(TZ, now)
    cal._events = list(events)
    cfg = Config("Raum", "", "", "", "", demo=True, **cfg_kw)
    cache = CalendarCache(cfg, calendar=cal)
    cache.now = lambda: now
    cache.refresh()
    return cache, cal


BOARD = Event("Board Meeting", datetime(2026, 12, 3, 10, tzinfo=TZ), datetime(2026, 12, 3, 11, tzinfo=TZ),
              "Anna", id="b1")


def test_book_when_free():
    cache, cal = make_cache([BOARD])
    msg = cache.book(30)
    assert msg == "Raum gebucht bis 09:50 Uhr"
    s = cache.status()
    assert s["status"] == "busy"
    assert s["headline"] == "Spontanbesprechung"
    assert s["current"]["booked_here"] is True
    assert s["current"]["organizer"] == "Am Raum gebucht"


def test_book_until_next_meeting_exactly():
    cache, _ = make_cache([BOARD])
    assert cache.status()["free_minutes"] == 40
    cache.book(40)  # 09:20 - 10:00, touches but doesn't overlap the board meeting
    assert cache.status()["subline"] == "Belegt bis 11:00"


def test_book_conflict_rejected():
    cache, _ = make_cache([BOARD])
    with pytest.raises(BookingError, match="bereits belegt"):
        cache.book(60)


def test_book_while_busy_rejected():
    cache, _ = make_cache([BOARD], now=datetime(2026, 12, 3, 10, 15, tzinfo=TZ))
    assert cache.status()["can_book"] is False
    with pytest.raises(BookingError):
        cache.book(15)


def test_invalid_duration_and_disabled():
    cache, _ = make_cache([], booking_max_minutes=60)
    with pytest.raises(BookingError):
        cache.book(90)
    cache2, _ = make_cache([], booking_enabled=False)
    assert cache2.status()["can_book"] is False
    with pytest.raises(BookingError, match="deaktiviert"):
        cache2.book(15)


def test_end_only_panel_bookings():
    cache, _ = make_cache([BOARD], now=datetime(2026, 12, 3, 10, 15, tzinfo=TZ))
    with pytest.raises(BookingError, match="Nur am Display"):
        cache.end_current()


def test_extend_panel_booking_until_next_meeting():
    cache, cal = make_cache([BOARD])
    cache.book(15)  # 09:20 - 09:35
    assert cache.status()["current"]["can_extend"] is True
    assert cache.extend() == "Verlängert bis 09:50 Uhr"
    # Another 15 min would run into the 10:00 board meeting.
    assert cache.status()["current"]["can_extend"] is False
    with pytest.raises(BookingError, match="Verlängern nicht möglich"):
        cache.extend()
    assert [e.end for e in cal._events if e.booked_here] == [datetime(2026, 12, 3, 9, 50, tzinfo=TZ)]


def test_extend_blocked_by_next_meeting():
    cache, cal = make_cache([BOARD])
    cache.book(30)  # until 09:50
    assert cache.status()["current"]["can_extend"] is False
    with pytest.raises(BookingError, match="Verlängern nicht möglich"):
        cache.extend()


def test_end_frees_room():
    later = NOW + timedelta(minutes=10)
    cache, cal = make_cache([BOARD])
    cache.book(30)
    cache.now = lambda: later
    assert cache.end_current().startswith("Besprechung beendet")
    cache.refresh()
    assert cache.status()["status"] == "free"
