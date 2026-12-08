"""`oppilot schedule install|remove|show [--time HH:MM]`: run the search every day."""
from __future__ import annotations

import sys

NAME = "schedule"
HELP = "Run the search every day automatically: install, remove or show the schedule."
NEEDS_CONFIG = False  # remove does not need a config; install and show load it themselves


def add_arguments(p) -> None:
    p.add_argument("action", choices=["install", "remove", "show"])
    p.add_argument("--time", help="daily time HH:MM (default: schedule.time in config.yaml, 08:00)")


def run(args, cfg) -> int:
    from ..config import ConfigError, find_config, load
    from ..schedule import ScheduleError, install, parse_time, remove, show

    if args.action == "remove":
        print(remove())
        return 0
    try:
        if cfg is None:
            cfg = load(args.config)
        hour, minute = parse_time(args.time or cfg["schedule"]["time"])
        config_path = find_config(args.config)
        workdir = cfg["_root"]
        if args.action == "show":
            print(show(config_path, workdir, hour, minute))
        else:
            print(install(config_path, workdir, hour, minute))
    except (ValueError, ConfigError, ScheduleError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0
