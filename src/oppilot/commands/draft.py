"""`oppilot draft`: write application drafts. Nothing is ever sent."""
from __future__ import annotations

import sys

NAME = "draft"
HELP = "Write application drafts (saved in output/drafts). Optional: also create Gmail drafts. Never sends."


def add_arguments(p) -> None:
    p.add_argument("--uid", help="draft one offer by its uid, for example pfe:123")
    p.add_argument("--top", type=int, help="draft the N best new offers, ignoring drafting.min_score")
    p.add_argument("--print", dest="print_only", action="store_true",
                   help="print the drafts instead of saving them (no status change, no Gmail)")
    p.add_argument("--gmail", action="store_true", help="also create Gmail drafts (needs docs/GMAIL.md setup)")


def run(args, cfg) -> int:
    from ..drafting import draft_records, eligible, render
    from ..store import open_store

    if args.print_only and args.gmail:
        print("error: use either --print or --gmail, not both", file=sys.stderr)
        return 2
    store = open_store(cfg)
    if args.uid:
        rec = store.get(args.uid)
        if rec is None:
            print(f"error: no offer with uid {args.uid!r}", file=sys.stderr)
            return 1
        records = [rec]
    elif args.top is not None:
        records = store.query(status="new", limit=args.top)
    else:
        records = eligible(cfg, store)

    drafts = draft_records(cfg, store, records, gmail=True if args.gmail else None, save=not args.print_only)
    if args.print_only:
        for d in drafts:
            print(render(d))
            print("-" * 60)
    else:
        for d in drafts:
            where = "no address on the offer" if not d.to else d.to
            print(f"drafted {d.uid} ({d.method}) -> {where}")
            print(f"  file: {_path_for(cfg, d.uid)}")
            for w in d.warnings:
                print(f"  warning: {w}")
    if not drafts:
        print("No drafts written. Use --uid or --top, or check drafting.min_score in config.yaml.")
    return 0


def _path_for(cfg, uid):
    from ..drafting import draft_path
    return draft_path(cfg, uid)
