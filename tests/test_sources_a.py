"""Offline tests for the ats, un_careers and arbeitnow sources.

Responses come from tests/fixtures (real API responses, trimmed on 2026-12-08) through a FakeHttp.
The synthetic items in the visa test and the bad-job test are inline on purpose: they test error paths.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from oppilot.http import DomainNotAllowed, Http
from oppilot.models import KINDS
from oppilot.sources import arbeitnow, ats, un_careers  # noqa: F401  (import registers the sources)
from oppilot.sources.ats import clean_text, day, employment_tags, guess_kind
from oppilot.sources.base import REGISTRY
from oppilot.sources.un_careers import ny_day

FIX = Path(__file__).parent / "fixtures"
GH = "https://boards-api.greenhouse.io/v1/boards/figma/jobs?content=true"
LV = "https://api.lever.co/v0/postings/spotify?mode=json"
ASH = "https://api.ashbyhq.com/posting-api/job-board/linear?includeCompensation=false"
WK = "https://apply.workable.com/api/v1/widget/accounts/huggingface?details=true"
RT = "https://bunq.recruitee.com/api/offers/"
PE = "https://personio.jobs.personio.de/xml"
UN = "https://careers.un.org/api/public/opening/jo/list/filteredV2/en"
AB1 = "https://www.arbeitnow.com/api/job-board-api?page=1"
AB2 = "https://www.arbeitnow.com/api/job-board-api?page=2"


def fixture_json(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def fixture_text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


class FakeHttp:
    """Answers by URL. A value that is an Exception is raised, a callable gets the POST payload."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.calls: list[str] = []
        self.payloads: list[dict] = []

    def _value(self, url: str, payload=None):
        self.calls.append(url)
        value = self.routes.get(url)
        if value is None:
            raise RuntimeError(f"no fake route for {url}")
        if isinstance(value, Exception):
            raise value
        if callable(value):
            value = value(payload)
        return copy.deepcopy(value)

    def get_json(self, url, **kw):
        return self._value(url)

    def get_text(self, url, **kw):
        return self._value(url)

    def get(self, url, **kw):
        return SimpleNamespace(status_code=200, text=self._value(url))

    def post_json(self, url, payload, **kw):
        self.payloads.append(copy.deepcopy(payload))
        return self._value(url, payload)


def run_ats(routes: dict, boards: list[dict]):
    http = FakeHttp(routes)
    out = list(REGISTRY["ats"]().fetch(http, {"boards": boards}))
    return out, http


def board(ats_name: str, slug: str, company: str) -> dict:
    return {"ats": ats_name, "slug": slug, "company": company}


def ats_routes() -> dict:
    return {
        GH: fixture_json("ats_greenhouse.json"),
        LV: fixture_json("ats_lever.json"),
        ASH: fixture_json("ats_ashby.json"),
        WK: fixture_json("ats_workable.json"),
        RT: fixture_json("ats_recruitee.json"),
        PE: fixture_text("ats_personio.xml"),
    }


# ---------- registry and helpers ----------

@pytest.mark.parametrize("name", ["ats", "un_careers", "arbeitnow"])
def test_registry_entry_is_complete(name):
    cls = REGISTRY[name]
    src = cls()
    assert src.name == name
    assert src.title
    assert src.domains and all(isinstance(d, str) and d for d in src.domains)
    assert set(src.kinds) <= set(KINDS)
    assert isinstance(src.default_config, dict)


def test_ats_domains_cover_every_board_host_and_nothing_else():
    http = Http(REGISTRY["ats"].domains)
    for url in (GH, LV, ASH, WK, RT, PE):
        http.check(url)
    with pytest.raises(DomainNotAllowed):
        http.check("https://api.smartrecruiters.com/v1/companies/acme/postings")


def test_clean_text_keeps_block_lines_and_is_trimmed():
    text = clean_text("<p>Hello <strong>world</strong>!</p><ul><li>One</li><li>Two</li></ul>")
    assert text == "Hello world!\nOne\nTwo"
    assert len(clean_text("<p>" + "x" * 9000 + "</p>")) == 6000


