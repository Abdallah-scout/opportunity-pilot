"""Local web dashboard for oppilot (`oppilot dashboard`): a single-page app and a JSON API on 127.0.0.1.

The page lives in static/ (index.html, app.js, style.css). The server uses only the standard library. The API
calls the same modules as the command line (config, store, scoring, commands.search, drafting, gmail, schedule),
so the dashboard and the commands always agree.

Security (see docs/DASHBOARD.md):
- Only 127.0.0.1 is bound. Every request must send Host 127.0.0.1:<port> or localhost:<port>, which blocks DNS rebinding.
- Every POST must send the X-Oppilot-Token header. The token is random for each run and is written only into index.html.
- A POST that carries an Origin header must come from this dashboard's own address.
- Identity documents go to private/identity.yaml (mode 0600). They never go into config.yaml, drafts, reports, logs or
  list responses. GET /api/identity returns masked values; only POST /api/identity/copy returns one full value.
- Errors are JSON: {"error": "..."}. Every response is no-store and carries a strict Content-Security-Policy.
"""
from __future__ import annotations

import hmac
import html
import json
import math
import os
import re
import secrets
import socketserver
import subprocess
import sys
import threading
import webbrowser
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

from .. import __version__
from .. import schedule as schedule_mod
from ..commands.init import example_path
from ..commands.search import SourceResult, search_sources, select_sources
from ..config import ConfigError
from ..config import load as load_config_file
from ..drafting import DraftError, build_draft
from ..goals import EMPLOYMENT, GOAL_LABELS, GOALS, apply_goal, clean_employment
from ..models import KINDS
from ..sources import all_sources
from ..store import STATUSES, Record, open_store

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
TOKEN_HEADER = "X-Oppilot-Token"
TOKEN_PLACEHOLDER = "__OPPILOT_TOKEN__"
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_FILES = {
    "app.js": "application/javascript; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
MAX_JSON_BYTES = 256 * 1024
MAX_CV_BYTES = 5 * 1024 * 1024
RECENT_HOURS = 24
MAX_EVENTS = 15
LANGUAGE_LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2", "Native")
LOCATION_SUGGESTIONS = ("Tunisia", "France", "Germany", "Canada", "United Arab Emirates", "Qatar", "Bahrain",
                        "Saudi Arabia", "Remote")
IDENTITY_FIELDS = (
    ("passport_number", "Passport number"),
    ("passport_expiry", "Passport expiry date"),
    ("cin", "CIN (national ID number)"),
)
IDENTITY_KEYS = tuple(key for key, _ in IDENTITY_FIELDS)
IDENTITY_NOTE = ("Stored only on this computer, in private/identity.yaml. Used only when you copy it into an "
                 "application form yourself.")
# Profile text fields: config key -> (label for messages, maximum length). Each is one line.
PROFILE_LINE_FIELDS = {
    "name": ("Name", 120),
    "email": ("Email", 254),
    "phone": ("Phone", 40),
    "school": ("School", 160),
    "degree": ("Degree or field", 160),
    "nationality": ("Nationality", 80),
    "github": ("GitHub", 200),
    "linkedin": ("LinkedIn", 200),
    "availability": ("Availability", 120),
}
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+?[0-9 ().\-]{4,40}")
MONTH_RE = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")
IDENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 /-]{2,29}")


class ApiError(Exception):
    """A request failed. The message is shown to the user as it is."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


# ---- small helpers ------------------------------------------------------------------------------
def _text(value: object, label: str, limit: int) -> str:
    """One line of text: whitespace collapsed, empty when missing, refused when too long or not text."""
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ApiError(400, f"{label} must be text.")
    text = " ".join(str(value).split())
    if len(text) > limit:
        raise ApiError(400, f"{label} is too long (at most {limit} characters).")
    return text


def _text_list(value: object, label: str, max_items: int, item_limit: int) -> list[str]:
    """A list of short texts. Blank entries and case-insensitive repeats are dropped."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ApiError(400, f"{label} must be a list.")
    out: list[str] = []
    seen: set[str] = set()
    for raw in value:
        item = _text(raw, label, item_limit)
        if not item or item.lower() in seen:
            continue
        seen.add(item.lower())
        out.append(item)
    if len(out) > max_items:
        raise ApiError(400, f"{label}: at most {max_items} entries.")
    return out


