"""EURAXESS jobs, PhD and hosting offers from euraxess.ec.europa.eu.

Discovery: only the plain /jobs/search page (page 1). The robots.txt of the site disallows every URL
with a query string (Disallow: /*?), so pagination and filtered searches are not fetched. The sitemap
has no job pages. Each offer page is server-rendered and carries labelled fields (deadline, country,
positions, organisation) that are read here.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

from bs4 import BeautifulSoup

from ..models import Opportunity
from .base import Source, register

log = logging.getLogger(__name__)

BASE = "https://euraxess.ec.europa.eu"
LISTING = f"{BASE}/jobs/search"  # no query string on purpose, see module docstring
_HREF_RE = re.compile(r"^/jobs/(?:\d+|hosting/[^/?#\s]+)$")
_DAY_RE = re.compile(r"(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})")
_POSTED_RE = re.compile(r"Posted on:\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})")
_PHD_RE = re.compile(r"\bph\.?\s?d\b|pre-?doctoral|doctoral (?:candidate|researcher|student|position)s?", re.I)
_SCHOLAR_RE = re.compile(r"fellow|scholar|grant|stipend", re.I)
MAX_DESCRIPTION = 6000


def listing_urls(page: str) -> list[str]:
    """Offer URLs linked from the listing page, in page order, without duplicates."""
    out: list[str] = []
    for a in BeautifulSoup(page, "html.parser").find_all("a", href=True):
        href = a["href"].split("#")[0]
        if href.startswith(BASE):
            href = href[len(BASE):]
        if _HREF_RE.match(href) and f"{BASE}{href}" not in out:
            out.append(f"{BASE}{href}")
    return out


def _day(text: str) -> str | None:
    """'15 Jan 2027' or 'Tue, 15 Jun 2027 - 12:00' -> '2027-01-15'. None when no date is found."""
    m = _DAY_RE.search(text or "")
    if not m:
        return None
    for fmt in ("%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(" ".join(m.groups()), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _definitions(soup: BeautifulSoup) -> dict[str, tuple[str, str]]:
    """Label -> (visible text, time datetime attribute) from every description list. First label wins."""
    out: dict[str, tuple[str, str]] = {}
    for dt in soup.select("dl dt"):
        label = dt.get_text(" ", strip=True)
        dd = dt.find_next_sibling("dd")
        if not label or dd is None or label in out:
            continue
        time_tag = dd.find("time")
        out[label] = (dd.get_text(" ", strip=True), (time_tag.get("datetime") or "") if time_tag else "")
    return out


def _section(soup: BeautifulSoup, names: tuple[str, ...]) -> str:
    for h in soup.find_all(["h2", "h3"]):
        if h.get_text(" ", strip=True) in names:
            nxt = h.find_next_sibling()
            if nxt is not None:
                return nxt.get_text("\n", strip=True)
    return ""


def parse_detail(page: str, url: str) -> Opportunity | None:
    soup = BeautifulSoup(page, "html.parser")
    title_tag = soup.select_one(".ecl-content-block__title")
    og = soup.find("meta", attrs={"property": "og:title"})
    title = (title_tag.get_text(" ", strip=True) if title_tag else "") or (og.get("content", "") if og else "")
    title = title.strip()
    if not title:
        return None
    defs = _definitions(soup)
    primary = [li.get_text(" ", strip=True) for li in soup.select(".ecl-content-block__primary-meta-item")]
    org_tag = soup.select_one(".ecl-content-block__primary-meta-item a")
    org = (org_tag.get_text(" ", strip=True) if org_tag else "") or defs.get("Organisation/Company", ("", ""))[0]
    posted = None
    for text in primary:
        m = _POSTED_RE.search(text)
        if m:
            posted = _day(m.group(1))
    deadline = None
    for label in ("Application Deadline", "Offer Deadline", "Deadline"):
        if label in defs:
            text, attr = defs[label]
            deadline = attr[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", attr) else _day(text)
            break
    highlight = soup.select_one(".ecl-label--highlight")
    country = defs.get("Country", ("", ""))[0] or (highlight.get_text(" ", strip=True) if highlight else "")
    city = defs.get("City", ("", ""))[0]
    location = ", ".join(x for x in (city, country) if x)
    positions = defs.get("Positions", ("", ""))[0]
    is_hosting = "/jobs/hosting/" in url
    if is_hosting:
        kind = "scholarship"
    elif _PHD_RE.search(f"{title} {positions}"):
        kind = "phd"
    elif _SCHOLAR_RE.search(f"{title} {positions}"):
        kind = "scholarship"
    else:
        kind = "job"
    description = _section(soup, ("Offer Description", "Description"))
    requirements = _section(soup, ("Requirements",))
    if requirements:
        description = f"{description}\n\nRequirements\n{requirements}".strip()
    mail = soup.select_one('a.job-apply-button[href^="mailto:"]')
    apply_email = mail["href"][len("mailto:"):].split("?")[0].strip() if mail else None
    source_id = "hosting-" + url.rsplit("/", 1)[-1] if is_hosting else url.rsplit("/", 1)[-1]
    return Opportunity(
        source="euraxess",
        source_id=source_id,
        title=title,
        org=org,
        url=url,
        kind=kind,
        location=location,
        country=country,
        remote=None,
        description=description[:MAX_DESCRIPTION],
        posted=posted,
        deadline=deadline,
        apply_email=apply_email or None,
        tags=[],
        extra={
            "positions": positions,
            "research_field": defs.get("Research Field", ("", ""))[0],
            "contract": defs.get("Type of Contract", ("", ""))[0],
            "job_status": defs.get("Job Status", ("", ""))[0],
            "offer_starting_date": _day(defs.get("Offer Starting Date", ("", ""))[0]),
        },
    )


@register
class Euraxess(Source):
    name = "euraxess"
    title = "EURAXESS jobs and PhD offers"
    homepage = "https://euraxess.ec.europa.eu"
    domains = ("euraxess.ec.europa.eu",)
    kinds = ("phd", "job", "scholarship")
    default_config = {"max_items": 50}

    def fetch(self, http, cfg: dict):
        limit = int(cfg.get("max_items") or 50)
        count = 0
        for url in listing_urls(http.get_text(LISTING)):
            if count >= limit:
                break
            try:
                opp = parse_detail(http.get_text(url), url)
            except Exception as e:  # one bad offer never breaks the source
                log.warning("euraxess: skipped %s: %s", url, e)
                continue
            if opp is None:
                continue
            count += 1
            yield opp