def test_day_accepts_iso_utc_text_and_epoch():
    assert day("2025-01-28T18:57:29-05:00") == "2025-01-28"
    assert day("2026-12-03 13:26:40 UTC") == "2026-12-03"
    assert day(1796072328947) == "2026-11-30"  # epoch milliseconds (Lever)
    assert day(1796741127) == "2026-12-08"  # epoch seconds (Arbeitnow)
    assert day(None) is None and day("") is None and day("soon") is None


def test_guess_kind_from_title_words():
    assert guess_kind("2027 Summer Internship, Research Scientist") == "internship"
    assert guess_kind("Werkstudent*in Business Development") == "internship"
    assert guess_kind("Graduate Software Engineer") == "graduate"
    assert guess_kind("Senior Backend Engineer") == "job"
    assert guess_kind("Internal Tools Engineer") == "job"  # "Internal" is not "intern"


def test_ny_day_uses_new_york_calendar_day():
    assert ny_day("2026-12-15T04:59:59.000Z") == "2026-12-14"  # 23:59 on Dec 14 in New York
    assert ny_day("2026-07-15T04:59:59.000Z") == "2026-07-15"  # EDT, still the 15th at 00:59
    assert ny_day(None) is None and ny_day("not a date") is None


# ---------- ats boards from real fixtures ----------

def test_greenhouse_fixture_fields():
    out, http = run_ats(ats_routes(), [board("greenhouse", "figma", "Figma")])
    assert http.calls == [GH]
    assert len(out) == 3
    first = out[0]
    assert first.source == "ats"
    assert first.source_id == "greenhouse:figma:6233043004"
    assert first.uid == "ats:greenhouse:figma:6233043004"
    assert first.org == "Figma"
    assert first.title == "AI Engineer, Internal Tools"
    assert first.url == "https://boards.greenhouse.io/figma/jobs/6233043004?gh_jid=6233043004"
    assert first.posted == "2026-10-27"
    assert first.country == "United States"
    assert first.kind == "job"
    assert first.tags == ["Business Operations"]
    for opp in out:
        assert opp.description and "&lt;" not in opp.description and "<" not in opp.description
        assert len(opp.description) <= 6000


def test_lever_fixture_fields_and_internship_kind():
    out, _ = run_ats(ats_routes(), [board("lever", "spotify", "Spotify")])
    assert len(out) == 3
    first = out[0]
    assert first.source_id == "lever:spotify:a7434f24-4a92-4771-9a5e-82d3f73da02f"
    assert first.kind == "internship"
    assert first.country == "United Kingdom"  # Lever gives a country code, GB
    assert first.posted == "2026-11-30"
    assert first.url == "https://jobs.lever.co/spotify/a7434f24-4a92-4771-9a5e-82d3f73da02f"
    assert first.description and "<" not in first.description


def test_ashby_fixture_remote_flag_and_dates():
    out, _ = run_ats(ats_routes(), [board("ashby", "linear", "Linear")])
    assert len(out) == 3
    assert out[0].source_id == "ashby:linear:d3bc1ced-3ce4-4086-a050-555055dbb1ff"
    assert out[0].remote is True
    assert out[0].posted == "2021-04-27"
    assert out[0].url == "https://jobs.ashbyhq.com/linear/d3bc1ced-3ce4-4086-a050-555055dbb1ff"


def test_workable_fixture_country_and_remote():
    out, _ = run_ats(ats_routes(), [board("workable", "huggingface", "Hugging Face")])
    assert len(out) == 3
    first = out[0]
    assert first.source_id == "workable:huggingface:81B46579FE"
    assert first.country == "France"
    assert first.remote is True
    assert first.url == "https://apply.workable.com/j/81B46579FE"
    assert first.description


def test_recruitee_fixture_fields():
    out, _ = run_ats(ats_routes(), [board("recruitee", "bunq", "bunq")])
    assert len(out) == 3
    first = out[0]
    assert first.source_id == "recruitee:bunq:2854395"
    assert first.country == "Netherlands"
    assert first.url == "https://careers.bunq.com/o/product-owner-reporting"
    assert first.posted == "2026-12-03"
    assert first.deadline is None
    assert first.description


