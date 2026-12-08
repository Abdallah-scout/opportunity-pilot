"""`oppilot gmail-auth`: sign in to Gmail once so drafts can be created. Only the gmail.compose scope is requested."""
from __future__ import annotations

import sys

NAME = "gmail-auth"
HELP = "Connect your Gmail account once (opens a browser). Needed only for Gmail drafts."


def add_arguments(p) -> None:
    pass


def run(args, cfg) -> int:
    from ..gmail import GmailError, authorize

    try:
        authorize(cfg)
    except GmailError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"Gmail is authorized. Token saved at {cfg['gmail']['token_file']}")
    print("oppilot only creates drafts. It never sends mail.")
    return 0
