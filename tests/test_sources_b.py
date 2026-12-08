"""Offline tests for the sources aiesec, euraxess and daad.

No network: a FakeSession answers every request from tests/fixtures. The real oppilot.http.Http runs on
top of it, so the domain and https checks are exercised too.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import unquote_plus

import requests

from oppilot.http import Http
from oppilot.models import KINDS
from oppilot.sources import aiesec, daad, euraxess
from oppilot.sources.base import REGISTRY

FX = Path(__file__).parent / "fixtures"


def fx(name: str) -> str:
    return (FX / name).read_text(encoding="utf-8")


class FakeResponse:
    def __init__(self, url: str, text: str, status: int):
        self.url = url
        self.text = text
        self.content = text.encode("utf-8")
        self.status_code = status
        self.history: list = []
        self.is_redirect = False

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} for {self.url}")


class FakeSession:
    """Stands in for requests.Session. Records every requested URL, answers from a handler(url) -> (status, text)."""

    def __init__(self, handler):
        self.handler = handler
        self.headers: dict = {}
        self.calls: list[str] = []

    def request(self, method, url, params=None, **kw):
        full = requests.Request(method, url, params=params).prepare().url
        self.calls.append(full)
        status, text = self.handler(full)
        return FakeResponse(full, text, status)


def routes(table: dict[str, str]):
    """Handler that serves fixture files by exact URL and answers 404 for anything else."""
    def handle(url: str):
        if url in table:
            return 200, fx(table[url])
        return 404, "<html>not found</html>"
    return handle


def make_http(domains, handler) -> tuple[Http, FakeSession]:
    session = FakeSession(handler)
    return Http(domains, delay=0, timeout=5, retries=0, session=session), session


def collect(source, http, cfg: dict) -> list:
    return list(source.fetch(http, {**source.default_config, **cfg}))


# ---------------------------------------------------------------- registry

def test_sources_registered_with_valid_metadata():
    for name, cls in [("aiesec", aiesec.AIESEC),
                      ("euraxess", euraxess.Euraxess), ("daad", daad.Daad)]:
        assert REGISTRY[name] is cls
        assert cls.name == name
        assert cls.domains and all(d == d.lower() for d in cls.domains)
        assert cls.homepage.startswith("https://")
        assert cls.kinds and all(k in KINDS for k in cls.kinds)


def test_aiesec_default_config_matches_plan():
    cfg = aiesec.AIESEC.default_config
    assert cfg["programmes"] == ["global-talent"]
    assert cfg["keywords"] == ["software", "developer", "data", "ai", "it", "cyber"]
    assert cfg["max_items"] == 200
    assert cfg["fee_note"].startswith("AIESEC charges a programme fee only after you are accepted")


# ---------------------------------------------------------------- aiesec

AIESEC_ROUTES = {
    "https://aiesec.org/sitemap.xml": "aiesec_sitemap_index.xml",
    "https://aiesec.org/sitemap-0.xml": "aiesec_sitemap_0_trimmed.xml",
    "https://aiesec.org/server-sitemap.xml": "aiesec_server_sitemap_trimmed.xml",
    "https://aiesec.org/opportunity/global-talent/1341957": "aiesec_global_talent_1341957.html",
    "https://aiesec.org/opportunity/global-talent/1341535": "aiesec_global_talent_1341535.html",
    "https://aiesec.org/opportunity/global-talent/1341749": "aiesec_global_talent_1341749.html",
}
AIESEC_CANDIDATES = [
    "https://aiesec.org/opportunity/global-talent/1341957",
    "https://aiesec.org/opportunity/global-talent/1341535",
    "https://aiesec.org/opportunity/global-talent/1341749",
    "https://aiesec.org/opportunity/global-talent/1330678",
]


def test_aiesec_candidates_are_unique_global_talent_urls_in_sitemap_order():
    http, session = make_http(aiesec.AIESEC.domains, routes(AIESEC_ROUTES))
    got = aiesec.AIESEC().candidates(http, ["global-talent"])
    assert [u for _, u in got] == AIESEC_CANDIDATES
    assert {p for p, _ in got} == {"global-talent"}
    assert all(c.startswith("https://aiesec.org/") for c in session.calls)


def test_aiesec_to_opportunity_fields_from_page():
    props = aiesec.find_props(fx("aiesec_global_talent_1341957.html"))
    assert props is not None and props["id"] == "1341957"
    opp = aiesec.to_opportunity(props, "global-talent", "FEE")
    assert opp.uid == "aiesec:1341957"
    assert opp.title == "Operations Digital Analyst"
    assert opp.org == "Nestlé"
    assert opp.location == "Panamá, Provincia de Panamá, Panamá"
    assert opp.country == "Panama"
    assert opp.kind == "internship"
    assert opp.remote is False
    assert opp.url == "https://aiesec.org/opportunity/global-talent/1341957"
    assert opp.deadline == "2027-01-03"
    assert opp.extra["start_date"] == "2027-01-04" and opp.extra["end_date"] == "2027-08-03"
    assert opp.extra["duration_weeks"] == 30
    assert opp.extra["salary"] == 1500 and opp.extra["salary_currency"] == "USD"
    assert opp.extra["fee_note"] == "FEE"
    assert opp.description.startswith("Provide specialized digital")
    assert len(opp.description) <= aiesec.MAX_DESCRIPTION


def test_aiesec_country_heuristic():
    assert aiesec.country_from_location("Cairo, Cairo Governorate, Egypt") == "Egypt"
    assert aiesec.country_from_location("Nugegoda, Sri Lanka") == "Sri Lanka"
    assert aiesec.country_from_location("日本、愛知県名古屋市") == ""
    assert aiesec.country_from_location("Berlin") == ""


def test_aiesec_fetch_applies_keyword_filter_and_skips_missing_pages():
    http, session = make_http(aiesec.AIESEC.domains, routes(AIESEC_ROUTES))
    items = collect(aiesec.AIESEC(), http, {})
    # 1341957 (Nestlé) has no keyword in title, background or skills, so it is filtered out.
    # 1330678 is not in the route table, so it answers 404 and is skipped without breaking the run.
    assert [o.source_id for o in items] == ["1341535", "1341749"]
    assert all(o.kind == "internship" for o in items)
    assert all(c.startswith("https://aiesec.org/") for c in session.calls)


def test_aiesec_fetch_without_keywords_keeps_every_live_item():
    http, _ = make_http(aiesec.AIESEC.domains, routes(AIESEC_ROUTES))
    items = collect(aiesec.AIESEC(), http, {"keywords": []})
    assert [o.source_id for o in items] == ["1341957", "1341535", "1341749"]


def test_aiesec_fetch_honours_max_items():
    http, _ = make_http(aiesec.AIESEC.domains, routes(AIESEC_ROUTES))
    items = collect(aiesec.AIESEC(), http, {"keywords": [], "max_items": 1})
    assert [o.source_id for o in items] == ["1341957"]


def test_aiesec_closed_slots_are_skipped():
    closed_html = fx("aiesec_global_talent_1341535.html").replace(
        '\\"status\\":\\"live\\"', '\\"status\\":\\"closed\\"')
    assert closed_html != fx("aiesec_global_talent_1341535.html")
    table = dict(AIESEC_ROUTES)
    handler = routes(table)

    def handle(url):
        if url == "https://aiesec.org/opportunity/global-talent/1341535":
            return 200, closed_html
        return handler(url)

    http, _ = make_http(aiesec.AIESEC.domains, handle)
    items = collect(aiesec.AIESEC(), http, {})
    assert "1341535" not in [o.source_id for o in items]


def test_aiesec_non_flight_page_is_skipped():
    handler = routes(AIESEC_ROUTES)

    def handle(url):
        if url == "https://aiesec.org/opportunity/global-talent/1341535":
            return 200, "<html><body>no record here</body></html>"
        return handler(url)

    http, _ = make_http(aiesec.AIESEC.domains, handle)
    items = collect(aiesec.AIESEC(), http, {})
    assert [o.source_id for o in items] == ["1341749"]


def test_aiesec_default_config_has_no_user_ids():
    assert aiesec.AIESEC.default_config["opportunity_ids"] == []


def test_aiesec_opportunity_refs_accept_ids_and_urls_only_for_the_programme_filter():
    refs = [
        "1341957",
        42,
        " https://www.aiesec.org/opportunity/global-talent/1341749/?utm=share ",
        "aiesec.org/opportunity/global-talent/1341535",
        "https://aiesec.org/opportunity/global-volunteer/1341535",  # programme not in the filter
        "https://example.com/opportunity/global-talent/1341535",    # other host
        "https://aiesec.org/opportunity/global-talent/abc",         # not a number
        "", None, "lots of words",
    ]
    got = [url for ref in refs for _, url in aiesec.opportunity_ref(ref, ["global-talent"])]
    assert got == [
        "https://aiesec.org/opportunity/global-talent/1341957",
        "https://aiesec.org/opportunity/global-talent/42",
        "https://aiesec.org/opportunity/global-talent/1341749",
        "https://aiesec.org/opportunity/global-talent/1341535",
    ]
    # a bare id is tried under every programme in the filter
    assert [p for p, _ in aiesec.opportunity_ref("1341957", ["global-talent", "global-teacher"])] == [
        "global-talent", "global-teacher"]


def test_aiesec_user_ids_come_first_and_skip_the_keyword_filter():
    cfg = {"opportunity_ids": ["1341957", "https://aiesec.org/opportunity/global-talent/1341749/"]}
    http, _ = make_http(aiesec.AIESEC.domains, routes(AIESEC_ROUTES))
    items = collect(aiesec.AIESEC(), http, cfg)
    # 1341957 has no keyword match, but the user listed it, so it is kept. Later sitemap copies are not repeated.
    assert [o.source_id for o in items] == ["1341957", "1341749", "1341535"]
    assert items[0].url == "https://aiesec.org/opportunity/global-talent/1341957"


def test_aiesec_user_ids_are_limited_by_the_programmes_filter():
    cfg = {"opportunity_ids": ["https://aiesec.org/opportunity/global-volunteer/1341535", "1341749"]}
    http, session = make_http(aiesec.AIESEC.domains, routes(AIESEC_ROUTES))
    items = collect(aiesec.AIESEC(), http, cfg)
    assert [o.source_id for o in items] == ["1341749", "1341535"]
    assert not any("global-volunteer" in c for c in session.calls)


def test_aiesec_empty_programmes_means_every_programme():
    # 1330678 has no talent page in the test routes (404), but a volunteer page is served here.
    table = {**AIESEC_ROUTES, "https://aiesec.org/opportunity/global-volunteer/1330678":
             "aiesec_global_talent_1341957.html"}
    http, session = make_http(aiesec.AIESEC.domains, routes(table))
    items = collect(aiesec.AIESEC(), http, {"programmes": [], "opportunity_ids": ["1330678"], "max_items": 1})
    assert [o.kind for o in items] == ["volunteer"]
    assert session.calls[:2] == ["https://aiesec.org/opportunity/global-talent/1330678",
                                 "https://aiesec.org/opportunity/global-volunteer/1330678"]


def test_aiesec_failed_user_id_does_not_stop_the_others():
    cfg = {"opportunity_ids": ["999999999", "1341749"]}
    http, _ = make_http(aiesec.AIESEC.domains, routes(AIESEC_ROUTES))
    items = collect(aiesec.AIESEC(), http, cfg)
    assert [o.source_id for o in items] == ["1341749", "1341535"]


# ---------------------------------------------------------------- euraxess

EU_ROUTES = {
    "https://euraxess.ec.europa.eu/jobs/search": "euraxess_jobs_search_trimmed.html",
    "https://euraxess.ec.europa.eu/jobs/485967": "euraxess_job_485967.html",
    "https://euraxess.ec.europa.eu/jobs/hosting/msca-postdoctoral-fellowship-2027-hosting-offer-computational-regulatory-genomics":
        "euraxess_job_hosting_msca.html",
}


def test_euraxess_listing_urls_exclude_query_links():
    urls = euraxess.listing_urls(fx("euraxess_jobs_search_trimmed.html"))
    assert urls == [
        "https://euraxess.ec.europa.eu/jobs/485967",
        "https://euraxess.ec.europa.eu/jobs/485976",
        "https://euraxess.ec.europa.eu/jobs/hosting/msca-postdoctoral-fellowship-2027-hosting-offer-computational-regulatory-genomics",
    ]
    assert not any("?" in u for u in urls)


def test_euraxess_phd_offer_fields():
    url = "https://euraxess.ec.europa.eu/jobs/485967"
    opp = euraxess.parse_detail(fx("euraxess_job_485967.html"), url)
    assert opp.uid == "euraxess:485967"
    assert opp.title == "Predoctoral researcher"
    assert opp.org == "IrsiCaixa AIDS Research Institute"
    assert opp.location == "Badalona, Spain" and opp.country == "Spain"
    assert opp.kind == "phd"
    assert opp.posted == "2026-12-08"
    assert opp.deadline == "2027-01-15"
    assert opp.apply_email == "jane@example.com"
    assert opp.extra["offer_starting_date"] == "2027-02-15"
    assert opp.extra["positions"] == "PhD Positions"
    assert opp.description.startswith("We are seeking")


def test_euraxess_hosting_offer_fields():
    url = "https://euraxess.ec.europa.eu/jobs/hosting/msca-postdoctoral-fellowship-2027-hosting-offer-computational-regulatory-genomics"
    opp = euraxess.parse_detail(fx("euraxess_job_hosting_msca.html"), url)
    assert opp.source_id.startswith("hosting-msca-postdoctoral-fellowship-2027")
    assert opp.title.startswith("MSCA Postdoctoral Fellowship 2027")
    assert opp.org == "INSERM"
    assert opp.country == "France" and opp.location == "Marseille, France"
    assert opp.kind == "scholarship"
    assert opp.deadline == "2027-06-15"
    assert opp.posted == "2026-12-08"


def test_euraxess_fetch_only_requests_query_free_urls_and_skips_gone_offers():
    http, session = make_http(euraxess.Euraxess.domains, routes(EU_ROUTES))
    items = collect(euraxess.Euraxess(), http, {})
    # 485976 has no fixture here (404), so it is skipped.
    assert [o.uid for o in items] == [
        "euraxess:485967",
        "euraxess:hosting-msca-postdoctoral-fellowship-2027-hosting-offer-computational-regulatory-genomics",
    ]
    assert all("?" not in c for c in session.calls)
    assert all(c.startswith("https://euraxess.ec.europa.eu/jobs") for c in session.calls)


# ---------------------------------------------------------------- daad

DAAD_API = "https://www2.daad.de/deutschland/studienangebote/international-programmes/api/solr/en/search.json"


def daad_handler(session_calls: list | None = None, fail_keyword: str | None = None):
    by_query = {
        '"computer science"': "daad_search_computer_science.json",
        '"artificial intelligence"': "daad_search_artificial_intelligence.json",
        '"cyber"': "daad_search_cyber.json",
    }

    def handle(url: str):
        q = unquote_plus(url.split("q=", 1)[1].split("&", 1)[0]) if "q=" in url else ""
        if fail_keyword and q == f'"{fail_keyword}"':
            return 500, "server error"
        return 200, fx(by_query.get(q, "daad_search_no_results.json"))

    return handle


def test_daad_deadline_parsing():
    assert daad.deadline_from("Register by 15 January 2027 + 1 more") == "2027-01-15"
    assert daad.deadline_from("<p>Register by <strong>31 May 2027</strong></p>") == "2027-05-31"
    assert daad.deadline_from("This programme has no deadline.") is None
    assert daad.deadline_from("<p>Winter semester application period: 15 April to 8 June</p>") is None


def test_daad_programme_fields():
    course = json.loads(fx("daad_search_computer_science.json"))["courses"][0]
    assert course["id"] == 8922
    opp = daad.to_opportunity(course)
    assert opp.uid == "daad:8922"
    assert opp.title == "AI Engineering of Autonomous Systems"
    assert opp.org == "Technische Hochschule Ingolstadt"
    assert opp.location == "Ingolstadt" and opp.country == "Germany"
    assert opp.kind == "masters"
    assert opp.deadline == "2027-01-15"
    assert opp.url == "https://www2.daad.de/deutschland/studienangebote/international-programmes/en/detail/8922/"
    assert "Duration: 3 semesters" in opp.description
    assert opp.extra["tuition_fees"] == "Tuition varies"


def test_daad_fetch_queries_each_keyword_and_dedupes_across_them():
    calls: list[str] = []
    handler = daad_handler()

    def record(url):
        calls.append(url)
        return handler(url)

    http, session = make_http(daad.Daad.domains, record)
    items = collect(daad.Daad(), http, {})
    # computer science: 8922, 6318, 11263; AI repeats 8922 and 11263 and adds 9894; cyber adds 8305, 9691
    assert [o.source_id for o in items] == ["8922", "6318", "11263", "9894", "8305", "9691"]
    assert len(session.calls) == 4  # one page per keyword, no further pages (fixtures are shorter than the page size)
    for c in session.calls:
        assert c.startswith(DAAD_API + "?")
        assert "degree%5B%5D=2" in c and "limit=50" in c and "offset=0" in c
    assert all(o.kind == "masters" and o.country == "Germany" for o in items)


def test_daad_failed_keyword_does_not_stop_the_others():
    http, _ = make_http(daad.Daad.domains, daad_handler(fail_keyword="cyber"))
    items = collect(daad.Daad(), http, {})
    assert [o.source_id for o in items] == ["8922", "6318", "11263", "9894"]


def test_daad_fetch_honours_max_items():
    http, _ = make_http(daad.Daad.domains, daad_handler())
    items = collect(daad.Daad(), http, {"max_items": 4})
    assert len(items) == 4
