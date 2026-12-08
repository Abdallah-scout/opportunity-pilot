"""DAAD International Programmes (masters in Germany) from www2.daad.de.

Discovery: the public search page of the programme database loads its results from a JSON search
endpoint on the same host. That endpoint is anonymous, needs no token, and www2.daad.de has no
robots.txt (HTTP 404), so the request is made the same way the public search page makes it.
One request per keyword (quoted phrase, Master's degree filter), paged with offset.
The scholarship database is not implemented.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

from bs4 import BeautifulSoup

from ..models import Opportunity
from .base import Source, register

log = logging.getLogger(__name__)

HOST = "https://www2.daad.de"
SEARCH_API = f"{HOST}/deutschland/studienangebote/international-programmes/api/solr/en/search.json"
DETAIL_PREFIX = f"{HOST}/deutschland/studienangebote/international-programmes/en/detail/"
MASTERS_DEGREE = "2"  # value of the degree filter for Master's programmes (courseType 2 in the results)
PAGE_SIZE = 50
_DAY_RE = re.compile(r"(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})")
MAX_DESCRIPTION = 6000


def _plain(value) -> str:
    text = str(value or "")
    return BeautifulSoup(text, "html.parser").get_text(" ", strip=True) if "<" in text else text.strip()


def deadline_from(text) -> str | None:
    """'Register by 15 January 2027 + 1 more' -> '2027-01-15' (the first date shown). None otherwise."""
    m = _DAY_RE.search(_plain(text))
    if not m:
        return None
    return datetime.strptime(" ".join(m.groups()), "%d %B %Y").date().isoformat()


def to_opportunity(c: dict) -> Opportunity | None:
    course_id = c.get("id")
    title = _plain(c.get("courseName"))
    if course_id is None or not title:
        return None
    link = str(c.get("link") or "")
    url = link if link.startswith(DETAIL_PREFIX) else f"{DETAIL_PREFIX}{course_id}/"
    subject = _plain(c.get("subject"))
    languages = [str(x) for x in (c.get("languages") or [])]
    support = [_plain(x) for x in (c.get("supportInternationalStudents") or []) if x]
    parts = [
        subject,
        f"Duration: {c.get('programmeDuration')}" if c.get("programmeDuration") else "",
        f"Language: {', '.join(languages)}" if languages else "",
        f"Tuition: {c.get('tuitionFees')}" if c.get("tuitionFees") else "",
        f"Intake: {c.get('beginning')}" if c.get("beginning") else "",
        f"Support: {'; '.join(support)}" if support else "",
    ]
    return Opportunity(
        source="daad",
        source_id=str(course_id),
        title=title,
        org=_plain(c.get("academy")),
        url=url,
        kind="masters",
        location=_plain(c.get("city")),
        country="Germany",
        remote=True if c.get("isElearning") else None,
        description="\n".join(p for p in parts if p)[:MAX_DESCRIPTION],
        posted=None,
        deadline=deadline_from(c.get("applicationDeadline")),
        apply_email=None,
        tags=[subject] if subject else [],
        extra={
            "tuition_fees": c.get("tuitionFees"),
            "duration": c.get("programmeDuration"),
            "languages": languages,
            "intake": c.get("beginning"),
            "deadline_text": _plain(c.get("applicationDeadline")),
            "subject": subject,
        },
    )


@register
class Daad(Source):
    name = "daad"
    title = "DAAD International Programmes (masters in Germany)"
    homepage = "https://www2.daad.de/deutschland/studienangebote/international-programmes/en/"
    domains = ("www2.daad.de",)
    kinds = ("masters",)
    default_config = {
        "keywords": ["computer science", "artificial intelligence", "data science", "cyber"],
        "max_items": 200,
    }

    def fetch(self, http, cfg: dict):
        keywords = [str(k).strip() for k in (cfg.get("keywords") or []) if str(k).strip()]
        limit = int(cfg.get("max_items") or 200)
        seen: set[str] = set()
        count = 0
        for keyword in keywords:
            offset = 0
            while count < limit:
                try:
                    data = http.get_json(SEARCH_API, params={
                        "q": f'"{keyword}"',
                        "degree[]": MASTERS_DEGREE,
                        "limit": PAGE_SIZE,
                        "offset": offset,
                    })
                except Exception as e:  # one failing query never breaks the source
                    log.warning("daad: query %r at offset %s failed: %s", keyword, offset, e)
                    break
                courses = data.get("courses") or []
                for c in courses:
                    key = str(c.get("id"))
                    if key in seen:
                        continue
                    seen.add(key)
                    try:
                        opp = to_opportunity(c)
                    except Exception as e:  # one bad programme never breaks the source
                        log.warning("daad: skipped programme %s: %s", key, e)
                        continue
                    if opp is None:
                        continue
                    count += 1
                    yield opp
                    if count >= limit:
                        break
                if len(courses) < PAGE_SIZE:
                    break
                offset += PAGE_SIZE
