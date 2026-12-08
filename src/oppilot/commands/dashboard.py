"""`oppilot dashboard`: open a local web page (127.0.0.1 only) to set up the profile, search and track applications."""
from __future__ import annotations

import os
import sys
from pathlib import Path

NAME = "dashboard"
HELP = "Open the local web dashboard on 127.0.0.1: profile, destination, search, applications and daily run."
NEEDS_CONFIG = False  # the dashboard loads config.yaml itself and works before it exists


def add_arguments(p) -> None:
    p.add_argument("--port", type=int, default=8765, help="port on 127.0.0.1 (default 8765; 0 picks a free one)")
    p.add_argument("--no-browser", action="store_true", help="do not open a browser window")


def config_path_for(explicit: str | None) -> Path:
    """The config file the dashboard reads and writes: -c, then $OPPILOT_CONFIG, then ./config.yaml."""
    for candidate in (explicit, os.environ.get("OPPILOT_CONFIG")):
        if candidate:
            return Path(candidate).expanduser().resolve()
    return (Path.cwd() / "config.yaml").resolve()


def run(args, cfg) -> int:
    from ..dashboard.server import serve

    if not 0 <= args.port <= 65535:
        print("error: --port must be a number from 0 to 65535", file=sys.stderr)
        return 2
    return serve(config_path_for(args.config), port=args.port, open_browser=not args.no_browser)
