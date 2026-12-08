"""UN Careers (careers.un.org): the public job list that the site's own search page uses. No login.

Request: POST https://careers.un.org/api/public/opening/jo/list/filteredV2/en
with {"filterConfig": {"jle": [], "jc": [codes]}, "pagination": {page, itemPerPage, sortBy, sortDirection}}.
Category codes: INT internships, CON consultants, PD professional, FS field service, GS general service,
NPO national professional officers. Config accepts codes or names such as "Internship".
`keywords` are matched client-side against title and description (the API has no keyword filter).
Deadlines and posting dates are New York calendar days, the way the site shows them.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Iterator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..models import Opportunity
from .ats import clean_text
from .base import Source, register

log = logging.getLogger(__name__)
ERRORS: list[str] = []  # one line per failed page, reset on every fetch
ENDPOINT = "https://careers.un.org/api/public/opening/jo/list/filteredV2/en"
PAGE_SIZE = 50
CATEGORY_CODES = {
    "internship": "INT", "consultant": "CON", "professional": "PD",
    "field service": "FS", "general service": "GS", "national officer": "NPO",
}
KIND_BY_CODE = {"INT": "internship", "CON": "other"}


def ny_day(value) -> str | None:
    """Calendar day in New York for an ISO UTC timestamp such as 2026-12-15T04:59:59.000Z."""
    if not value:
        return None
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is not None:
        try:
            when = when.astimezone(ZoneInfo("America/New_York"))
        except ZoneInfoNotFoundError:  # no tz database on this machine: keep the UTC day
            pass
    return when.date().isoformat()


def _build(raw: dict) -> Opportunity:
    job_id = raw.get("jobId")
    title = str(raw.get("jobTitle") or raw.get("postingTitle") or "").strip()
    if not job_id or not title:
        raise ValueError("job without id or title")
    dept = raw.get("dept") or {}
    stations = [s.get("description") for s in raw.get("dutyStation") or [] if s.get("description")]
    jc = raw.get("jc") or {}
    recruitment = raw.get("recrttype") or {}
    return Opportunity(
        source="un_careers",
        source_id=str(job_id),
        title=title,
        org=dept.get("name") or "United Nations",
        url=f"https://careers.un.org/jobSearchDescription/{job_id}?language=en",
        kind=KIND_BY_CODE.get(jc.get("code"), "job"),
        location=", ".join(stations),
        country="",
        remote=None,
        description=clean_text(raw.get("jobDescription")),
        posted=ny_day(raw.get("startDate")),
        deadline=ny_day(raw.get("endDate")),
        tags=[x for x in [jc.get("name"), recruitment.get("name")] if x],
        extra={"job_level": (raw.get("jl") or {}).get("name"), "dept_code": dept.get("code")},
    )


@register
class UnCareers(Source):
    name = "un_careers"
    title = "UN Careers"
    homepage = "https://careers.un.org"
    domains = ("careers.un.org",)
    kinds = ("internship", "job", "other")
    default_config = {"categories": ["INT"], "keywords": [], "max_pages": 5}

    def fetch(self, http, cfg: dict) -> Iterator[Opportunity]:
        ERRORS.clear()
        codes = [CATEGORY_CODES.get(str(c).lower(), str(c)) for c in cfg.get("categories") or ["INT"]]
        words = [str(k).lower() for k in cfg.get("keywords") or [] if str(k).strip()]
        for page in range(int(cfg.get("max_pages") or 5)):
            payload = {
                "filterConfig": {"jle": [], "jc": codes},
                "pagination": {"page": page, "itemPerPage": PAGE_SIZE, "sortBy": "startDate", "sortDirection": -1},
            }
            try:
                data = http.post_json(ENDPOINT, payload)["data"]
                items = list(data.get("list") or [])
                total = int(data.get("count") or 0)
            except Exception as exc:  # stop paging, keep what was already yielded
                msg = f"page {page}: {exc}"
                ERRORS.append(msg)
                log.warning("un_careers stopped (%s)", msg)
                break
            for raw in items:
                try:
                    opp = _build(raw)
                except Exception as exc:  # one bad job must not stop the source
                    log.debug("un_careers skipped a job: %s", exc)
                    continue
                if words and not any(w in f"{opp.title} {opp.description}".lower() for w in words):
                    continue
                yield opp
            if not items or (page + 1) * PAGE_SIZE >= total:
                break
