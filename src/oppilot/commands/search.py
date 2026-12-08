"""`oppilot search`: fetch the enabled sources, score the offers and store them.

One failing source never stops the others: its error is printed on one line and the search carries on.
The helpers here (select_sources, search_sources, print_results, exit_code) are shared with `oppilot run`.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

from ..http import Http
from ..models import Opportunity
from ..scoring import score
from ..sources import all_sources
from ..store import Store, open_store

NAME = "search"
HELP = "Fetch the enabled sources, score the offers and store them (reports are written by `oppilot report`)."


@dataclass
class SourceResult:
    name: str
    total: int = 0                 # offers scored
    blocked: int = 0               # of those, offers with blockers
    skipped: int = 0               # items that could not be scored
    new_uids: list[str] = field(default_factory=list)
    error: str = ""                # one line, empty when the source worked


def add_arguments(p) -> None:
    p.add_argument("--source", action="append", dest="sources", metavar="NAME",
                   help="search only this source (repeatable); disabled sources are skipped")
    p.add_argument("--dry-run", action="store_true", help="fetch and score, but write nothing to the database")


def _describe(exc: BaseException) -> str:
    msg = " ".join(str(exc).split())[:200]
    return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__


def select_sources(cfg: dict, only: list[str] | None = None) -> tuple[list[tuple[str, type]], list[str], list[str]]:
    """Return (chosen (name, class) pairs, notes, unknown names) for the enabled sources, optionally filtered."""
    registry = all_sources()
    unknown = [n for n in only or [] if n not in registry]
    chosen: list[tuple[str, type]] = []
    notes: list[str] = []
    for name in (list(only) if only else list(registry)):
        if name not in registry:
            continue
        enabled = bool((cfg.get("sources") or {}).get(name, {}).get("enabled"))
        if enabled:
            chosen.append((name, registry[name]))
        elif only:
            notes.append(f"{name}: disabled in config, skipped")
    return chosen, notes, unknown


def search_sources(cfg: dict, store: Store | None, chosen: list[tuple[str, type]],
                   dry_run: bool = False) -> list[SourceResult]:
    """Fetch, score and (unless dry_run) store each source. dry_run only reports which offers are new."""
    results: list[SourceResult] = []
    for name, cls in chosen:
        res = SourceResult(name=name)
        try:
            http = Http(cls.domains, delay=float(cfg["http"]["delay"]), timeout=float(cfg["http"]["timeout"]))
            items: list[Opportunity] = []
            try:
                for opp in cls().fetch(http, cfg["sources"][name]):
                    items.append(opp)
            except Exception as exc:  # keep what was fetched before the failure
                res.error = _describe(exc)
            scored = []
            for opp in items:
                try:
                    scored.append((opp, score(opp, cfg)))
                except Exception:
                    res.skipped += 1
            res.total = len(scored)
            res.blocked = sum(1 for _, s in scored if s.blockers)
            if dry_run:
                fresh = [o.uid for o, _ in scored if store is None or store.get(o.uid) is None]
                res.new_uids = list(dict.fromkeys(fresh))
            else:
                res.new_uids = store.upsert(scored)
        except Exception as exc:
            res.error = _describe(exc)
        results.append(res)
    return results


def print_results(results: list[SourceResult]) -> None:
    for r in results:
        line = f"{r.name}: {r.total} offers, {len(r.new_uids)} new, {r.blocked} blocked"
        if r.skipped:
            line += f", {r.skipped} skipped"
        if r.error:
            line += f" | ERROR {r.error}"
        print(line)
    total = sum(r.total for r in results)
    new = sum(len(r.new_uids) for r in results)
    blocked = sum(r.blocked for r in results)
    failed = sum(1 for r in results if r.error)
    summary = f"Total: {total} offers, {new} new, {blocked} blocked from {len(results)} source(s)"
    if failed:
        summary += f", {failed} failed"
    print(summary)


def exit_code(results: list[SourceResult]) -> int:
    """1 only when every source that was tried failed."""
    return 1 if results and all(r.error for r in results) else 0


def _open_for(cfg: dict, dry_run: bool) -> Store | None:
    if not dry_run:
        return open_store(cfg)
    # Dry run: read an existing database to tell new offers from known ones, but never create one.
    db = Path(cfg["paths"]["data"]) / "oppilot.db"
    return Store(db) if db.exists() else None


def run(args, cfg) -> int:
    chosen, notes, unknown = select_sources(cfg, args.sources)
    if unknown:
        print(f"error: unknown source(s): {', '.join(unknown)} (see `oppilot sources`)", file=sys.stderr)
        return 2
    for note in notes:
        print(note)
    if not chosen:
        print("No enabled sources to search. Enable one under sources.<name>.enabled in config.yaml "
              "(see `oppilot sources`).")
        return 0
    store = _open_for(cfg, args.dry_run)
    try:
        results = search_sources(cfg, store, chosen, dry_run=args.dry_run)
    finally:
        if store is not None:
            store.close()
    print_results(results)
    if args.dry_run:
        print("Dry run: nothing was written to the database.")
    return exit_code(results)
