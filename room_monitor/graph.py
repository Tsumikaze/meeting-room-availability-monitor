"""Minimal Microsoft Graph client (app-only / client-credentials flow)."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from urllib.parse import quote

import requests

from .status import Event

log = logging.getLogger(__name__)

GRAPH = "https://graph.microsoft.com/v1.0"


class GraphError(RuntimeError):
    pass


class GraphClient:
    def __init__(self, tenant_id: str, client_id: str, client_secret: str, timeout: float = 15):
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.client_secret = client_secret
        self.timeout = timeout
        self._token: str | None = None
        self._token_expires = 0.0
        self.session = requests.Session()

    def _get_token(self) -> str:
        if self._token and time.time() < self._token_expires - 120:
            return self._token
        resp = self.session.post(
            f"https://login.microsoftonline.com/{self.tenant_id}/oauth2/v2.0/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "scope": "https://graph.microsoft.com/.default",
            },
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            raise GraphError(f"Token request failed ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        self._token = data["access_token"]
        self._token_expires = time.time() + int(data.get("expires_in", 3600))
        return self._token

    def get_events(self, mailbox: str, start: datetime, end: datetime, tz: ZoneInfo) -> list[Event]:
        """Return all (non-cancelled, non-free) events in [start, end) of the mailbox's calendar."""
        url = f"{GRAPH}/users/{quote(mailbox)}/calendarView"
        params = {
            "startDateTime": start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "endDateTime": end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "$select": "subject,start,end,organizer,isAllDay,isCancelled,showAs,sensitivity,attendees",
            "$orderby": "start/dateTime",
            "$top": "100",
        }
        headers = {
            "Authorization": f"Bearer {self._get_token()}",
            "Prefer": 'outlook.timezone="UTC"',
        }
        events: list[Event] = []
        while url:
            resp = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
            if resp.status_code == 401:
                self._token = None  # force refresh next time
            if resp.status_code != 200:
                raise GraphError(f"calendarView failed ({resp.status_code}): {resp.text[:300]}")
            data = resp.json()
            for item in data.get("value", []):
                ev = _parse_event(item, tz)
                if ev:
                    events.append(ev)
            url = data.get("@odata.nextLink")
            params = None  # nextLink already contains the query
        return events


def _parse_dt(obj: dict, all_day: bool, tz: ZoneInfo) -> datetime:
    # With Prefer: outlook.timezone="UTC" Graph returns e.g. "2026-12-03T09:00:00.0000000".
    # All-day events are "floating" dates: midnight in the room's local time zone.
    raw = datetime.fromisoformat(obj["dateTime"].split(".")[0])
    if all_day:
        return raw.replace(hour=0, minute=0, second=0, tzinfo=tz)
    return raw.replace(tzinfo=timezone.utc)


def _parse_event(item: dict, tz: ZoneInfo) -> Event | None:
    if item.get("isCancelled"):
        return None
    if item.get("showAs") == "free":
        return None
    organizer = (item.get("organizer") or {}).get("emailAddress") or {}
    attendees = [
        a for a in item.get("attendees") or []
        if (a.get("type") or "").lower() != "resource"
    ]
    all_day = bool(item.get("isAllDay"))
    return Event(
        subject=item.get("subject") or "",
        start=_parse_dt(item["start"], all_day, tz),
        end=_parse_dt(item["end"], all_day, tz),
        organizer=organizer.get("name") or organizer.get("address") or "",
        is_all_day=all_day,
        is_private=(item.get("sensitivity") or "normal").lower() in ("private", "confidential"),
        attendee_count=len(attendees),
    )