def test_personio_fixture_fields():
    out, _ = run_ats(ats_routes(), [board("personio", "personio", "Personio")])
    assert len(out) == 3
    first = out[0]
    assert first.source_id == "personio:personio:2919711"
    assert first.url == "https://personio.jobs.personio.de/job/2919711"
    assert first.location == "Berlin, Munich"
    assert first.posted == "2026-12-03"
    assert first.description == ""  # this feed carries no description text


def test_personio_feed_with_doctype_is_refused():
    evil = '<?xml version="1.0"?><!DOCTYPE workzag-jobs [<!ENTITY a "x">]><workzag-jobs/>'
    out, _ = run_ats({PE: evil}, [board("personio", "personio", "Personio")])
    assert out == []
    assert any("DTD" in e for e in ats.ERRORS)


# ---------- ats error handling ----------

def test_bad_job_is_skipped_and_the_rest_kept():
    good = fixture_json("ats_greenhouse.json")
    data = {"jobs": [good["jobs"][0], "broken", {"id": 9, "title": "No url"}, good["jobs"][1]]}
    out, _ = run_ats({GH: data}, [board("greenhouse", "figma", "Figma")])
    assert [o.source_id.split(":")[-1] for o in out] == ["6233043004", "5426468004"]
    assert ats.ERRORS == []


def test_failed_board_is_reported_and_others_still_load():
    routes = ats_routes()
    routes[GH] = RuntimeError("HTTP 500")
    out, http = run_ats(routes, [board("greenhouse", "figma", "Figma"), board("lever", "spotify", "Spotify")])
    assert len(out) == 3 and all(o.source_id.startswith("lever:") for o in out)
    assert len(ats.ERRORS) == 1 and ats.ERRORS[0].startswith("greenhouse:figma:")


def test_smartrecruiters_and_bad_slugs_are_never_requested():
    boards = [
        board("smartrecruiters", "acme", "Acme"),
        board("greenhouse", "../evil", "Evil"),
        board("unknown", "acme", "Acme"),
        {"ats": "lever"},
    ]
    out, http = run_ats(ats_routes(), boards)
    assert out == [] and http.calls == []
    assert len(ats.ERRORS) == 4
    assert any("smartrecruiters" in e for e in ats.ERRORS)


def test_default_config_has_no_boards():
    assert REGISTRY["ats"].default_config == {"boards": []}
    assert list(REGISTRY["ats"]().fetch(FakeHttp({}), {"boards": []})) == []


# ---------- un_careers ----------

def un_routes(first_page):
    def answer(payload):
        if payload["pagination"]["page"] == 0:
            return first_page
        return {"status": 1, "message": "Success.", "data": {"list": [], "count": 78}}
    return {UN: answer}


def test_un_fixture_fields_pagination_and_payload():
    http = FakeHttp(un_routes(fixture_json("un_careers_list.json")))
    out = list(REGISTRY["un_careers"]().fetch(http, REGISTRY["un_careers"].default_config))
    assert [p["pagination"]["page"] for p in http.payloads] == [0, 1]  # 78 jobs, 50 per page, stop on empty page
    assert http.payloads[0]["filterConfig"] == {"jle": [], "jc": ["INT"]}
    assert http.payloads[0]["pagination"]["itemPerPage"] == 50
    assert len(out) == 3
    first = out[0]
    assert first.source == "un_careers"
    assert first.source_id == "288900"
    assert first.uid == "un_careers:288900"
    assert first.title == "Political Affairs Intern"
    assert first.org == "Office for Disarmament Affairs"
    assert first.location == "KATHMANDU"
    assert first.url == "https://careers.un.org/jobSearchDescription/288900?language=en"
    assert first.kind == "internship"
    assert first.posted == "2026-12-08"
    assert first.deadline == "2026-12-14"
    assert first.country == ""
    assert "Kathmandu" in first.description


def test_un_category_names_and_keyword_filter():
    cfg = {"categories": ["Internship"], "keywords": ["beijing"], "max_pages": 1}
    http = FakeHttp(un_routes(fixture_json("un_careers_list.json")))
    out = list(REGISTRY["un_careers"]().fetch(http, cfg))
    assert http.payloads[0]["filterConfig"]["jc"] == ["INT"]
    assert [o.source_id for o in out] == ["289691"]


