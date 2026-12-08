"""Command line entry point: `oppilot <command>`. Commands are discovered from oppilot.commands."""
from __future__ import annotations

import argparse
import importlib
import pkgutil
import sys

from . import __version__, commands


def _load_commands():
    mods = []
    for m in pkgutil.iter_modules(commands.__path__):
        if not m.name.startswith("_"):
            mods.append(importlib.import_module(f"{commands.__name__}.{m.name}"))
    return sorted(mods, key=lambda mod: mod.NAME)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="oppilot", description="Find and track internships, capstone projects, jobs and master's programmes.")
    parser.add_argument("--version", action="version", version=f"oppilot {__version__}")
    parser.add_argument("-c", "--config", help="path to config.yaml (default: ./config.yaml or $OPPILOT_CONFIG)")
    sub = parser.add_subparsers(dest="command", required=True)
    table = {}
    for mod in _load_commands():
        p = sub.add_parser(mod.NAME, help=mod.HELP, description=mod.HELP)
        mod.add_arguments(p)
        table[mod.NAME] = mod
    args = parser.parse_args(argv)
    mod = table[args.command]
    cfg = None
    if getattr(mod, "NEEDS_CONFIG", True):
        from .config import ConfigError, load
        try:
            cfg = load(args.config)
        except ConfigError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        from .goals import apply_goal
        apply_goal(cfg)  # a chosen goal (pfe, internship, masters, job) decides search.kinds
    return int(mod.run(args, cfg) or 0)


if __name__ == "__main__":
    sys.exit(main())
