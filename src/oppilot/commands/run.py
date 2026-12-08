"""`oppilot run`: search the enabled sources, write the reports, then draft new offers if drafting.auto is on."""
from __future__ import annotations

from ..report import write_reports
from ..store import open_store
from .search import exit_code, print_results, search_sources, select_sources

NAME = "run"
HELP = "Full pass: search the enabled sources, write the reports, and draft if drafting.auto is on."


def add_arguments(p) -> None:
    pass


def _draft(cfg: dict, store) -> None:
    try:
        from oppilot.drafting import draft_new
    except ImportError as exc:
        print(f"drafting: skipped, the drafting module is not available ({exc})")
        return
    try:
        count = draft_new(cfg, store)
        print(f"drafting: {count} draft(s) prepared in {cfg['paths']['output']}/drafts")
    except Exception as exc:  # a drafting problem must not hide the search results
        print(f"drafting: error: {type(exc).__name__}: {exc}")


def run(args, cfg) -> int:
    store = open_store(cfg)
    try:
        chosen, _, _ = select_sources(cfg)
        results = []
        if chosen:
            results = search_sources(cfg, store, chosen)
            print_results(results)
        else:
            print("No enabled sources to search (see `oppilot sources`).")
        new_uids = [uid for r in results for uid in r.new_uids]
        paths = write_reports(cfg, store, new_uids)
        print(f"report: {paths['html']}")
        print(f"markdown: {paths['md']}")
        print(f"csv: {paths['csv']}")
        if cfg["drafting"]["auto"]:
            _draft(cfg, store)
        return exit_code(results)
    finally:
        store.close()