def test_un_failed_page_is_recorded_not_raised():
    http = FakeHttp({UN: RuntimeError("HTTP 503")})
    out = list(REGISTRY["un_careers"]().fetch(http, {"categories": ["INT"], "max_pages": 5}))
    assert out == []
    assert len(un_careers.ERRORS) == 1 and un_careers.ERRORS[0].startswith("page 0")


# ---------- arbeitnow ----------

def test_arbeitnow_fixture_fields_and_paging():
    routes = {AB1: fixture_json("arbeitnow.json"), AB2: {"data": [], "links": {"next": None}}}
    http = FakeHttp(routes)
    out = list(REGISTRY["arbeitnow"]().fetch(http, REGISTRY["arbeitnow"].default_config))
    assert http.calls == [AB1, AB2]  # page 1 links to page 2, page 2 is empty
    assert len(out) == 3
    first = out[0]
    assert first.source == "arbeitnow"
    assert first.source_id == "senior-specialist-market-planning-berlin-337979"
    assert first.title == "Senior Specialist, Market Planning"
    assert first.org == "Wolt - English"
    assert first.location == "Berlin, Germany"
    assert first.country == "Germany"
    assert first.posted == "2026-12-08"
    assert first.remote is False
    assert first.url.startswith("https://www.arbeitnow.com/jobs/companies/")
    werkstudent = out[2]
    assert werkstudent.kind == "internship"
    assert "Werkstudent" in werkstudent.tags


def test_arbeitnow_max_pages_limits_requests():
    http = FakeHttp({AB1: fixture_json("arbeitnow.json")})
    out = list(REGISTRY["arbeitnow"]().fetch(http, {"max_pages": 1}))
    assert http.calls == [AB1]
    assert len(out) == 3


def test_arbeitnow_visa_flag_goes_to_tags_when_present():
    item = {"slug": "x-1", "title": "Data Engineer", "url": "https://www.arbeitnow.com/jobs/x-1", "company_name": "X",
            "location": "Paris, France", "remote": False, "created_at": 1796741127, "tags": [], "job_types": [],
            "description": "<p>Hi</p>", "visa_sponsorship": True}  # synthetic item, tests the tag only
    http = FakeHttp({AB1: {"data": [item], "links": {"next": None}}})
    out = list(REGISTRY["arbeitnow"]().fetch(http, {"max_pages": 1}))
    assert out[0].tags == ["visa_sponsorship"]
    assert out[0].country == "France"


def test_arbeitnow_failed_page_is_recorded_not_raised():
    http = FakeHttp({AB1: RuntimeError("timeout")})
    out = list(REGISTRY["arbeitnow"]().fetch(http, {"max_pages": 3}))
    assert out == []
    assert arbeitnow.ERRORS and arbeitnow.ERRORS[0].startswith("page 1")


# ---------- working time and contract tags ----------
# The tags come only from what a feed states. Fixture items are real; the items built inline are copies of a
# real item with one field changed, so each test shows one rule.

@pytest.mark.parametrize("values, expected", [
    (("Full-time",), ["full-time"]),
    (("FullTime",), ["full-time"]),
    (("full time",), ["full-time"]),
    (("fulltime_permanent",), ["full-time"]),
    (("fulltime_fixed_term",), ["full-time", "temporary"]),
    (("Part time",), ["part-time"]),
    (("parttime_permanent",), ["part-time"]),
    (("Vollzeit",), ["full-time"]),
    (("Teilzeit",), ["part-time"]),
    (("Intern",), ["internship"]),
    (("Praktikum",), ["internship"]),
    (("Contract",), ["contract"]),
    (("Freelance",), ["contract"]),
    (("Temporary",), ["temporary"]),
    (("Befristeter Arbeitsvertrag",), ["temporary"]),
    # false-positive checks: no tag unless the feed says it
    (("Permanent",), []),
    (("Unbefristeter arbeitsvertrag",), []),  # "unbefristet" means permanent, not fixed-term
    (("Werkstudent",), []),
    (("working student",), []),
    (("Internal",), []),                      # "Internal" is not "intern"
    (("Full-Stack Engineer",), []),           # "full" alone is not full-time
    (("full-or-part-time",), []),             # names both: no hours tag
    (("Full-time", "Part time"), []),         # two fields disagree: no hours tag
    ((None, 7, ""), []),                      # values that are not text are ignored
])
def test_employment_tags_read_only_what_the_feed_states(values, expected):
    assert employment_tags(*values) == expected


