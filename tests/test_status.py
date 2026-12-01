from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from room_monitor.graph import _parse_event
from room_monitor.status import Event, compute_status, fmt_duration

TZ = ZoneInfo("Europe/Berlin")


def at(day, h, m=0):
    return datetime(2026, 12, day, h, m, tzinfo=TZ)


BOARD = Event("Board Meeting", at(3, 10), at(3, 11), "Anna Schmidt", attendee_count=6)


def test_busy_during_meeting():
    s = compute_status([BOARD], at(3, 10, 30), "Raum Alpen", TZ)
    assert s["status"] == "busy"
    assert s["status_label"] == "Gebucht"
    assert s["room_name"] == "Raum Alpen"
    assert s["headline"] == "Board Meeting"
    assert s["current"]["time_range"] == "10:00 – 11:00"
    assert s["current"]["organizer"] == "Anna Schmidt"
    assert s["current"]["remaining"] == "noch 30 Min."
    assert s["current"]["progress"] == 0.5
    assert s["subline"] == "Belegt bis 11:00"


def test_free_before_meeting():
    s = compute_status([BOARD], at(3, 9, 15), "Raum", TZ)
    assert s["status"] == "free"
    assert s["status_label"] == "Verfügbar"
    assert s["subline"] == "Frei bis 10:00"
    assert s["free_for"] == "45 Min."
    assert s["free_minutes"] == 45
    assert s["can_book"] is True
    assert s["next"]["subject"] == "Board Meeting"
    assert s["next"]["starts_in"] == "in 45 Min."
    assert s["next"]["day_label"] == "Heute"


def test_free_after_meeting_end_is_exclusive():
    s = compute_status([BOARD], at(3, 11), "Raum", TZ)
    assert s["status"] == "free"
    assert s["next"] is None
    assert s["subline"] == "Heute keine weiteren Termine"


def test_other_day_does_not_block():
    s = compute_status([BOARD], at(2, 10, 30), "Raum", TZ)
    assert s["status"] == "free"
    assert s["subline"] == "Heute keine weiteren Termine"
    assert s["next"]["day_label"] == "Morgen"


def test_back_to_back_meetings_merge_busy_until():
    second = Event("Follow-up", at(3, 11), at(3, 12, 30))
    s = compute_status([BOARD, second], at(3, 10, 30), "Raum", TZ)
    assert s["subline"] == "Belegt bis 12:30"
    assert s["next"]["subject"] == "Follow-up"


def test_private_meeting_hides_details():
    ev = Event("Gehaltsgespräch", at(3, 14), at(3, 15), "Chef", is_private=True)
    s = compute_status([ev], at(3, 14, 5), "Raum", TZ)
    assert s["headline"] == "Privater Termin"
    assert s["current"]["organizer"] == ""


def test_today_agenda_list():
    evs = [BOARD,
           Event("A", at(3, 12), at(3, 13)),
           Event("B", at(3, 14), at(3, 15)),
           Event("Tomorrow", at(4, 9), at(4, 10))]
    s = compute_status(evs, at(3, 8), "Raum", TZ)
    assert [e["subject"] for e in s["today"]] == ["Board Meeting", "A", "B"]


def test_durations():
    assert fmt_duration(timedelta(minutes=5)) == "5 Min."
    assert fmt_duration(timedelta(hours=1)) == "1 Std."
    assert fmt_duration(timedelta(hours=2, minutes=5)) == "2 Std. 5 Min."
    assert fmt_duration(timedelta(seconds=30)) == "1 Min."


def test_parse_graph_event_utc_to_local():
    item = {
        "subject": "Board Meeting",
        "start": {"dateTime": "2026-12-03T09:00:00.0000000", "timeZone": "UTC"},
        "end": {"dateTime": "2026-12-03T10:00:00.0000000", "timeZone": "UTC"},
        "organizer": {"emailAddress": {"name": "Anna Schmidt", "address": "anna@example.com"}},
        "isAllDay": False, "isCancelled": False, "showAs": "busy", "sensitivity": "normal",
        "attendees": [{"type": "required"}, {"type": "resource"}],
    }
    ev = _parse_event(item, TZ)
    # 09:00 UTC == 10:00 in Berlin (CET, winter)
    assert ev.start.astimezone(TZ).hour == 10
    assert ev.start.tzinfo == timezone.utc
    assert ev.attendee_count == 1  # the room itself is not counted
    s = compute_status([ev], at(3, 10, 15), "Raum", TZ)
    assert s["status_label"] == "Gebucht"
    assert s["current"]["time_range"] == "10:00 – 11:00"


def test_cancelled_and_free_events_ignored():
    base = {"subject": "x", "start": {"dateTime": "2026-12-03T09:00:00"},
            "end": {"dateTime": "2026-12-03T10:00:00"}}
    assert _parse_event({**base, "isCancelled": True}, TZ) is None
    assert _parse_event({**base, "showAs": "free"}, TZ) is None


def test_all_day_event():
    item = {"subject": "Workshop", "isAllDay": True,
            "start": {"dateTime": "2026-12-03T00:00:00.0000000"},
            "end": {"dateTime": "2026-12-04T00:00:00.0000000"}}
    ev = _parse_event(item, TZ)
    s = compute_status([ev], at(3, 16), "Raum", TZ)
    assert s["status"] == "busy"
    assert s["current"]["time_range"] == "Ganztägig"


def test_day_view_positions_events():
    from room_monitor.status import day_view
    from datetime import date
    v = day_view([BOARD, Event("Tomorrow", at(4, 9), at(4, 10))], date(2026, 12, 3), at(3, 10, 30), TZ)
    assert [e["subject"] for e in v["events"]] == ["Board Meeting"]
    assert v["events"][0]["start_min"] == 600 and v["events"][0]["end_min"] == 660
    assert v["events"][0]["is_now"] is True
    assert v["now_min"] == 630
    assert v["label"] == "Heute, Donnerstag, 3. Dezember"


def test_panel_category_marks_booked_here():
    item = {"subject": "Spontanbesprechung", "categories": ["Raumanzeige"], "id": "abc",
            "start": {"dateTime": "2026-12-03T09:00:00"}, "end": {"dateTime": "2026-12-03T09:30:00"}}
    ev = _parse_event(item, TZ)
    assert ev.booked_here and ev.id == "abc"
