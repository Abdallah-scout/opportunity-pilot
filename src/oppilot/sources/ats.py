"""Company job boards: public job feeds of Greenhouse, Lever, Ashby, Workable, Recruitee and Personio.

Config: sources.ats.boards = [{company: "Acme", ats: "greenhouse", slug: "acme"}, ...].
One request per board. SmartRecruiters is not supported: api.smartrecruiters.com/robots.txt
says "User-agent: *" / "Disallow: /", so such boards are reported in ERRORS and never contacted.
A board that fails, or a bad config entry, is skipped and described in ERRORS. One bad job is skipped.
`remote` is True only when the board says the job is remote, otherwise None.
Working time and contract type become tags (full-time, part-time, internship, contract, temporary) only where
the feed states them; see employment_tags.
This module also holds the HTML, date, country and employment helpers that arbeitnow.py and un_careers.py reuse.
"""
from __future__ import annotations

import html
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Callable, Iterator

from bs4 import BeautifulSoup

from ..models import Opportunity
from .base import Source, register

log = logging.getLogger(__name__)
ERRORS: list[str] = []  # "<ats>:<slug>: <reason>" per skipped board, reset on every fetch
MAX_DESC = 6000
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,80}", re.I)
DTD = re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.I)
BLOCK_TAGS = ["br", "p", "li", "div", "h1", "h2", "h3", "h4", "h5", "h6", "tr"]
INTERN = re.compile(r"\b(interns?|internships?|working students?|werkstudent|praktikum|stage)\b", re.I)
GRADUATE = re.compile(r"\b(graduates?|new grads?|trainees?|early careers?|entry[- ]level)\b", re.I)
COUNTRIES = {
    "AE": "United Arab Emirates", "AT": "Austria", "AU": "Australia", "BE": "Belgium", "BG": "Bulgaria",
    "BR": "Brazil", "CA": "Canada", "CH": "Switzerland", "CN": "China", "CZ": "Czechia", "DE": "Germany",
    "DK": "Denmark", "EE": "Estonia", "ES": "Spain", "FI": "Finland", "FR": "France", "GB": "United Kingdom",
    "GR": "Greece", "HK": "Hong Kong", "HR": "Croatia", "HU": "Hungary", "IE": "Ireland", "IL": "Israel",
    "IN": "India", "IT": "Italy", "JP": "Japan", "KR": "South Korea", "LT": "Lithuania", "LU": "Luxembourg",
    "LV": "Latvia", "MA": "Morocco", "MX": "Mexico", "NG": "Nigeria", "NL": "Netherlands", "NO": "Norway",
    "NZ": "New Zealand", "PL": "Poland", "PT": "Portugal", "RO": "Romania", "SA": "Saudi Arabia",
    "SE": "Sweden", "SG": "Singapore", "SI": "Slovenia", "SK": "Slovakia", "TN": "Tunisia", "TR": "Turkey",
    "US": "United States", "ZA": "South Africa",
}
COUNTRY_NAMES = set(COUNTRIES.values())
# Working time and contract type. Feed wording is normalised first: "-", "_" and "/" become spaces.
EMPLOYMENT_TAGS = ("full-time", "part-time", "internship", "contract", "temporary")
EMPLOYMENT_FIELD = re.compile(r"employment|commitment|job\s*type|position\s*type|schedule", re.I)
_SEP = re.compile(r"[\s_/-]+")
_FULL_TIME = re.compile(r"^full$|\bfull ?time\b|\bvollzeit\b")
_PART_TIME = re.compile(r"^part$|\bpart ?time\b|\bteilzeit\b")
_BOTH_TIMES = re.compile(r"\bfull\b\s*(?:or|and|&|,)\s*(?:\w+\s+)?\bpart\b"
                         r"|\bpart\b\s*(?:or|and|&|,)\s*(?:\w+\s+)?\bfull\b")
_INTERN_TAG = re.compile(r"\bintern(?:s|ship|ships)?\b|\bpraktikum\b|\bpraktikant\w*")
_CONTRACT_TAG = re.compile(r"\bcontracts?\b|\bfreelanc\w*")
_TEMPORARY_TAG = re.compile(r"\btemporary\b|\btemp\b|\bfixed term\b|\bbefristet\w*")


