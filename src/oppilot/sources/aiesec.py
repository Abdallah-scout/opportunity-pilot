"""AIESEC global opportunities (global-talent internships, global-volunteer, global-teacher) from aiesec.org.

Discovery: https://aiesec.org/sitemap.xml lists nested sitemaps; the server sitemap holds the public
/opportunity/<programme>/<id> URLs. Each opportunity page is server-rendered Next.js. Its record is
in the self.__next_f flight payload, so no browser and no search API are needed. Only public pages
are fetched: no login, no token, no CAPTCHA handling.

Config: opportunity_ids lists AIESEC opportunity ids or URLs that the user wants. They are fetched first,
in addition to the sitemap, and are not keyword-filtered because the user chose them. programmes limits
both the sitemap and these entries; an empty list means every programme. A bare id is tried under every
programme in the filter.
"""
from __future__ import annotations

import html as htmllib
import json
import logging
import re
import unicodedata
from datetime import date
from urllib.parse import urlsplit

from ..models import Opportunity
from .base import Source, register

log = logging.getLogger(__name__)

BASE = "https://aiesec.org"
PROGRAMME_KIND = {"global-talent": "internship", "global-volunteer": "volunteer", "global-teacher": "volunteer"}
_LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
_OPP_URL_RE = re.compile(r"^https://aiesec\.org/opportunity/([a-z-]+)/(\d+)$")
_REF_ID_RE = re.compile(r"[0-9]{1,12}")
_REF_PATH_RE = re.compile(r"/opportunity/([a-z-]+)/([0-9]{1,12})/?")
_PUSH_RE = re.compile(r"self\.__next_f\.push\((\[.*?\])\)</script>", re.S)
_FLIGHT_LINE_RE = re.compile(r"^[0-9a-f]+:(\[.*)$")
_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_COUNTRY_RE = re.compile(r"[A-Za-z][A-Za-z .'()-]*")
MAX_DESCRIPTION = 6000


def sitemap_locs(text: str) -> list[str]:
    return [htmllib.unescape(u) for u in _LOC_RE.findall(text)]


def flight_payload(page: str) -> str:
    parts = []
    for raw in _PUSH_RE.findall(page):
        try:
            arr = json.loads(raw)
        except ValueError:
            continue
        if isinstance(arr, list) and len(arr) == 2 and arr[0] == 1 and isinstance(arr[1], str):
            parts.append(arr[1])
    return "\n".join(parts)


def find_props(page: str) -> dict | None:
    """Return the opportunity record (the props object that holds detailsSummary) or None."""
    for line in flight_payload(page).split("\n"):
        m = _FLIGHT_LINE_RE.match(line)
        if not m:
            continue
        try:
            node = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(node, list) and len(node) >= 4 and isinstance(node[3], dict) and "detailsSummary" in node[3]:
            return node[3]
    return None


def _names(items) -> list[str]:
    if not isinstance(items, list):
        return []
    return [str(i["constant_name"]) for i in items if isinstance(i, dict) and i.get("constant_name")]


def _iso(value) -> str | None:
    return value[:10] if isinstance(value, str) and _ISO_RE.match(value) else None


def country_from_location(location: str) -> str:
    """Last comma part of the published location, accents removed. Heuristic: '' when not Latin text."""
    if "," not in location:
        return ""
    part = location.rsplit(",", 1)[-1].strip()
    plain = unicodedata.normalize("NFKD", part).encode("ascii", "ignore").decode()
    return plain if _COUNTRY_RE.fullmatch(plain) else ""


def opportunity_ref(ref, programmes: list[str]) -> list[tuple[str, str]]:
    """(programme, url) pairs for one opportunity_ids entry: a numeric id, or an aiesec.org opportunity URL.

    A bare id is tried under every programme in the filter, because the id alone does not name one. A URL keeps
    its own programme, which must be in the filter. Anything else gives []. Only the canonical
    https://aiesec.org/opportunity/<programme>/<id> URL is ever requested, never the entry's own text.
    """
    text = str(ref or "").strip()
    if _REF_ID_RE.fullmatch(text):
        return [(p, f"{BASE}/opportunity/{p}/{text}") for p in programmes]
    try:
        parts = urlsplit(text if "://" in text else "https://" + text)
    except ValueError:
        return []
    if (parts.hostname or "").lower() not in ("aiesec.org", "www.aiesec.org"):
        return []
    m = _REF_PATH_RE.fullmatch(parts.path)
    if m is None or m.group(1) not in programmes:
        return []
    return [(m.group(1), f"{BASE}/opportunity/{m.group(1)}/{m.group(2)}")]


def listed_candidates(refs, programmes: list[str]) -> list[tuple[str, str]]:
    """Candidates from the user's opportunity_ids, in the order given, without duplicates. Bad entries are logged."""
    if isinstance(refs, (str, int)):
        refs = [refs]
    out: list[tuple[str, str]] = []
    for ref in refs or []:
        pairs = opportunity_ref(ref, programmes)
        if not pairs:
            log.warning("aiesec: opportunity_ids entry skipped (not an aiesec.org id or URL for a programme in "
                        "programmes): %s", str(ref)[:80])
        for pair in pairs:
            if pair not in out:
                out.append(pair)
    return out


def matches(props: dict, keywords: list[str]) -> bool:
    """Keyword filter on the title, background names and skill names (whole words, case-insensitive)."""
    ds = props.get("detailsSummary") or {}
    eligibility = props.get("eligibilityData") or {}
    text = " ".join([str(props.get("title") or ""), *_names(ds.get("backgrounds")), *_names(eligibility.get("skills"))])
    return any(re.search(r"\b" + re.escape(k) + r"\b", text, re.IGNORECASE) for k in keywords)


