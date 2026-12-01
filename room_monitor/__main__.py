"""Entry point: python3 -m room_monitor [--config config.toml] [--demo] [--check]"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import load_config
from .server import CalendarCache, serve


def main() -> int:
    p = argparse.ArgumentParser(description="Meeting room availability display")
    p.add_argument("--config", default="config.toml")
    p.add_argument("--demo", action="store_true", help="use fake events, no Microsoft 365 needed")
    p.add_argument("--check", action="store_true", help="fetch the calendar once, print status and exit")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        cfg = load_config(args.config)
    except FileNotFoundError:
        if not args.demo:
            print(f"Config file not found: {args.config} (copy config.example.toml)", file=sys.stderr)
            return 2
        from .config import Config
        cfg = Config("Besprechungsraum", "", "", "", "", demo=True)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.demo:
        cfg.demo = True

    if args.check:
        cache = CalendarCache(cfg)
        cache.refresh()
        print(json.dumps(cache.status(), ensure_ascii=False, indent=2))
        return 1 if cache.status().get("error") else 0

    serve(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