def test_employment_title_hints_are_limited_to_hours_and_internship():
    assert employment_tags(title="AI Engineer (Part-time)") == ["part-time"]
    assert employment_tags(title="Full Time Data Engineer") == ["full-time"]
    assert employment_tags(title="Summer Internship, Data") == ["internship"]
    assert employment_tags(title="Contract Manager") == []  # contract is not read from a title
    assert employment_tags(title="Internal Tools Engineer") == []
    assert employment_tags(title=None) == [] and employment_tags(title=42) == []  # a title that is not text is skipped


def test_greenhouse_hours_come_from_metadata_or_title_never_the_description():
    base = fixture_json("ats_greenhouse.json")["jobs"][0]  # its description says "full time role": not read
    items = [
        {**base, "id": 1, "metadata": [{"name": "Employment Type", "value": "Part time"}]},
        {**base, "id": 2, "title": "Data Engineer (Part-time)", "metadata": None},
        {**base, "id": 3, "title": "Data Engineer (Part-time)",
         "metadata": [{"name": "Employment Type", "value": "Full time"}]},          # the two disagree
        {**base, "id": 4, "title": "Contract Manager", "metadata": [{"name": "Location Type", "value": "Contract"}]},
        {**base, "id": 5, "title": "Data Engineer",
         "metadata": [{"name": "Employment Type", "value": ["Intern", "Temporary"]}]},
        {**base, "id": 6, "metadata": None},
    ]
    out, _ = run_ats({GH: {"jobs": items}}, [board("greenhouse", "figma", "Figma")])
    tags = {o.source_id.rsplit(":", 1)[1]: o.tags for o in out}
    assert tags == {
        "1": ["Business Operations", "part-time"],
        "2": ["Business Operations", "part-time"],
        "3": ["Business Operations"],
        "4": ["Business Operations"],
        "5": ["Business Operations", "internship", "temporary"],
        "6": ["Business Operations"],
    }


def test_lever_commitment_becomes_a_tag():
    base = fixture_json("ats_lever.json")[0]  # commitment "Internship", department "Students"
    items = [
        base,
        {**base, "id": "lever-2", "categories": {**base["categories"], "commitment": "Full-time"}},
        {**base, "id": "lever-3", "categories": {**base["categories"], "commitment": "Permanent"}},
    ]
    out, _ = run_ats({LV: items}, [board("lever", "spotify", "Spotify")])
    assert [o.tags for o in out] == [["Students", "internship"], ["Students", "full-time"], ["Students"]]


def test_ashby_employment_type_becomes_a_tag():
    base = fixture_json("ats_ashby.json")["jobs"][0]  # employmentType "FullTime", department "Product"
    kinds = ["FullTime", "PartTime", "Intern", "Contract", "Temporary", "Permanent"]
    items = [{**base, "id": f"ashby-{i}", "employmentType": kind} for i, kind in enumerate(kinds)]
    out, _ = run_ats({ASH: {"jobs": items}}, [board("ashby", "linear", "Linear")])
    assert [o.tags for o in out] == [
        ["Product", "full-time"], ["Product", "part-time"], ["Product", "internship"],
        ["Product", "contract"], ["Product", "temporary"], ["Product"],
    ]


def test_workable_type_and_employment_type_become_tags():
    base = fixture_json("ats_workable.json")["jobs"][0]  # employment_type "Full-time", department "Open Source"
    items = [
        base,
        {**base, "shortcode": "PART1", "employment_type": "Part-time"},
        {**base, "shortcode": "PART2", "employment_type": "Contract", "type": "part"},
        {**base, "shortcode": "CONFL", "employment_type": "Full-time", "type": "part"},  # the two disagree
    ]
    out, _ = run_ats({WK: {"name": "Hugging Face", "jobs": items}}, [board("workable", "huggingface", "Hugging Face")])
    assert [o.tags for o in out] == [
        ["Open Source", "full-time"],
        ["Open Source", "part-time"],
        ["Open Source", "part-time", "contract"],
        ["Open Source"],
    ]


