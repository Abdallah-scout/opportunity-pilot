"""`oppilot mark`: set the status of one offer, with an optional note. Every change is logged as an event."""
from __future__ import annotations

import sys

from ..store import STATUSES, open_store

NAME = "mark"
HELP = "Set the status of one offer by uid, e.g. `oppilot mark pfe:123 applied --note \"sent CV\"`."


def add_arguments(p) -> None:
    p.add_argument("uid", help="offer id as shown by `oppilot list`")
    p.add_argument("status", choices=STATUSES)
    p.add_argument("--note", default="", help="free text kept with the offer")


def run(args, cfg) -> int:
    store = open_store(cfg)
    try:
        rec = store.get(args.uid)
        if rec is None:
            print(f"error: no offer with uid {args.uid!r} (see `oppilot list`)", file=sys.stderr)
            return 1
        store.set_status(args.uid, args.status, args.note)
    finally:
        store.close()
    print(f"{args.uid}: {rec.status} -> {args.status}")
    return 0
