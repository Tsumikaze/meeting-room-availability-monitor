"""Loads config.toml (see config.example.toml)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Config:
    room_name: str
    mailbox: str
    tenant_id: str
    client_id: str
    client_secret: str
    timezone: str = "Europe/Berlin"
    poll_seconds: int = 60
    lookahead_days: int = 7
    host: str = "127.0.0.1"
    port: int = 8080
    demo: bool = False
    booking_enabled: bool = True
    booking_subject: str = "Spontanbesprechung"
    booking_max_minutes: int = 240


def load_config(path: str | os.PathLike) -> Config:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    room = data.get("room", {})
    graph = data.get("graph", {})
    server = data.get("server", {})
    booking = data.get("booking", {})
    demo = bool(data.get("demo", False))

    # The client secret may also come from the environment (e.g. systemd EnvironmentFile).
    secret = os.environ.get("GRAPH_CLIENT_SECRET") or graph.get("client_secret", "")

    cfg = Config(
        room_name=room.get("name", "Besprechungsraum"),
        mailbox=room.get("mailbox", ""),
        timezone=room.get("timezone", "Europe/Berlin"),
        tenant_id=graph.get("tenant_id", ""),
        client_id=graph.get("client_id", ""),
        client_secret=secret,
        poll_seconds=int(graph.get("poll_seconds", 60)),
        lookahead_days=int(graph.get("lookahead_days", 7)),
        host=server.get("host", "127.0.0.1"),
        port=int(server.get("port", 8080)),
        demo=demo,
        booking_enabled=bool(booking.get("enabled", True)),
        booking_subject=booking.get("subject", "Spontanbesprechung"),
        booking_max_minutes=int(booking.get("max_minutes", 240)),
    )
    if not cfg.demo:
        missing = [k for k in ("mailbox", "tenant_id", "client_id", "client_secret") if not getattr(cfg, k)]
        if missing:
            raise ValueError(f"config.toml: missing values: {', '.join(missing)} (or set demo = true)")
    return cfg