def _number(value: object, label: str) -> float | None:
    """An optional GPA or scale: a number above 0 and at most 100. A comma decimal is accepted."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        number = float(str(value).strip().replace(",", "."))
    except ValueError:
        raise ApiError(400, f"{label} must be a number, for example 16.2.") from None
    if not math.isfinite(number) or not 0 < number <= 100:
        raise ApiError(400, f"{label} must be a number above 0 and at most 100.")
    return round(number, 2)


def _int_param(value: object, label: str, low: int, high: int, default: int) -> int:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    try:
        number = int(str(value).strip())
    except ValueError:
        raise ApiError(400, f"{label} must be a whole number from {low} to {high}.") from None
    if not low <= number <= high:
        raise ApiError(400, f"{label} must be a whole number from {low} to {high}.")
    return number


def _flag(value: object, default: bool) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _safe_url(url: object) -> str:
    """Only http and https links are returned, so the page never links to anything else."""
    text = str(url or "").strip()
    parts = urlparse(text)
    return text if parts.scheme in ("http", "https") and parts.netloc else ""


def _since(hours: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")


def _num_text(value: object) -> str:
    if value is None or value == "":
        return ""
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return ""


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def mask_value(value: str) -> str:
    """Hide all but the last three characters. Values of three characters or fewer are fully hidden."""
    if not value:
        return ""
    if len(value) <= 3:
        return "•" * 3
    return "•" * (len(value) - 3) + value[-3:]


# ---- files --------------------------------------------------------------------------------------
def load_config(config_path: Path) -> dict:
    """Merged config. A missing config.yaml gives the defaults, rooted in its folder (nothing is read from the cwd)."""
    if config_path.is_file():
        return load_config_file(str(config_path))
    return load_config_file(path=str(config_path.parent), data={})


def _ensure_config(path: Path) -> None:
    """Create config.yaml from config.example.yaml when it is missing, as `oppilot init` does."""
    if path.is_file():
        return
    example = example_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(example.read_text(encoding="utf-8") if example else "{}\n", encoding="utf-8")


def _read_raw_config(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        raise ApiError(409, "config.yaml cannot be read. Fix it by hand, then try again.") from None
    if not isinstance(data, dict):
        raise ApiError(409, "config.yaml must hold settings at the top level. Fix it by hand, then try again.")
    return data


def _write_raw_config(path: Path, data: dict) -> None:
    """Write the settings back. Keys the dashboard does not manage are kept. Comments are not kept."""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("# Saved by `oppilot dashboard`. Comments from the earlier version are not kept.\n" + body,
                   encoding="utf-8")
    os.replace(tmp, path)


def _section(raw: dict, key: str) -> dict:
    value = raw.get(key)
    if not isinstance(value, dict):
        value = {}
        raw[key] = value
    return value


def _write_private(path: Path, payload: bytes) -> None:
    """Write a file readable by this user only (mode 0600), replacing any earlier copy in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    os.replace(tmp, path)


def _private_dir(cfg: dict) -> Path:
    return Path(cfg["paths"]["private"])


def identity_path(cfg: dict) -> Path:
    return _private_dir(cfg) / "identity.yaml"


def cv_path(cfg: dict) -> Path:
    return _private_dir(cfg) / "cv.pdf"


