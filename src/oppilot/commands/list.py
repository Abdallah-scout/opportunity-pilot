"""`oppilot list`: print stored offers as a compact table (blocked offers are left out)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..store import STATUSES, open_store

NAME = "list"
HELP = "Print stored offers as a compact table, best score first."


def add_arguments(p) -> None:
    p.add_argument("--status", choices=STATUSES, help="only offers with this status")
    p.add_argument("--min-score", type=int, dest="min_score", metavar="N", help="only offers scoring at least N")
    p.add_argument("--new", action="store_true", help="only offers first seen in the last 24 hours")
    p.add_argument("--limit", type=int, default=25, help="maximum rows (default 25)")


def _clip(text: str, width: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= width else text[: width - 3] + "..."


def run(args, cfg) -> int:
    new_since = None
    if args.new:
        new_since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    store = open_store(cfg)
    try:
        records = store.query(status=args.status, min_score=args.min_score, new_since=new_since, limit=args.limit)
    finally:
        store.close()
    if not records:
        print("No matching offers.")
        return 0
    print(f"{'SCORE':>5}  {'STATUS':<11}  {'KIND':<10}  {'DEADLINE':<10}  {'TITLE':<50}  {'ORGANISATION':<22}  UID")
    for r in records:
        o = r.opp
        print(f"{r.score:>5}  {r.status:<11}  {_clip(o.kind, 10):<10}  {(o.deadline or '-'):<10}  "
              f"{_clip(o.title, 50):<50}  {_clip(o.org, 22):<22}  {o.uid}")
    return 0
