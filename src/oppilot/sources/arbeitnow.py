"""Arbeitnow (arbeitnow.com): public job-board API, mostly Germany and Europe. No key, no login.

Request: GET https://www.arbeitnow.com/api/job-board-api?page=N (about 300 jobs per page, newest first,
paging by links.next). Config: max_pages. A visa sponsorship flag, when the API sends one as
visa_sponsorship: true, is added to tags. The live sample had no such field in any item.
job_types stay in tags as sent; the working time and contract words in them also add normalised tags
(see ats.employment_tags), e.g. "Vollzeit" gives full-time, "Befristeter Arbeitsvertrag" gives temporary.
The site asks for a link back to arbeitnow.com; the url field is kept for that.
"""
from __future__ import annotations

import logging
from typing import Iterator

from ..models import Opportunity
from .ats import clean_text, country_from_text, day, employment_tags, guess_kind
from .base import Source, register

log = logging.getLogger(__name__)
ERRORS: list[str] = []  # one line per failed page, reset on every fetch
URL = "https://www.arbeitnow.com/api/job-board-api"


def _build(raw: dict) -> Opportunity:
    slug = raw.get("slug")
    title = str(raw.get("title") or "").strip()
    if not slug or not title or not raw.get("url"):
        raise ValueError("job without slug, title or url")
    job_types = [str(t) for t in raw.get("job_types") or []]
    tags = [str(t) for t in raw.get("tags") or []] + job_types
    tags += [t for t in employment_tags(*job_types) if t not in tags]
    if raw.get("visa_sponsorship") is True:
        tags.append("visa_sponsorship")
    location = str(raw.get("location") or "")
    return Opportunity(
        source="arbeitnow",
        source_id=str(slug),
        title=title,
        org=str(raw.get("company_name") or ""),
        url=str(raw["url"]),
        kind=guess_kind(" ".join([title, *job_types])),
        location=location,
        country=country_from_text(location),
        remote=bool(raw.get("remote")),
        description=clean_text(raw.get("description")),
        posted=day(raw.get("created_at")),
        tags=tags,
    )


@register
class Arbeitnow(Source):
    name = "arbeitnow"
    title = "Arbeitnow"
    homepage = "https://www.arbeitnow.com"
    domains = ("arbeitnow.com",)
    kinds = ("job", "internship", "graduate")
    default_config = {"max_pages": 3}

    def fetch(self, http, cfg: dict) -> Iterator[Opportunity]:
        ERRORS.clear()
        for page in range(1, int(cfg.get("max_pages") or 3) + 1):
            try:
                body = http.get_json(f"{URL}?page={page}")
                items = list(body.get("data") or [])
                nxt = (body.get("links") or {}).get("next")
            except Exception as exc:  # stop paging, keep what was already yielded
                msg = f"page {page}: {exc}"
                ERRORS.append(msg)
                log.warning("arbeitnow stopped (%s)", msg)
                break
            for raw in items:
                try:
                    opp = _build(raw)
                except Exception as exc:  # one bad job must not stop the source
                    log.debug("arbeitnow skipped a job: %s", exc)
                    continue
                yield opp
            if not items or not nxt:
                break
