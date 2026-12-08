"""`oppilot doctor`: check Python, config.yaml, the profile, the CV, the gmail extra and git ignore rules.

Prints one OK or WARN line per check. It works without a config file (it then checks the defaults).
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

from ..config import ConfigError, find_config, load

NAME = "doctor"
HELP = "Check Python, config.yaml, the profile, the CV, the gmail extra and that private data is git-ignored."
NEEDS_CONFIG = False

PROFILE_FIELDS = ("name", "email", "phone", "school", "degree", "graduation", "nationality", "languages",
                  "skills", "summary", "availability")
GMAIL_MODULES = ("googleapiclient", "google_auth_oauthlib")


def add_arguments(p) -> None:
    pass


def _git(root: Path, *args: str):
    """Run git in root. Returns None when git is not installed."""
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return None


def run(args, cfg) -> int:
    lines: list[tuple[bool, str]] = []

    def check(ok: bool, label: str, detail: str) -> None:
        lines.append((ok, f"{label}: {detail}"))

    version = sys.version_info
    check(version >= (3, 10), "python", f"{version.major}.{version.minor}.{version.micro}"
          + ("" if version >= (3, 10) else " (oppilot needs 3.10 or newer)"))

    cfg_file: Path | None = None
    try:
        cfg_file = find_config(args.config)
    except ConfigError as exc:
        check(False, "config", str(exc))
        cfg = load(data={})
    else:
        try:
            cfg = load(args.config)
            check(True, "config", str(cfg_file))
        except ConfigError as exc:
            check(False, "config", f"cannot be read: {exc}")
            cfg = load(data={})

    profile = cfg["profile"]
    empty = [name for name in PROFILE_FIELDS if not profile.get(name)]
    check(not empty, "profile", "main fields filled" if not empty else f"empty fields: {', '.join(empty)}")

    cv = profile.get("cv_path") or ""
    if not cv:
        check(False, "cv", "profile.cv_path is not set")
    elif Path(cv).is_file():
        check(True, "cv", cv)
    else:
        check(False, "cv", f"not found at {cv}")

    if cfg["gmail"]["enabled"]:
        missing = [m for m in GMAIL_MODULES if importlib.util.find_spec(m) is None]
        if missing:
            check(False, "gmail extra", f"missing {', '.join(missing)}; run pip install 'opportunity-pilot[gmail]'")
        else:
            check(True, "gmail extra", "installed")
    else:
        check(True, "gmail extra", "gmail is disabled, not needed")

    root = Path(cfg["_root"])
    inside = _git(root, "rev-parse", "--is-inside-work-tree")
    if inside is None:
        check(True, "git ignore", "git is not installed, skipped")
    elif inside.returncode != 0:
        check(True, "git ignore", "not inside a git repository, skipped")
    else:
        private_rel = os.path.relpath(cfg["paths"]["private"], root) + "/"
        for target in (cfg_file.name if cfg_file else "config.yaml", private_rel):
            res = _git(root, "check-ignore", "-q", "--no-index", "--", target)
            if res is None:
                check(True, "git ignore", "git is not installed, skipped")
            elif res.returncode == 0:
                check(True, "git ignore", f"{target} is git-ignored")
            elif res.returncode == 1:
                check(False, "git ignore", f"{target} is NOT git-ignored; add it to .gitignore")
            else:
                check(False, "git ignore", f"could not check {target}: {res.stderr.strip()}")

    for ok, text in lines:
        print(f"{'OK  ' if ok else 'WARN'} {text}")
    return 0