def test_recruitee_employment_type_code_becomes_tags():
    # codes in the fixture: fulltime_permanent, fulltime_permanent, fulltime_fixed_term
    offers = fixture_json("ats_recruitee.json")["offers"]
    out, _ = run_ats({RT: {"offers": offers}}, [board("recruitee", "bunq", "bunq")])
    assert [o.tags for o in out] == [
        ["full-time"],
        ["Support & Operations", "full-time"],
        ["Support & Operations", "full-time", "temporary"],
    ]
    base = offers[0]
    inline = [{**base, "id": 1, "employment_type_code": "parttime_permanent"},
              {**base, "id": 2, "employment_type_code": "internship"}]
    out, _ = run_ats({RT: {"offers": inline}}, [board("recruitee", "bunq", "bunq")])
    assert [o.tags for o in out] == [["part-time"], ["internship"]]


def test_personio_schedule_and_employment_type_become_tags():
    out, _ = run_ats({PE: fixture_text("ats_personio.xml")}, [board("personio", "personio", "Personio")])
    # schedules: "full-time", then two "full-or-part-time" (names both, so no hours tag)
    assert [o.tags for o in out] == [["Go to Market", "full-time"], ["Go to Market"], ["Go to Market"]]
    xml = (
        "<workzag-jobs>"
        "<position><id>7</id><office>Berlin</office><department>Sales</department><name>Sales Assistant</name>"
        "<employmentType>temporary</employmentType><schedule>part-time</schedule>"
        "<createdAt>2026-12-03T10:48:56+00:00</createdAt><applyUrl>https://personio.jobs.personio.de/job/7</applyUrl>"
        "</position>"
        "<position><id>8</id><office>Berlin</office><department>Sales</department><name>Sales Intern</name>"
        "<employmentType>intern</employmentType><schedule>full-or-part-time</schedule>"
        "<createdAt>2026-12-03T10:48:56+00:00</createdAt><applyUrl>https://personio.jobs.personio.de/job/8</applyUrl>"
        "</position>"
        "</workzag-jobs>"
    )
    out, _ = run_ats({PE: xml}, [board("personio", "personio", "Personio")])
    assert [o.tags for o in out] == [["Sales", "part-time", "temporary"], ["Sales", "internship"]]


def test_arbeitnow_job_types_keep_raw_tags_and_add_no_tag_when_silent():
    raw = fixture_json("arbeitnow.json")["data"]
    http = FakeHttp({AB1: {"data": raw, "links": {"next": None}}})
    out = list(REGISTRY["arbeitnow"]().fetch(http, {"max_pages": 1}))
    assert out[1].tags == ["Process Engineering", "Unbefristeter arbeitsvertrag", "berufserfahren"]
    assert out[2].tags == ["Business Development", "Werkstudent", "working student", "hilfstätigkeit / student"]


def test_arbeitnow_job_types_add_one_normalised_tag_per_kind():
    item = {"slug": "x-2", "title": "Data Intern", "url": "https://www.arbeitnow.com/jobs/x-2", "company_name": "X",
            "location": "Paris, France", "remote": False, "created_at": 1796741127, "tags": [],
            "job_types": ["Vollzeit", "Praktikum", "Befristeter Arbeitsvertrag"], "description": "<p>Hi</p>"}
    both = {**item, "slug": "x-3", "job_types": ["Teilzeit", "Vollzeit"]}  # names both hours: none added
    http = FakeHttp({AB1: {"data": [item, both], "links": {"next": None}}})
    out = list(REGISTRY["arbeitnow"]().fetch(http, {"max_pages": 1}))
    assert out[0].tags == ["Vollzeit", "Praktikum", "Befristeter Arbeitsvertrag",
                           "full-time", "internship", "temporary"]
    assert out[1].tags == ["Teilzeit", "Vollzeit"]  # both hours named: no normalised hours tag