def to_opportunity(props: dict, programme: str, fee_note: str = "") -> Opportunity | None:
    """Build an Opportunity from the record. Returns None for an unusable or closed record."""
    opp_id = str(props.get("id") or "")
    if not opp_id.isdigit():
        return None
    slots = [s for s in ((props.get("availableSlots") or {}).get("availableSlots") or []) if isinstance(s, dict)]
    live = [s for s in slots if s.get("status") == "live"]
    if slots and not live:
        return None  # every slot is closed on AIESEC's side
    ds = props.get("detailsSummary") or {}
    role = props.get("role") or {}
    specs = ds.get("specificsInfo") or {}
    title = str(props.get("title") or ds.get("title") or "").strip()
    if not title:
        return None
    location = str(props.get("location") or ds.get("location") or "").strip()
    starts = sorted(s for s in (_iso(x.get("start_date")) for x in live) if s)
    ends = sorted(s for s in (_iso(x.get("end_date")) for x in live) if s)
    deadlines = sorted(s for s in (_iso(x.get("applications_close_date")) for x in live) if s)
    duration_weeks = None
    if starts and ends:
        try:
            duration_weeks = round((date.fromisoformat(ends[-1]) - date.fromisoformat(starts[0])).days / 7)
        except ValueError:
            duration_weeks = None
    opp_type = props.get("opportunityType")
    remote = {"physical": False, "virtual": True, "remote": True, "online": True}.get(str(opp_type), None)
    description = str(role.get("description") or "").strip()[:MAX_DESCRIPTION]
    currency = (specs.get("salary_currency") or {}).get("alphabetic_code")
    return Opportunity(
        source="aiesec",
        source_id=opp_id,
        title=title,
        org=str(ds.get("companyName") or (props.get("company") or {}).get("name") or "").strip(),
        url=f"{BASE}/opportunity/{programme}/{opp_id}",
        kind=PROGRAMME_KIND.get(programme, "other"),
        location=location,
        country=country_from_location(location),
        remote=remote,
        description=description,
        posted=None,
        deadline=deadlines[0] if deadlines else None,
        apply_email=None,
        tags=_names(ds.get("backgrounds")),
        extra={
            "programme": programme,
            "opportunity_type": opp_type,
            "salary": specs.get("salary"),
            "salary_currency": currency,
            "salary_periodicity": specs.get("salary_periodicity"),
            "start_date": starts[0] if starts else None,
            "end_date": ends[-1] if ends else None,
            "duration_weeks": duration_weeks,
            "openings": sum(int(s.get("available_openings") or 0) for s in live),
            "languages": _names(ds.get("languages")),
            "fee_note": fee_note,
        },
    )


def _load(http, programme: str, url: str, fee_note: str, keywords: list[str] | None) -> Opportunity | None:
    """Fetch and read one opportunity page. keywords=None skips the keyword filter. Returns None when not usable."""
    try:
        props = find_props(http.get_text(url))
        if props is None or (keywords and not matches(props, keywords)):
            return None
        return to_opportunity(props, programme, fee_note)
    except Exception as e:  # one bad item never breaks the source
        log.warning("aiesec: skipped %s: %s", url, e)
        return None


@register
class AIESEC(Source):
    name = "aiesec"
    title = "AIESEC global programmes"
    homepage = "https://aiesec.org"
    domains = ("aiesec.org",)
    kinds = ("internship", "volunteer")
    default_config = {
        "programmes": ["global-talent"],
        "opportunity_ids": [],
        "keywords": ["software", "developer", "data", "ai", "it", "cyber"],
        "max_items": 200,
        "fee_note": "AIESEC charges a programme fee only after you are accepted; check the amount with your local AIESEC office.",
    }

    def candidates(self, http, programmes: list[str]) -> list[tuple[str, str]]:
        """(programme, opportunity url) pairs from the sitemap, in sitemap order, without duplicates."""
        index_urls = sitemap_locs(http.get_text(f"{BASE}/sitemap.xml"))
        found: list[tuple[str, str]] = []
        seen: set[str] = set()
        for sitemap_url in index_urls:
            try:
                locs = sitemap_locs(http.get_text(sitemap_url))
            except Exception as e:  # one broken sitemap never breaks the source
                log.warning("aiesec: sitemap %s skipped: %s", sitemap_url, e)
                continue
            for loc in locs:
                m = _OPP_URL_RE.match(loc)
                if m and m.group(1) in programmes and loc not in seen:
                    seen.add(loc)
                    found.append((m.group(1), loc))
        return found

    def fetch(self, http, cfg: dict):
        raw = cfg.get("programmes")
        if isinstance(raw, str):
            raw = [raw]
        programmes = [p for p in raw if p in PROGRAMME_KIND] if raw else list(PROGRAMME_KIND)
        keywords = [str(k).lower() for k in (cfg.get("keywords") or []) if str(k).strip()]
        limit = int(cfg.get("max_items") or 200)
        fee_note = str(cfg.get("fee_note") or "")
        seen: set[str] = set()
        count = 0
        # 1. Ids and URLs the user listed: fetched first, without the keyword filter.
        for programme, url in listed_candidates(cfg.get("opportunity_ids"), programmes):
            if count >= limit:
                return
            seen.add(url)
            opp = _load(http, programme, url, fee_note, keywords=None)
            if opp is not None:
                count += 1
                yield opp
        # 2. The sitemap, with the keyword filter. Items already yielded above are skipped.
        if count >= limit:
            return
        for programme, url in self.candidates(http, programmes):
            if count >= limit:
                return
            if url in seen:
                continue
            seen.add(url)
            opp = _load(http, programme, url, fee_note, keywords)
            if opp is not None:
                count += 1
                yield opp
