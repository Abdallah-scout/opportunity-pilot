"""`oppilot sources`: list the registered sources with their enabled state, homepage and allowed domains."""
from __future__ import annotations

import sys

from ..config import ConfigError, load
from ..sources import all_sources

NAME = "sources"
HELP = "List the registered sources: enabled state, homepage and the domains each may contact."
NEEDS_CONFIG = False


def add_arguments(p) -> None:
    p.add_argument("--markdown", action="store_true", help="print a Markdown table (for docs/SOURCES.md)")


def _config_or_defaults(path: str | None) -> dict:
    try:
        return load(path)
    except ConfigError as e:
        print(f"note: {e} Showing defaults.", file=sys.stderr)
        return load(data={})


def _markdown(registry: dict) -> str:
    lines = ["| Source | Key | Kinds | Domains | On by default |", "|---|---|---|---|---|"]
    for name, cls in registry.items():
        title = (cls.title or name).replace("|", "\\|")
        source = f"[{title}]({cls.homepage})" if cls.homepage else title
        kinds = ", ".join(cls.kinds) or "-"
        domains = ", ".join(cls.domains) or "-"
        on = "yes" if cls.enabled_by_default else "no"
        lines.append(f"| {source} | `{name}` | {kinds} | {domains} | {on} |")
    return "\n".join(lines)


def run(args, cfg) -> int:
    registry = all_sources()
    if args.markdown:
        print(_markdown(registry))
        return 0
    if not registry:
        print("No sources registered.")
        return 0
    cfg = _config_or_defaults(args.config)
    rows = []
    for name, cls in registry.items():
        enabled = bool((cfg.get("sources") or {}).get(name, {}).get("enabled"))
        rows.append((name, "yes" if enabled else "no", cls.title or name, cls.homepage or "-",
                     ", ".join(cls.domains) or "-"))
    width = max(len(r[0]) for r in rows)
    print(f"{'KEY':<{width}}  ON   TITLE / HOMEPAGE / ALLOWED DOMAINS")
    for name, on, title, homepage, domains in rows:
        print(f"{name:<{width}}  {on:<3}  {title} | {homepage} | {domains}")
    return 0