def clean_text(markup) -> str:
    """Plain text from HTML: one line per block, blank lines dropped, at most MAX_DESC characters."""
    if not markup:
        return ""
    soup = BeautifulSoup(str(markup), "html.parser")
    for tag in soup.find_all(BLOCK_TAGS):
        tag.insert_after("\n")
    lines = (" ".join(line.split()) for line in soup.get_text().splitlines())
    return "\n".join(line for line in lines if line)[:MAX_DESC]


def day(value) -> str | None:
    """YYYY-MM-DD from an ISO timestamp, 'YYYY-MM-DD HH:MM:SS UTC', or epoch seconds or milliseconds."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        secs = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(secs, timezone.utc).date().isoformat()
    m = re.match(r"\d{4}-\d{2}-\d{2}", str(value).strip())
    return m.group(0) if m else None


def guess_kind(title: str) -> str:
    if INTERN.search(title or ""):
        return "internship"
    if GRADUATE.search(title or ""):
        return "graduate"
    return "job"


def known_country(name) -> str:
    """The name itself when it is a plain country name, else ''."""
    return name if name in COUNTRY_NAMES else ""


def country_from_text(text: str | None) -> str:
    """Country name when one comma, bullet or slash separated part of a location is a country name."""
    for part in re.split(r"[,•|/;]", text or ""):
        if part.strip() in COUNTRY_NAMES:
            return part.strip()
    return ""


def _hours_tag(n: str) -> str | None:
    """full-time or part-time from normalised text; None when it names neither or names both."""
    full, part = bool(_FULL_TIME.search(n)), bool(_PART_TIME.search(n))
    if (full and part) or _BOTH_TIMES.search(n):
        return None  # "full-or-part-time": the feed does not say which one
    return "full-time" if full else ("part-time" if part else None)


def _tags_of(text: str) -> set[str]:
    n = _SEP.sub(" ", text.lower()).strip()
    found = set()
    hours = _hours_tag(n)
    if hours:
        found.add(hours)
    if _INTERN_TAG.search(n):
        found.add("internship")
    if _CONTRACT_TAG.search(n):
        found.add("contract")
    if _TEMPORARY_TAG.search(n):
        found.add("temporary")
    return found


def employment_tags(*values, title: str | None = None) -> list[str]:
    """Tags for the working time and contract type that a feed states, in EMPLOYMENT_TAGS order.

    Each value is one feed field (non-strings are ignored), e.g. "Full-time", "FullTime", "fulltime_fixed_term",
    "Part time", "Vollzeit", "Intern", "Praktikum", "Contract", "Freelance", "Temporary", "Befristeter Arbeitsvertrag".
    At most one of full-time and part-time comes out: a value that names both ("full-or-part-time") or two
    fields that disagree give no hours tag. "Permanent", "Unbefristeter Arbeitsvertrag", "Werkstudent" and
    unknown wording give no tag. `title` is a job title: only its full-time, part-time and internship words count.
    """
    found: set[str] = set()
    for value in values:
        if isinstance(value, str):
            found |= _tags_of(value)
    if isinstance(title, str) and title:
        found |= {t for t in _tags_of(title) if t in ("full-time", "part-time", "internship")}
    if {"full-time", "part-time"} <= found:
        found -= {"full-time", "part-time"}
    return [t for t in EMPLOYMENT_TAGS if t in found]


def _opp(board: dict, job_id, title, url, dept: str = "", employment=(), **kw) -> Opportunity:
    if not job_id or not title or not url:
        raise ValueError("job without id, title or url")
    title = str(title).strip()
    tags = [dept] if dept else []
    tags += [t for t in employment if t not in tags]
    return Opportunity(
        source="ats", source_id=f"{board['ats']}:{board['slug']}:{job_id}", title=title,
        org=board["company"], url=str(url), kind=guess_kind(title),
        tags=tags, **kw,
    )


def _each(board: dict, build: Callable, items) -> list[Opportunity]:
    out = []
    for raw in items:
        try:
            out.append(build(board, raw))
        except Exception as exc:  # one bad job must not stop the board
            log.debug("ats %s:%s skipped a job: %s", board["ats"], board["slug"], exc)
    return out


def _greenhouse(http, board: dict) -> list[Opportunity]:
    data = http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{board['slug']}/jobs?content=true")
    return _each(board, _greenhouse_job, data["jobs"])


def _greenhouse_metadata(j: dict) -> list[str]:
    """Text values of the Greenhouse custom fields whose name says employment, commitment or schedule."""
    out: list[str] = []
    for item in j.get("metadata") or []:
        if not isinstance(item, dict) or not EMPLOYMENT_FIELD.search(str(item.get("name") or "")):
            continue
        value = item.get("value")
        out += [v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str)]
    return out


def _greenhouse_job(board: dict, j: dict) -> Opportunity:
    loc = (j.get("location") or {}).get("name") or ""
    depts = j.get("departments") or [{}]
    return _opp(
        board, j.get("id"), j["title"], j["absolute_url"], dept=(depts[0] or {}).get("name") or "",
        employment=employment_tags(*_greenhouse_metadata(j), title=j["title"]),
        location=loc, country=country_from_text(loc), remote=True if "remote" in loc.lower() else None,
        description=clean_text(html.unescape(j.get("content") or "")),  # Greenhouse sends escaped HTML
        posted=day(j.get("first_published")), deadline=day(j.get("application_deadline")),
    )


def _lever(http, board: dict) -> list[Opportunity]:
    data = http.get_json(f"https://api.lever.co/v0/postings/{board['slug']}?mode=json")
    return _each(board, _lever_job, data)


def _lever_job(board: dict, p: dict) -> Opportunity:
    cats = p.get("categories") or {}
    parts = [p.get("description"), *[x.get("content") for x in p.get("lists") or []], p.get("additional")]
    loc = cats.get("location") or ", ".join(cats.get("allLocations") or [])
    return _opp(
        board, p.get("id"), p["text"], p["hostedUrl"], dept=cats.get("department") or "",
        employment=employment_tags(cats.get("commitment")),
        location=loc, country=COUNTRIES.get(str(p.get("country") or "").upper(), ""),
        remote=True if str(p.get("workplaceType") or "").lower() == "remote" else None,
        description=clean_text("\n".join(x for x in parts if x)),
        posted=day(p.get("createdAt")),
    )


def _ashby(http, board: dict) -> list[Opportunity]:
    data = http.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{board['slug']}?includeCompensation=false")
    return _each(board, _ashby_job, data["jobs"])


def _ashby_job(board: dict, j: dict) -> Opportunity:
    if j.get("isListed") is False:
        raise ValueError("not listed on the public board")
    addr = (j.get("address") or {}).get("postalAddress") or {}
    loc = j.get("location") or ""
    remote = j.get("isRemote") is True or str(j.get("workplaceType") or "").lower() == "remote"
    return _opp(
        board, j.get("id"), j["title"], j["jobUrl"], dept=j.get("department") or "",
        employment=employment_tags(j.get("employmentType")),
        location=loc, country=known_country(addr.get("addressCountry")) or country_from_text(loc),
        remote=True if remote else None, description=clean_text(j.get("descriptionHtml")),
        posted=day(j.get("publishedAt")),
    )


def _workable(http, board: dict) -> list[Opportunity]:
    data = http.get_json(f"https://apply.workable.com/api/v1/widget/accounts/{board['slug']}?details=true")
    return _each(board, _workable_job, data["jobs"])


def _workable_job(board: dict, j: dict) -> Opportunity:
    loc = ", ".join(x for x in [j.get("city"), j.get("state"), j.get("country")] if x)
    return _opp(
        board, j.get("shortcode"), j["title"], j["url"], dept=j.get("department") or "",
        employment=employment_tags(j.get("employment_type"), j.get("type")),
        location=loc, country=known_country(j.get("country")) or country_from_text(loc),
        remote=True if j.get("telecommuting") in (True, "True", "true") else None,
        description=clean_text(j.get("description")),
        posted=day(j.get("published_on") or j.get("created_at")),
    )


def _recruitee(http, board: dict) -> list[Opportunity]:
    data = http.get_json(f"https://{board['slug']}.recruitee.com/api/offers/")
    return _each(board, _recruitee_job, data["offers"])


def _recruitee_job(board: dict, o: dict) -> Opportunity:
    loc = o.get("location") or ", ".join(x for x in [o.get("city"), o.get("state_name"), o.get("country")] if x)
    desc = "\n".join(x for x in [o.get("description"), o.get("requirements")] if x)
    return _opp(
        board, o.get("id"), o["title"], o["careers_url"], dept=o.get("department") or "",
        employment=employment_tags(o.get("employment_type_code")),
        location=loc,
        country=known_country(o.get("country")) or COUNTRIES.get(str(o.get("country_code") or "").upper(), ""),
        remote=True if o.get("remote") is True else None, description=clean_text(desc),
        posted=day(o.get("published_at") or o.get("created_at")), deadline=day(o.get("close_at")),
    )


def _personio(http, board: dict) -> list[Opportunity]:
    xml = http.get_text(f"https://{board['slug']}.jobs.personio.de/xml")
    if DTD.search(xml):  # a job feed never needs a DTD; refusing it blocks XXE and entity-expansion attacks
        raise ValueError("feed contains a DTD or entity declaration")
    root = ET.fromstring(xml.encode("utf-8"))
    return _each(board, _personio_job, root.findall("position"))


def _personio_job(board: dict, p: ET.Element) -> Opportunity:
    def text(path: str) -> str:
        el = p.find(path)
        return (el.text or "").strip() if el is not None else ""

    loc = ", ".join(x for x in [text("office")] + [(o.text or "").strip() for o in p.findall("additionalOffices/office")] if x)
    desc = "\n".join(v.text or "" for v in p.findall("jobDescriptions/jobDescription/value"))
    job_id = text("id")
    return _opp(
        board, job_id, text("name"), text("applyUrl") or f"https://{board['slug']}.jobs.personio.de/job/{job_id}",
        dept=text("department"), employment=employment_tags(text("schedule"), text("employmentType")),
        location=loc, remote=True if "remote" in loc.lower() else None,
        description=clean_text(desc), posted=day(text("createdAt")),
    )


BUILDERS = {
    "greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby,
    "workable": _workable, "recruitee": _recruitee, "personio": _personio,
}


def _board(entry: dict) -> dict:
    ats = str(entry.get("ats") or "").lower()
    slug = str(entry.get("slug") or "")
    if ats == "smartrecruiters":
        raise ValueError("not supported: robots.txt of api.smartrecruiters.com disallows this client")
    if ats not in BUILDERS:
        raise ValueError(f"unknown ats {ats!r}")
    if not SLUG.fullmatch(slug):
        raise ValueError(f"bad slug {slug!r}")
    return {"ats": ats, "slug": slug, "company": str(entry.get("company") or slug)}


@register
class AtsBoards(Source):
    name = "ats"
    title = "Company job boards (Greenhouse, Lever, Ashby, Workable, Recruitee, Personio)"
    homepage = ""  # no single site: every board belongs to one company
    domains = ("greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "recruitee.com", "personio.de")
    kinds = ("internship", "graduate", "job")
    default_config = {"boards": []}

    def fetch(self, http, cfg: dict) -> Iterator[Opportunity]:
        ERRORS.clear()
        for entry in cfg.get("boards") or []:
            label = f"{entry.get('ats')}:{entry.get('slug')}" if isinstance(entry, dict) else repr(entry)[:60]
            try:
                board = _board(entry)
                jobs = BUILDERS[board["ats"]](http, board)
            except Exception as exc:  # one broken board must not stop the others
                msg = f"{label}: {exc}"
                ERRORS.append(msg)
                log.warning("ats board skipped (%s)", msg)
                continue
            yield from jobs
