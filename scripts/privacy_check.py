#!/usr/bin/env python3
"""Privacy check: fail when the repository contains personal data.

Checks the files git tracks (or the paths given on the command line). Without git, every file under the
repo is checked, except .git, .venv and caches. Exit 0 when clean, 1 when something was found, 2 on bad usage.

Flags:
- email addresses other than example.com / example.org / example.net and known public service addresses
- phone numbers (examples such as +000 00 000 000 are allowed)
- .pdf files, .db files, .env files
- config.yaml (config.example.yaml is fine), anything under a private/ folder, top-level data/ or output/
- token and credential files, and key or token values written into a file

Findings print the file and line but never the value itself, so CI logs do not repeat personal data.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", "build", "dist", "node_modules"}
EXAMPLE_DOMAINS = ("example.com", "example.org", "example.net")
PUBLIC_SERVICE_EMAILS = {
    "git@github.com", "noreply@github.com", "noreply@anthropic.com", "noreply@google.com", "no-reply@google.com",
}
MAX_BYTES = 5 * 1024 * 1024
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
INTL_PHONE = re.compile(r"(?<![\w+])\+\d{1,3}(?:[ .()-]?\d){7,}")
LOCAL_PHONE = re.compile(r"(?<![\d.])0[1-9](?:[ .-]\d{2}){4}(?!\d)")
SECRET_VALUE = re.compile(r'"(?:refresh_token|client_secret|access_token)"\s*:\s*"[^"]{8,}"')
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
SECRET_FILE = re.compile(r"^(?:token|credentials|client_secret)[^/]*\.(?:json|pickle|pkl)$", re.I)

Finding = tuple[str, int, str]


def email_allowed(addr: str) -> bool:
    addr = addr.lower()
    if addr in PUBLIC_SERVICE_EMAILS:
        return True
    domain = addr.rsplit("@", 1)[1]
    if domain.endswith("users.noreply.github.com"):
        return True
    return any(domain == d or domain.endswith("." + d) for d in EXAMPLE_DOMAINS)


def phone_allowed(number: str) -> bool:
    digits = re.sub(r"\D", "", number)
    return digits.startswith("000") or set(digits) == {"0"}


def name_findings(rel: str, path: Path) -> list[Finding]:
    out: list[Finding] = []
    parts = Path(rel).parts
    suffix = path.suffix.lower()
    name = path.name
    if suffix == ".pdf":
        out.append((rel, 0, "PDF file: CVs and documents must stay on your computer"))
    if suffix in (".db", ".sqlite", ".sqlite3"):
        out.append((rel, 0, "database file: your local data must not be committed"))
    if name in (".env",) or name.lower() in ("config.yaml", "config.yml"):
        out.append((rel, 0, f"{name}: your private config file (config.example.yaml is fine)"))
    if SECRET_FILE.match(name) or name.lower().startswith(".env."):
        out.append((rel, 0, "credential or token file"))
    if "private" in parts[:-1]:
        out.append((rel, 0, "file inside a private/ folder"))
    if len(parts) > 1 and parts[0] in ("output", "data"):
        out.append((rel, 0, f"file inside top-level {parts[0]}/, which holds local results"))
    return out


def scan(path: Path, rel: str) -> list[Finding]:
    out = name_findings(rel, path)
    try:
        data = path.read_bytes()
    except OSError:
        return out
    if len(data) > MAX_BYTES or b"\0" in data[:8000]:
        return out  # binary or huge: name checks only
    text = data.decode("utf-8", errors="replace")
    for number, line in enumerate(text.splitlines(), 1):
        for m in EMAIL.finditer(line):
            if not email_allowed(m.group(0)):
                out.append((rel, number, "email address that is not an example or public service address (value hidden)"))
        for pat in (INTL_PHONE, LOCAL_PHONE):
            for m in pat.finditer(line):
                if not phone_allowed(m.group(0)):
                    out.append((rel, number, "phone number (value hidden)"))
        if SECRET_VALUE.search(line) or PRIVATE_KEY.search(line):
            out.append((rel, number, "key or token value written into a file (value hidden)"))
    return out


def tracked_files() -> list[Path] | None:
    try:
        res = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    names = res.stdout.decode("utf-8", errors="replace").split("\0")
    return [REPO / n for n in names if n]


def walked_files() -> list[Path]:
    found: list[Path] = []
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.endswith(".egg-info")]
        found += [Path(root) / f for f in files]
    return found


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO).as_posix()
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fail if tracked files contain personal data.")
    ap.add_argument("paths", nargs="*", help="files to check (default: every file git tracks)")
    args = ap.parse_args(argv)
    if args.paths:
        files = [Path(p) for p in args.paths]
    else:
        files = tracked_files()
        if files is None:
            print("note: git is not available here, so every file in the repo is checked, including ignored ones")
            files = walked_files()
    findings: list[Finding] = []
    checked = 0
    for f in files:
        if not f.is_file():
            continue
        checked += 1
        findings += scan(f, _rel(f))
    for rel, line, msg in findings:
        print(f"{rel}:{line}: {msg}")
    if findings:
        print(f"privacy check FAILED: {len(findings)} finding(s) in {checked} files")
        return 1
    print(f"privacy check passed: {checked} files checked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
