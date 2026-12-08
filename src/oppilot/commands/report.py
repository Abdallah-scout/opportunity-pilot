"""`oppilot report`: regenerate output/report.html, report.md and opportunities.csv from the database."""
from __future__ import annotations

from ..report import write_reports
from ..store import open_store

NAME = "report"
HELP = "Regenerate output/report.html, output/report.md and output/opportunities.csv from the database."


def add_arguments(p) -> None:
    pass


def run(args, cfg) -> int:
    store = open_store(cfg)
    try:
        paths = write_reports(cfg, store, [])
    finally:
        store.close()
    for kind in ("html", "md", "csv"):
        print(f"{kind}: {paths[kind]}")
    return 0