def _read_identity(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        raise ApiError(409, "private/identity.yaml cannot be read. Remove that file to start again.") from None
    if not isinstance(data, dict):
        return {}
    return {key: str(data[key]) for key in IDENTITY_KEYS if data.get(key) not in (None, "")}


def _write_identity(path: Path, data: dict) -> None:
    if not data:
        if path.exists():
            path.unlink()
        return
    _write_private(path, yaml.safe_dump(data, allow_unicode=True, sort_keys=True,
                                        default_flow_style=False).encode("utf-8"))


def _identity_value(key: str, text: str) -> str:
    label = dict(IDENTITY_FIELDS)[key]
    if key == "passport_expiry":
        try:
            return date.fromisoformat(text).isoformat()
        except ValueError:
            raise ApiError(400, "Passport expiry must be a date, for example 2030-01-31.") from None
    if not IDENT_RE.fullmatch(text):
        raise ApiError(400, f"{label} may only use letters, digits, spaces, dashes and slashes "
                            "(3 to 30 characters).")
    return text


def identity_view(path: Path) -> dict:
    """Masked values only. The full value leaves the server only through POST /api/identity/copy."""
    data = _read_identity(path)
    return {
        "note": IDENTITY_NOTE,
        "fields": [{"key": key, "label": label, "set": key in data, "masked": mask_value(data.get(key, ""))}
                   for key, label in IDENTITY_FIELDS],
    }


# ---- profile ------------------------------------------------------------------------------------
def _languages(value: object) -> dict:
    if value is None:
        return {}
    if not isinstance(value, list):
        raise ApiError(400, "Languages must be a list of rows.")
    if len(value) > 20:
        raise ApiError(400, "Languages: at most 20 rows.")
    out: dict[str, str] = {}
    seen: set[str] = set()
    for row in value:
        if not isinstance(row, dict):
            raise ApiError(400, "Each language row needs a language and a level.")
        name = _text(row.get("language"), "Language", 60)
        level = _text(row.get("level"), "Level", 10)
        if not name and not level:
            continue
        if not name:
            raise ApiError(400, "Each language row needs a language name.")
        if level not in LANGUAGE_LEVELS:
            raise ApiError(400, f"Choose a level for {name}: {', '.join(LANGUAGE_LEVELS)}.")
        if name.lower() in seen:
            raise ApiError(400, f"{name} is listed twice.")
        seen.add(name.lower())
        out[name] = level
    return out


def clean_profile(body: dict) -> dict:
    """Validate the profile form. Returns the values to store under profile in config.yaml."""
    values: dict = {}
    for key, (label, limit) in PROFILE_LINE_FIELDS.items():
        values[key] = _text(body.get(key), label, limit)
    if values["email"] and not EMAIL_RE.fullmatch(values["email"]):
        raise ApiError(400, "Email does not look like an email address, for example jane@example.com.")
    if values["phone"] and not PHONE_RE.fullmatch(values["phone"]):
        raise ApiError(400, "Phone may only contain digits, spaces, + ( ) . and -.")
    graduation = _text(body.get("graduation"), "Graduation month", 7)
    if graduation and not MONTH_RE.fullmatch(graduation):
        raise ApiError(400, "Graduation month must look like 2028-06.")
    values["graduation"] = graduation
    values["summary"] = _text(body.get("summary"), "Summary", 600)
    values["languages"] = _languages(body.get("languages"))
    values["skills"] = _text_list(body.get("skills"), "Skills", 60, 40)
    gpa = _number(body.get("gpa"), "GPA")
    scale = _number(body.get("gpa_scale"), "GPA scale")
    if (gpa is None) != (scale is None):
        raise ApiError(400, "Fill in both the GPA and its scale, or leave both empty.")
    if gpa is not None and scale is not None and gpa > scale:
        raise ApiError(400, "The GPA cannot be higher than its scale.")
    values["gpa"] = "" if gpa is None else gpa
    values["gpa_scale"] = "" if scale is None else scale
    return values


def profile_view(cfg: dict) -> dict:
    p = cfg["profile"]
    langs = p.get("languages") or {}
    if isinstance(langs, dict):
        rows = [{"language": str(k), "level": str(v or "")} for k, v in langs.items()]
    else:
        rows = [{"language": str(item), "level": ""} for item in langs if item]
    skills = p.get("skills") or []
    if isinstance(skills, str):
        skills = [part.strip() for part in skills.split(",")]
    view = {key: str(p.get(key) or "") for key in PROFILE_LINE_FIELDS}
    view.update({
        "graduation": str(p.get("graduation") or ""),
        "summary": str(p.get("summary") or ""),
        "languages": rows,
        "skills": [str(s) for s in skills if s],
        "gpa": _num_text(p.get("gpa")),
        "gpa_scale": _num_text(p.get("gpa_scale")),
    })
    return view


def cv_view(cfg: dict) -> dict:
    path = cv_path(cfg)
    uploaded = path.is_file()
    return {"uploaded": uploaded, "name": "cv.pdf", "size_kb": round(path.stat().st_size / 1024) if uploaded else 0}


def _cfg(srv: "DashboardServer") -> dict:
    try:
        return load_config(srv.config_path)
    except ConfigError as exc:
        raise ApiError(409, f"config.yaml cannot be read: {exc}") from None


# ---- search settings ----------------------------------------------------------------------------
def search_view(cfg: dict) -> dict:
    s = cfg["search"]
    keywords = s.get("keywords") if isinstance(s.get("keywords"), dict) else {}
    employment = s.get("employment") if isinstance(s.get("employment"), list) else []
    return {
        "goal": s.get("goal") if isinstance(s.get("goal"), str) and s.get("goal") in GOALS else "",
        "employment": [e for e in EMPLOYMENT if e in employment],
        "locations": [str(x) for x in (s.get("locations") or []) if x],
        "keywords": {
            "include": [str(x) for x in (keywords.get("include") or []) if x],
            "exclude": [str(x) for x in (keywords.get("exclude") or []) if x],
        },
        "max_years_experience": _int_or_none(s.get("max_years_experience")),
        "sources": [
            {"key": name, "title": cls.title or name, "homepage": _safe_url(cls.homepage),
             "domains": list(cls.domains), "enabled": bool((cfg["sources"].get(name) or {}).get("enabled"))}
            for name, cls in all_sources().items()
        ],
    }


def _max_years(value: object) -> int | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise ApiError(400, "Max years of experience must be a whole number from 0 to 15.")
    try:
        years = int(str(value).strip())
    except ValueError:
        raise ApiError(400, "Max years of experience must be a whole number from 0 to 15.") from None
    if not 0 <= years <= 15:
        raise ApiError(400, "Max years of experience must be a whole number from 0 to 15.")
    return years


# ---- offers -------------------------------------------------------------------------------------
def item_view(rec: Record) -> dict:
    o = rec.opp
    return {
        "uid": o.uid,
        "score": rec.score,
        "title": o.title or "(untitled)",
        "org": o.org or "",
        "kind": o.kind or "",
        "location": o.location or o.country or "",
        "country": o.country or "",
        "deadline": o.deadline or "",
        "source": o.source or "",
        "status": rec.status,
        "note": rec.note or "",
        "url": _safe_url(o.url),
        "reasons": list(rec.reasons),
        "blockers": list(rec.blockers),
        "first_seen": rec.first_seen,
        "last_seen": rec.last_seen,
    }


def _haystack(rec: Record) -> str:
    o = rec.opp
    parts = [o.title, o.org, o.location, o.country, o.kind, o.source, " ".join(str(t) for t in (o.tags or []))]
    return " ".join(str(p or "") for p in parts).lower()


def _uid(body: dict) -> str:
    uid = body.get("uid")
    if not isinstance(uid, str) or not uid.strip() or len(uid) > 300:
        raise ApiError(400, "The offer id is missing.")
    return uid.strip()


def _record(cfg: dict, uid: str) -> Record:
    store = open_store(cfg)
    try:
        rec = store.get(uid)
    finally:
        store.close()
    if rec is None:
        raise ApiError(404, "No offer has that id. Refresh the list and try again.")
    return rec


# ---- search job ---------------------------------------------------------------------------------
def _idle() -> dict:
    return {"state": "idle", "total": 0, "done": 0, "current": "", "results": [], "error": "",
            "started": None, "finished": None}


class SearchState:
    """Progress of the one background search. All access goes through the lock."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data = _idle()

    def try_start(self) -> bool:
        with self._lock:
            if self._data["state"] == "running":
                return False
            self._data = _idle()
            self._data.update(state="running", started=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            return True

    def update(self, **fields) -> None:
        with self._lock:
            self._data.update(fields)

    def add_result(self, result: dict) -> None:
        with self._lock:
            self._data["results"].append(result)
            self._data["done"] += 1

    def finish(self, error: str = "") -> None:
        with self._lock:
            self._data.update(state="error" if error else "done", error=error, current="",
                              finished=datetime.now(timezone.utc).isoformat(timespec="seconds"))

    def view(self) -> dict:
        with self._lock:
            return deepcopy(self._data)


def _result_view(res: SourceResult) -> dict:
    return {"name": res.name, "total": res.total, "blocked": res.blocked, "new": len(res.new_uids),
            "skipped": res.skipped, "error": res.error}


def _search_worker(srv: "DashboardServer") -> None:
    """Fetch and score the enabled sources one at a time, so progress can be shown between them."""
    state = srv.search
    try:
        cfg = load_config(srv.config_path)
        apply_goal(cfg)
        chosen, _notes, _unknown = select_sources(cfg)
        state.update(total=len(chosen))
        if not chosen:
            state.update(message="No sources are switched on. Choose some under What I'm looking for.")
            state.finish()
            return
        store = open_store(cfg)
        try:
            for name, cls in chosen:
                state.update(current=name)
                for res in search_sources(cfg, store, [(name, cls)]):
                    state.add_result(_result_view(res))
        finally:
            store.close()
        state.finish()
    except Exception as exc:  # the page shows the message; the thread must not die silently
        message = " ".join(str(exc).split())[:200]
        state.finish(error=f"{type(exc).__name__}: {message}" if message else type(exc).__name__)


# ---- schedule -----------------------------------------------------------------------------------
def schedule_installed() -> bool:
    """Whether the daily run is in place: the systemd timer file (Linux), the launchd plist (macOS) or the
    Task Scheduler task (Windows). A cron line added by hand cannot be detected."""
    kind = schedule_mod._platform()
    if kind == "linux":
        return (schedule_mod._systemd_dir() / f"{schedule_mod.UNIT}.timer").is_file()
    if kind == "mac":
        return schedule_mod._plist_path().is_file()
    if kind == "windows":
        try:
            res = subprocess.run(["schtasks", "/Query", "/TN", schedule_mod.TASK_NAME],
                                 capture_output=True, text=True)
        except OSError:
            return False
        return res.returncode == 0
    return False


# ---- routes -------------------------------------------------------------------------------------
def get_meta(srv: "DashboardServer", _params: dict) -> tuple[int, dict]:
    gmail_enabled = False
    config_error = ""
    try:
        gmail_enabled = bool(_cfg(srv)["gmail"]["enabled"])
    except ApiError as exc:
        config_error = exc.message
    return 200, {
        "version": __version__,
        "config_exists": srv.config_path.is_file(),
        "config_error": config_error,
        "gmail_enabled": gmail_enabled,
        "statuses": list(STATUSES),
        "kinds": list(KINDS),
        "goals": [{"id": goal, "label": GOAL_LABELS[goal], "kinds": list(GOALS[goal])} for goal in GOALS],
        "employment": list(EMPLOYMENT),
        "location_suggestions": list(LOCATION_SUGGESTIONS),
        "language_levels": list(LANGUAGE_LEVELS),
        "identity_fields": [{"key": key, "label": label} for key, label in IDENTITY_FIELDS],
    }


def get_profile(srv: "DashboardServer", _params: dict) -> tuple[int, dict]:
    cfg = _cfg(srv)
    return 200, {"profile": profile_view(cfg), "cv": cv_view(cfg)}


def save_profile(srv: "DashboardServer", body: dict) -> tuple[int, dict]:
    values = clean_profile(body)
    _ensure_config(srv.config_path)
    raw = _read_raw_config(srv.config_path)
    _section(raw, "profile").update(values)
    _write_raw_config(srv.config_path, raw)
    return 200, {"ok": True, "message": "Profile saved.", "profile": profile_view(_cfg(srv))}


def upload_cv(srv: "DashboardServer", raw: bytes, content_type: str) -> tuple[int, dict]:
    ctype = content_type.split(";", 1)[0].strip().lower()
    if ctype not in ("application/pdf", "application/octet-stream", ""):
        raise ApiError(415, "Only PDF files can be uploaded.")
    if not raw:
        raise ApiError(400, "The file is empty. Choose a PDF file.")
    if len(raw) > MAX_CV_BYTES:
        raise ApiError(413, "The file is larger than 5 MB. Choose a smaller PDF.")
    if not raw.startswith(b"%PDF-"):
        raise ApiError(400, "This file is not a PDF. Choose a PDF file.")
    cfg = _cfg(srv)
    target = cv_path(cfg)
    _write_private(target, raw)
    try:
        rel = Path(os.path.relpath(target, cfg["_root"])).as_posix()
    except ValueError:
        rel = str(target)
    _ensure_config(srv.config_path)
    settings = _read_raw_config(srv.config_path)
    _section(settings, "profile")["cv_path"] = rel
    _write_raw_config(srv.config_path, settings)
    return 200, {"ok": True, "message": "CV saved.", "cv": cv_view(cfg)}


def get_identity(srv: "DashboardServer", _params: dict) -> tuple[int, dict]:
    return 200, identity_view(identity_path(_cfg(srv)))


def save_identity(srv: "DashboardServer", body: dict) -> tuple[int, dict]:
    sets = body.get("set") or {}
    clears = body.get("clear") or []
    if not isinstance(sets, dict) or not isinstance(clears, list):
        raise ApiError(400, "Identity values must be sent as an object, with a list of fields to remove.")
    labels = dict(IDENTITY_FIELDS)
    path = identity_path(_cfg(srv))
    data = _read_identity(path)
    changed: dict[str, str] = {}
    for key, raw in sets.items():
        if key not in labels:
            raise ApiError(400, "Unknown identity field.")
        text = _text(raw, labels[key], 30)
        if text:
            changed[key] = _identity_value(key, text)
    for key in clears:
        if key not in labels:
            raise ApiError(400, "Unknown identity field.")
        if key not in changed:
            data.pop(key, None)
    data.update(changed)
    _write_identity(path, data)
    return 200, {"ok": True, "message": "Saved. Use Copy to paste a value into a form.",
                 "identity": identity_view(path)}


def copy_identity(srv: "DashboardServer", body: dict) -> tuple[int, dict]:
    field = body.get("field")
    if field not in IDENTITY_KEYS:
        raise ApiError(400, "Choose one of the identity fields.")
    value = _read_identity(identity_path(_cfg(srv))).get(field, "")
    if not value:
        raise ApiError(404, "Nothing is saved for this field yet.")
    return 200, {"field": field, "value": value}


def get_search_settings(srv: "DashboardServer", _params: dict) -> tuple[int, dict]:
    return 200, search_view(_cfg(srv))


def save_search_settings(srv: "DashboardServer", body: dict) -> tuple[int, dict]:
    goal = _text(body.get("goal"), "Goal", 20)
    if goal and goal not in GOALS:
        raise ApiError(400, "Choose one of the four goals.")
    try:
        employment = clean_employment(body.get("employment") or [])
    except ValueError as exc:
        raise ApiError(400, str(exc)) from None
    locations = _text_list(body.get("locations"), "Locations", 30, 60)
    keywords = body.get("keywords") or {}
    if not isinstance(keywords, dict):
        raise ApiError(400, "Keywords must be an object with include and exclude lists.")
    include = _text_list(keywords.get("include"), "Keywords to include", 60, 60)
    exclude = _text_list(keywords.get("exclude"), "Keywords to exclude", 60, 60)
    max_years = _max_years(body.get("max_years_experience"))
    wanted_sources = body.get("sources") or {}
    if not isinstance(wanted_sources, dict):
        raise ApiError(400, "Sources must be an object of on/off flags.")
    known = all_sources()
    for key, flag in wanted_sources.items():
        if key not in known:
            raise ApiError(400, f"Unknown source: {key}.")
        if not isinstance(flag, bool):
            raise ApiError(400, f"The on/off flag for {key} must be true or false.")

    path = srv.config_path
    _ensure_config(path)
    raw = _read_raw_config(path)
    search = _section(raw, "search")
    search["goal"] = goal
    search["employment"] = employment
    search["locations"] = locations
    search["max_years_experience"] = max_years
    kw = search.get("keywords") if isinstance(search.get("keywords"), dict) else {}
    kw["include"] = include
    kw["exclude"] = exclude
    search["keywords"] = kw
    apply_goal({"search": search})  # keeps search.kinds in step with the chosen goal
    sources = _section(raw, "sources")
    for key, flag in wanted_sources.items():
        entry = sources.get(key) if isinstance(sources.get(key), dict) else {}
        entry["enabled"] = flag
        sources[key] = entry
    _write_raw_config(path, raw)
    return 200, {"ok": True, "message": "Saved.", "settings": search_view(load_config(path))}


def start_search(srv: "DashboardServer", _body: dict) -> tuple[int, dict]:
    if not srv.search.try_start():
        raise ApiError(409, "A search is already running. Wait for it to finish.")
    threading.Thread(target=_search_worker, args=(srv,), name="oppilot-dashboard-search", daemon=True).start()
    return 202, srv.search.view()


def search_progress(srv: "DashboardServer", _params: dict) -> tuple[int, dict]:
    return 200, srv.search.view()


def list_opportunities(srv: "DashboardServer", params: dict) -> tuple[int, dict]:
    min_score = _int_param(params.get("min_score"), "min_score", 0, 100, 0)
    kind = (params.get("kind") or "").strip()
    if kind and kind not in KINDS:
        raise ApiError(400, "Unknown kind.")
    status = (params.get("status") or "").strip()
    if status and status not in STATUSES:
        raise ApiError(400, "Unknown status.")
    text = (params.get("q") or "").strip()[:100].lower()
    hide_blocked = _flag(params.get("hide_blocked"), default=True)
    new_only = _flag(params.get("new_only"), default=False)
    limit = _int_param(params.get("limit"), "limit", 1, 1000, 500)
    store = open_store(_cfg(srv))
    try:
        records = store.query(status=status or None, min_score=min_score, kinds=[kind] if kind else None,
                              new_since=_since(RECENT_HOURS) if new_only else None, include_blocked=True)
    finally:
        store.close()
    if hide_blocked:
        records = [r for r in records if not r.blockers]
    if text:
        records = [r for r in records if text in _haystack(r)]
    items = [item_view(r) for r in records[:limit]]
    return 200, {"items": items, "matches": len(records), "shown": len(items)}


def set_status(srv: "DashboardServer", body: dict) -> tuple[int, dict]:
    uid = _uid(body)
    status = body.get("status")
    if status not in STATUSES:
        raise ApiError(400, "Unknown status.")
    note = str(body.get("note") or "").strip()
    if len(note) > 500:
        raise ApiError(400, "The note is too long (at most 500 characters).")
    cfg = _cfg(srv)
    _record(cfg, uid)  # 404 when the offer is unknown
    store = open_store(cfg)
    try:
        store.set_status(uid, status, note)
        rec = store.get(uid)
    finally:
        store.close()
    return 200, {"ok": True, "item": item_view(rec)}


def prepare_draft(srv: "DashboardServer", body: dict) -> tuple[int, dict]:
    uid = _uid(body)
    cfg = _cfg(srv)
    rec = _record(cfg, uid)
    try:
        draft = build_draft(rec, cfg)
    except DraftError as exc:
        raise ApiError(422, f"The draft could not be written: {exc}") from None
    return 200, {
        "uid": uid,
        "to": draft.to or "",
        "subject": draft.subject,
        "body": draft.body,
        "attachments": [Path(p).name for p in draft.attachments],
        "method": draft.method,
        "warnings": list(draft.warnings),
        "apply_url": _safe_url(rec.opp.url),
    }


def gmail_draft(srv: "DashboardServer", body: dict) -> tuple[int, dict]:
    uid = _uid(body)
    cfg = _cfg(srv)
    if not cfg["gmail"]["enabled"]:
        raise ApiError(400, "Gmail drafts are switched off. See docs/GMAIL.md to turn them on.")
    rec = _record(cfg, uid)
    try:
        draft = build_draft(rec, cfg)
    except DraftError as exc:
        raise ApiError(422, f"The draft could not be written: {exc}") from None
    if not draft.to:
        raise ApiError(400, "This offer does not print an email address, so a Gmail draft cannot be addressed. "
                            "Use Prepare application instead.")
    from .. import gmail as gmail_mod
    try:
        draft_id = gmail_mod.create_draft(cfg, draft)
    except Exception as exc:  # Gmail problems are shown to the user, with the reason
        raise ApiError(502, f"Gmail did not create the draft: {type(exc).__name__}: {exc}") from None
    store = open_store(cfg)
    try:
        store.log(uid, "gmail_draft", draft_id)
    finally:
        store.close()
    return 200, {"ok": True, "message": "Draft saved in your Gmail Drafts folder. Review it there before you send it."}


def list_applications(srv: "DashboardServer", _params: dict) -> tuple[int, dict]:
    store = open_store(_cfg(srv))
    try:
        records = store.query(include_blocked=True)
        counts = {status: 0 for status in STATUSES}
        by_status: dict[str, list[Record]] = {}
        for rec in records:
            counts[rec.status] = counts.get(rec.status, 0) + 1
            if rec.status != "new":
                by_status.setdefault(rec.status, []).append(rec)
        groups = []
        for status in STATUSES:
            items = []
            for rec in by_status.get(status, []):
                view = item_view(rec)
                view["events"] = [{"ts": ts, "event": event, "detail": detail}
                                  for ts, event, detail in store.events(rec.opp.uid)[-MAX_EVENTS:]]
                items.append(view)
            if items:
                groups.append({"status": status, "items": items})
    finally:
        store.close()
    return 200, {"counts": counts, "groups": groups}


def get_schedule(srv: "DashboardServer", _params: dict) -> tuple[int, dict]:
    cfg = _cfg(srv)
    try:
        hour, minute = schedule_mod.parse_time(str(cfg["schedule"].get("time") or ""))
    except ValueError:
        hour, minute = 8, 0
    try:
        preview = schedule_mod.show(srv.config_path, cfg["_root"], hour, minute)
    except schedule_mod.ScheduleError as exc:
        preview = f"Not available: {exc}"
    return 200, {"installed": schedule_installed(), "time": f"{hour:02d}:{minute:02d}", "preview": preview}


def install_schedule(srv: "DashboardServer", body: dict) -> tuple[int, dict]:
    cfg = _cfg(srv)
    wanted = _text(body.get("time"), "Time", 5)
    try:
        hour, minute = schedule_mod.parse_time(wanted or str(cfg["schedule"].get("time") or "08:00"))
    except ValueError as exc:
        raise ApiError(400, str(exc)) from None
    _ensure_config(srv.config_path)
    if wanted:
        raw = _read_raw_config(srv.config_path)
        _section(raw, "schedule")["time"] = f"{hour:02d}:{minute:02d}"
        _write_raw_config(srv.config_path, raw)
    try:
        message = schedule_mod.install(srv.config_path, cfg["_root"], hour, minute)
    except schedule_mod.ScheduleError as exc:
        raise ApiError(400, str(exc)) from None
    return 200, {"ok": True, "message": message, "installed": schedule_installed()}


def remove_schedule(_srv: "DashboardServer", _body: dict) -> tuple[int, dict]:
    message = schedule_mod.remove()
    return 200, {"ok": True, "message": message, "installed": schedule_installed()}


ROUTES = {
    ("GET", "/api/meta"): get_meta,
    ("GET", "/api/profile"): get_profile,
    ("POST", "/api/profile"): save_profile,
    ("GET", "/api/identity"): get_identity,
    ("POST", "/api/identity"): save_identity,
    ("POST", "/api/identity/copy"): copy_identity,
    ("GET", "/api/search-settings"): get_search_settings,
    ("POST", "/api/search-settings"): save_search_settings,
    ("POST", "/api/search"): start_search,
    ("GET", "/api/search/progress"): search_progress,
    ("GET", "/api/opportunities"): list_opportunities,
    ("POST", "/api/opportunities/status"): set_status,
    ("POST", "/api/opportunities/draft"): prepare_draft,
    ("POST", "/api/opportunities/gmail-draft"): gmail_draft,
    ("GET", "/api/applications"): list_applications,
    ("GET", "/api/schedule"): get_schedule,
    ("POST", "/api/schedule/install"): install_schedule,
    ("POST", "/api/schedule/remove"): remove_schedule,
}
API_PATHS = {path for _, path in ROUTES} | {"/api/cv"}


# ---- HTTP -----------------------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "oppilot-dashboard"
    sys_version = ""

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - signature of the base class
        """Silent on purpose: request lines and bodies are never printed."""

    def send_error(self, code, message=None, explain=None) -> None:  # JSON for every error, even unknown methods
        self._json(int(code), {"error": message or HTTPStatus(int(code)).phrase})

    def do_GET(self) -> None:  # noqa: N802 - name required by http.server
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def _dispatch(self, method: str) -> None:
        try:
            self._route(method)
        except ApiError as exc:
            self._json(exc.status, {"error": exc.message})
        except Exception as exc:  # never show a traceback to the browser
            print(f"oppilot dashboard: internal error ({type(exc).__name__})", file=sys.stderr)
            self._json(500, {"error": f"Something went wrong ({type(exc).__name__}). Try again. If it keeps "
                                      "happening, look at the terminal window."})

    def _route(self, method: str) -> None:
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self.server.allowed_hosts:
            raise ApiError(403, "This address is not allowed. Open the dashboard at the address printed in "
                                "the terminal.")
        parts = urlparse(self.path)
        path = parts.path
        if method == "GET" and path in ("/", "/index.html"):
            self._send(200, self.server.index_bytes, "text/html; charset=utf-8")
            return
        if method == "GET" and path.startswith("/static/"):
            self._static(path[len("/static/"):])
            return
        if not path.startswith("/api/"):
            raise ApiError(404, "Not found.")
        if method == "POST":
            self._check_post()
        if method == "POST" and path == "/api/cv":
            raw = self._raw_body(MAX_CV_BYTES)
            status, payload = upload_cv(self.server, raw, self.headers.get("Content-Type", ""))
            self._json(status, payload)
            return
        route = ROUTES.get((method, path))
        if route is None:
            if path in API_PATHS:
                raise ApiError(405, "This address does not accept that method.")
            raise ApiError(404, "Not found.")
        params = self._body() if method == "POST" else {k: v[0] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
        status, payload = route(self.server, params)
        self._json(status, payload)

    def _check_post(self) -> None:
        origin = self.headers.get("Origin")
        if origin is not None and origin.strip().lower() not in self.server.allowed_origins:
            raise ApiError(403, "Requests must come from the dashboard page.")
        given = self.headers.get(TOKEN_HEADER, "")
        if not hmac.compare_digest(given.encode("utf-8"), self.server.token.encode("utf-8")):
            raise ApiError(403, "The security token is missing or wrong. Reload the dashboard page.")

    def _raw_body(self, limit: int) -> bytes:
        header = self.headers.get("Content-Length")
        if header is None:
            return b""
        try:
            length = int(header)
        except ValueError:
            raise ApiError(400, "The Content-Length header is not a number.") from None
        if length < 0:
            raise ApiError(400, "The Content-Length header is not a number.")
        if length > limit:
            raise ApiError(413, f"The request is too large (the limit is {limit // 1024} KB).")
        return self.rfile.read(length) if length else b""

    def _body(self) -> dict:
        raw = self._raw_body(MAX_JSON_BYTES)
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ApiError(400, "The request is not valid JSON.") from None
        if not isinstance(data, dict):
            raise ApiError(400, "The request must be a JSON object.")
        return data

    def _static(self, name: str) -> None:
        if name not in STATIC_FILES:
            raise ApiError(404, "Not found.")
        self._send(200, (STATIC_DIR / name).read_bytes(), STATIC_FILES[name])

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except OSError:  # the browser went away; nothing to do
                pass


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, config_path: Path, port: int) -> None:
        self.config_path = Path(config_path)
        self.token = secrets.token_urlsafe(32)
        self.search = SearchState()
        super().__init__((HOST, port), Handler)
        bound = self.server_address[1]
        self.allowed_hosts = {f"127.0.0.1:{bound}", f"localhost:{bound}"}
        self.allowed_origins = {f"http://127.0.0.1:{bound}", f"http://localhost:{bound}"}
        template = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        self.index_bytes = template.replace(TOKEN_PLACEHOLDER, html.escape(self.token, quote=True)).encode("utf-8")

    def server_bind(self) -> None:
        # HTTPServer would look up the host name here, which can be slow and is not needed.
        socketserver.TCPServer.server_bind(self)
        self.server_name = HOST
        self.server_port = self.server_address[1]


def make_server(config_path: Path | str, port: int = DEFAULT_PORT, host: str = HOST) -> DashboardServer:
    """Create the server without starting it. Port 0 picks a free port. Any host other than 127.0.0.1 is refused."""
    if host != HOST:
        raise ValueError("the dashboard only listens on 127.0.0.1")
    if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port <= 65535:
        raise ValueError("the port must be a number from 0 to 65535")
    return DashboardServer(Path(config_path), port)


def serve(config_path: Path | str, port: int = DEFAULT_PORT, open_browser: bool = True) -> int:
    """Run the dashboard until Ctrl+C. Returns a process exit code."""
    try:
        srv = make_server(config_path, port)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: could not start the dashboard on 127.0.0.1:{port} ({exc.strerror or exc}). "
              "Try another port with --port.", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"oppilot dashboard is running at {url}")
    print("Keep this window open while you use it. Press Ctrl+C to stop.")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:  # no browser available: the address above is enough
            print(f"Could not open a browser. Open {url} yourself.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
    finally:
        srv.server_close()
    return 0
