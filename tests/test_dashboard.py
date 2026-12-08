"""Tests for the local dashboard: security checks, profile and identity storage, offers, drafts, CV upload, search,
schedule and the `oppilot dashboard` command. A real server runs on an ephemeral 127.0.0.1 port in a thread.

Nothing touches the network or the user's own files: every config, store and private folder is inside tmp_path.
Personal details are Jane Doe / jane@example.com; identity values are obviously fake.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from conftest import TEST_DATA, FakeHttp
from oppilot import cli
from oppilot import schedule as schedule_mod
from oppilot.commands import dashboard as dashboard_cmd
from oppilot.config import deep_merge
from oppilot.dashboard import server as dash
from oppilot.models import Opportunity
from oppilot.scoring import ScoreResult
from oppilot.sources import all_sources
from oppilot.sources.base import REGISTRY, Source
from oppilot.store import Store

STATIC = Path(dash.__file__).parent / "static"
FAKE_URL = "https://example.org/api/jobs"
JOBS = [
    {"id": 1, "title": "Data Internship", "description": ""},
    {"id": 2, "title": "Senior Data Lead", "description": ""},
    {"id": 3, "title": "Python Intern", "description": "A registration fee applies."},
]


class FakeSource(Source):
    name = "fake_src"
    title = "Fake Source"
    homepage = "https://example.org"
    domains = ("example.org",)
    kinds = ("internship",)

    def fetch(self, http, cfg):
        for item in http.get_json(FAKE_URL):
            yield Opportunity(
                source=self.name, source_id=str(item["id"]), title=item["title"], org="Example Org",
                url=f"https://example.org/jobs/{item['id']}", kind="internship", location="Rabat, Morocco",
                country="Morocco", description=item.get("description", ""),
            )


def _config_data(extra: dict | None = None) -> dict:
    sources = {name: {"enabled": False} for name in all_sources()}
    data = deep_merge(TEST_DATA, {"sources": sources})
    return deep_merge(data, extra or {})


def _write_config(folder: Path, extra: dict | None = None) -> Path:
    path = folder / "config.yaml"
    path.write_text(yaml.safe_dump(_config_data(extra), allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


class Client:
    """Small HTTP client that sends the Host and token headers like the browser page does."""

    def __init__(self, srv: dash.DashboardServer):
        self.srv = srv
        self.port = srv.server_address[1]
        self.token = srv.token

    def request(self, method, path, body=None, *, token=True, host=None, origin=None, raw=None,
                content_type=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        hdrs = {"Host": host or f"127.0.0.1:{self.port}"}
        payload = raw
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        if content_type:
            hdrs["Content-Type"] = content_type
        if method == "POST" and token:
            hdrs[dash.TOKEN_HEADER] = self.token if token is True else token
        if origin:
            hdrs["Origin"] = origin
        hdrs.update(headers or {})
        conn.request(method, path, body=payload, headers=hdrs)
        res = conn.getresponse()
        data = res.read()
        conn.close()
        return res.status, data, res

    def call(self, method, path, body=None, **kw):
        status, data, res = self.request(method, path, body, **kw)
        return status, (json.loads(data.decode("utf-8")) if data else None)


@pytest.fixture
def start_dash(tmp_path):
    """Factory: start_dash(extra_config=None, cfg_dir=None) -> (srv, client). Every server is stopped at the end."""
    started: list[dash.DashboardServer] = []

    def start(extra: dict | None = None, cfg_dir: Path | None = None):
        folder = cfg_dir or tmp_path
        folder.mkdir(parents=True, exist_ok=True)
        cfg_path = _write_config(folder, extra)
        srv = dash.make_server(cfg_path, port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        return srv, Client(srv)

    yield start
    for srv in started:
        srv.shutdown()
        srv.server_close()


@pytest.fixture
def dash_client(start_dash):
    return start_dash()


def _seed(tmp_path: Path, make_opp) -> None:
    """Three offers: a good new one with a deadline, a blocked one, and a short-deadline one."""
    soon = (date.today() + timedelta(days=5)).isoformat()
    store = Store(tmp_path / "data" / "oppilot.db")
    store.upsert([
        (make_opp(source_id="1", title="Data Science Internship", url="https://jobs.example.org/1",
                  apply_email="jobs@example.org", deadline=None), ScoreResult(80, ["Title keywords: data"], [])),
        (make_opp(source_id="2", title="Senior Data Lead", url="https://jobs.example.org/2"),
         ScoreResult(60, [], ["Title has an excluded word: \"Senior\"."])),
        (make_opp(source_id="3", title="Python Intern", url="https://jobs.example.org/3", deadline=soon),
         ScoreResult(50, ["Kind: internship"], [])),
    ])
    store.close()


# ---- serving and security ---------------------------------------------------------------------------
def test_server_binds_only_to_loopback(start_dash):
    srv, _ = start_dash()
    assert srv.server_address[0] == "127.0.0.1"


def test_make_server_refuses_other_hosts_and_bad_ports(tmp_path):
    cfg = _write_config(tmp_path)
    for host in ("0.0.0.0", "localhost", "::1"):
        with pytest.raises(ValueError):
            dash.make_server(cfg, port=0, host=host)
    with pytest.raises(ValueError):
        dash.make_server(cfg, port=70000)


def test_index_has_a_token_and_no_outside_references(dash_client):
    srv, client = dash_client
    status, body, res = client.request("GET", "/")
    assert status == 200
    text = body.decode("utf-8")
    assert f'content="{srv.token}"' in text
    assert "__OPPILOT_TOKEN__" not in text
    assert '<script src="/static/app.js"' in text
    assert "<script>" not in text and " style=" not in text  # nothing inline, so the strict CSP can hold
    assert "http://" not in text and "https://" not in text
    assert res.getheader("Content-Security-Policy").startswith("default-src 'self'")
    assert res.getheader("Cache-Control") == "no-store"
    assert res.getheader("X-Frame-Options") == "DENY"


def test_each_run_gets_a_new_token(tmp_path):
    cfg = _write_config(tmp_path)
    first = dash.make_server(cfg, port=0)
    second = dash.make_server(cfg, port=0)
    try:
        assert first.token != second.token
        assert len(first.token) >= 40
    finally:
        first.server_close()
        second.server_close()


def test_static_files_are_served_but_nothing_else(dash_client):
    _, client = dash_client
    status, body, res = client.request("GET", "/static/app.js")
    assert status == 200 and "javascript" in res.getheader("Content-Type")
    status, body, res = client.request("GET", "/static/style.css")
    assert status == 200 and "text/css" in res.getheader("Content-Type")
    assert client.call("GET", "/static/index.html")[0] == 404
    assert client.call("GET", "/static/../../config.yaml")[0] == 404


def test_page_code_never_writes_html_from_data_and_loads_nothing_remote():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    html_text = (STATIC / "index.html").read_text(encoding="utf-8")
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert banned not in js
    for text in (js, css, html_text):
        assert not re.search(r"https?://", text)
        assert "@import" not in css


@pytest.mark.parametrize("host", ["evil.example:8765", "127.0.0.1:1", "192.168.1.5:PORT", "evil.example"])
def test_a_foreign_host_header_is_refused(dash_client, host):
    srv, client = dash_client
    host = host.replace("PORT", str(srv.server_address[1]))
    status, payload = client.call("GET", "/api/meta", host=host)
    assert status == 403
    assert "not allowed" in payload["error"]
    status, body, _ = client.request("GET", "/", host=host)
    assert status == 403
    assert b"__OPPILOT_TOKEN__" not in body and srv.token.encode() not in body


def test_localhost_and_loopback_host_names_are_accepted(dash_client):
    srv, client = dash_client
    port = srv.server_address[1]
    assert client.call("GET", "/api/meta", host=f"127.0.0.1:{port}")[0] == 200
    assert client.call("GET", "/api/meta", host=f"localhost:{port}")[0] == 200


def test_post_needs_the_token(dash_client):
    _, client = dash_client
    assert client.call("POST", "/api/profile", {}, token=False)[0] == 403
    status, payload = client.call("POST", "/api/profile", {}, token="not-the-token")
    assert status == 403
    assert "token" in payload["error"]
    assert client.call("POST", "/api/profile", {}, token=client.token)[0] == 200


def test_post_from_another_origin_is_refused(dash_client):
    srv, client = dash_client
    port = srv.server_address[1]
    assert client.call("POST", "/api/profile", {}, origin="https://evil.example")[0] == 403
    assert client.call("POST", "/api/profile", {}, origin=f"http://127.0.0.1:{port}")[0] == 200


def test_errors_are_json_including_unknown_routes_and_methods(dash_client):
    _, client = dash_client
    status, payload = client.call("GET", "/api/nope")
    assert status == 404 and "error" in payload
    status, payload = client.call("GET", "/elsewhere")
    assert status == 404 and "error" in payload
    status, payload = client.call("PUT", "/api/profile")
    assert status in (405, 501) and "error" in payload


def test_bad_json_is_a_clean_400(dash_client):
    _, client = dash_client
    status, body, _ = client.request("POST", "/api/profile", raw=b"{not json")
    assert status == 400 and "not valid JSON" in json.loads(body)["error"]
    status, body, _ = client.request("POST", "/api/profile", raw=b"[1, 2]")
    assert status == 400 and "JSON object" in json.loads(body)["error"]


def test_missing_config_gives_defaults_and_never_reads_the_working_folder(tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "config.yaml").write_text("profile:\n  name: Wrong Person\n", encoding="utf-8")
    monkeypatch.chdir(elsewhere)
    srv = dash.make_server(tmp_path / "fresh" / "config.yaml", port=0)
    _serve_in_thread(srv)
    try:
        client = Client(srv)
        status, meta = client.call("GET", "/api/meta")
        assert status == 200 and meta["config_exists"] is False
        status, profile = client.call("GET", "/api/profile")
        assert status == 200 and profile["profile"]["name"] == ""
        status, _ = client.call("POST", "/api/profile", {"name": "Jane Doe"})
        assert status == 200
        assert (tmp_path / "fresh" / "config.yaml").is_file()
    finally:
        srv.shutdown()
        srv.server_close()


def _serve_in_thread(srv):
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def test_saving_the_profile_creates_config_from_the_example_when_missing(tmp_path, monkeypatch):
    example = tmp_path / "example.yaml"
    example.write_text("drafting:\n  max_words: 333\n", encoding="utf-8")
    monkeypatch.setattr(dash, "example_path", lambda: example)
    srv = dash.make_server(tmp_path / "home" / "config.yaml", port=0)
    _serve_in_thread(srv)
    try:
        status, _ = Client(srv).call("POST", "/api/profile", {"name": "Jane Doe"}, token=True)
        assert status == 200
        saved = yaml.safe_load((tmp_path / "home" / "config.yaml").read_text(encoding="utf-8"))
        assert saved["drafting"]["max_words"] == 333
        assert saved["profile"]["name"] == "Jane Doe"
    finally:
        srv.shutdown()
        srv.server_close()


# ---- profile --------------------------------------------------------------------------------------
PROFILE = {
    "name": "Jane Doe", "email": "jane@example.com", "phone": "+000 00 000 000", "school": "Example University",
    "degree": "MSc Computer Science", "graduation": "2028-06", "nationality": "", "github": "github.com/jane-doe",
    "linkedin": "linkedin.com/in/jane-doe", "availability": "from 2028-01",
    "summary": "Final-year student who enjoys turning messy data into clear tools.",
    "languages": [{"language": "English", "level": "C1"}, {"language": "French", "level": "B2"}, {"language": "", "level": ""}],
    "skills": ["Python", "SQL", "python", "  Docker  "],
    "gpa": "16,2", "gpa_scale": "20",
}


def test_profile_round_trip_and_other_config_keys_survive(tmp_path, start_dash):
    srv, client = start_dash({"drafting": {"method": "template", "max_words": 150}, "schedule": {"time": "07:45"}})
    status, payload = client.call("POST", "/api/profile", PROFILE)
    assert status == 200 and payload["message"] == "Profile saved."
    status, got = client.call("GET", "/api/profile")
    profile = got["profile"]
    assert profile["name"] == "Jane Doe" and profile["email"] == "jane@example.com"
    assert profile["languages"] == [{"language": "English", "level": "C1"}, {"language": "French", "level": "B2"}]
    assert profile["skills"] == ["Python", "SQL", "Docker"]
    assert profile["gpa"] == "16.2" and profile["gpa_scale"] == "20"
    assert profile["graduation"] == "2028-06"
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert raw["profile"]["name"] == "Jane Doe"
    assert raw["profile"]["gpa"] == 16.2 and raw["profile"]["gpa_scale"] == 20
    assert raw["drafting"]["max_words"] == 150
    assert raw["schedule"]["time"] == "07:45"
    assert raw["search"]["max_years_experience"] == 1


@pytest.mark.parametrize("patch, message", [
    ({"email": "not-an-email"}, "Email"),
    ({"phone": "call me"}, "Phone"),
    ({"graduation": "June 2028"}, "Graduation month"),
    ({"gpa": "25", "gpa_scale": "20"}, "cannot be higher"),
    ({"gpa": "16.2", "gpa_scale": ""}, "both"),
    ({"languages": [{"language": "English", "level": "Z9"}]}, "Choose a level"),
    ({"languages": [{"language": "English", "level": "C1"}, {"language": "english", "level": "B1"}]}, "listed twice"),
    ({"skills": "Python, SQL"}, "Skills must be a list"),
    ({"name": "x" * 130}, "too long"),
])
def test_profile_rejects_bad_values(dash_client, patch, message):
    _, client = dash_client
    status, payload = client.call("POST", "/api/profile", {**PROFILE, **patch})
    assert status == 400
    assert message in payload["error"]


# ---- identity documents ------------------------------------------------------------------------------
IDENTITY = {"passport_number": "AB123456", "passport_expiry": "2031-05-20", "cin": "CIN-9876543"}


def test_identity_is_kept_in_a_private_0600_file_and_never_in_config_or_lists(tmp_path, start_dash):
    srv, client = start_dash()
    status, payload = client.call("POST", "/api/identity", {"set": IDENTITY})
    assert status == 200
    identity_file = tmp_path / "private" / "identity.yaml"
    assert identity_file.is_file()
    if os.name != "nt":
        assert identity_file.stat().st_mode & 0o777 == 0o600
    stored = yaml.safe_load(identity_file.read_text(encoding="utf-8"))
    assert stored == {"passport_number": "AB123456", "passport_expiry": "2031-05-20", "cin": "CIN-9876543"}

    config_text = (tmp_path / "config.yaml").read_text(encoding="utf-8")
    for value in ("AB123456", "9876543", "2031-05-20"):
        assert value not in config_text
    profile_text = client.request("GET", "/api/profile")[1].decode("utf-8")
    assert "AB123456" not in profile_text and "9876543" not in profile_text and "2031-05-20" not in profile_text
    identity_text = client.request("GET", "/api/identity")[1].decode("utf-8")
    assert "AB123456" not in identity_text and "9876543" not in identity_text
    assert "•••••456" in identity_text  # masked: last three characters only
    assert "stored only on this computer" in identity_text.lower()


def test_identity_copy_returns_one_value_and_needs_the_token(dash_client):
    _, client = dash_client
    client.call("POST", "/api/identity", {"set": IDENTITY})
    assert client.call("POST", "/api/identity/copy", {"field": "cin"}, token=False)[0] == 403
    status, payload = client.call("POST", "/api/identity/copy", {"field": "cin"})
    assert status == 200 and payload == {"field": "cin", "value": "CIN-9876543"}
    assert client.call("POST", "/api/identity/copy", {"field": "email"})[0] == 400


def test_identity_can_be_removed_and_unset_fields_cannot_be_copied(dash_client, tmp_path):
    _, client = dash_client
    client.call("POST", "/api/identity", {"set": IDENTITY})
    status, payload = client.call("POST", "/api/identity", {"clear": ["cin"]})
    assert status == 200
    fields = {f["key"]: f for f in payload["identity"]["fields"]}
    assert fields["cin"]["set"] is False and fields["passport_number"]["set"] is True
    assert client.call("POST", "/api/identity/copy", {"field": "cin"})[0] == 404
    client.call("POST", "/api/identity", {"clear": ["passport_number", "passport_expiry"]})
    assert not (tmp_path / "private" / "identity.yaml").exists()


@pytest.mark.parametrize("bad", [
    {"passport_number": "AB$123"},
    {"passport_expiry": "31/05/2031"},
    {"unknown_field": "x"},
])
def test_identity_rejects_bad_values(dash_client, bad):
    _, client = dash_client
    status, payload = client.call("POST", "/api/identity", {"set": bad})
    assert status == 400 and "error" in payload


# ---- CV -------------------------------------------------------------------------------------------
def test_cv_upload_accepts_a_pdf_and_rejects_everything_else(tmp_path, dash_client):
    _, client = dash_client
    status, payload = client.call("POST", "/api/cv", raw=b"hello", content_type="text/plain")
    assert status == 415 and "Only PDF" in payload["error"]
    status, payload = client.call("POST", "/api/cv", raw=b"hello", content_type="application/pdf")
    assert status == 400 and "not a PDF" in payload["error"]
    status, payload = client.call("POST", "/api/cv", raw=b"", content_type="application/pdf")
    assert status == 400 and "empty" in payload["error"]
    status, payload = client.call("POST", "/api/cv", raw=None, content_type="application/pdf",
                                  headers={"Content-Length": str(5 * 1024 * 1024 + 1)})
    assert status == 413
    assert not (tmp_path / "private" / "cv.pdf").exists()

    pdf = b"%PDF-1.4\n%%EOF\n"
    status, payload = client.call("POST", "/api/cv", raw=pdf, content_type="application/pdf")
    assert status == 200 and payload["cv"]["uploaded"] is True
    cv = tmp_path / "private" / "cv.pdf"
    assert cv.read_bytes() == pdf
    if os.name != "nt":
        assert cv.stat().st_mode & 0o777 == 0o600
    assert yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))["profile"]["cv_path"] == "private/cv.pdf"
    assert client.call("GET", "/api/profile")[1]["cv"]["uploaded"] is True


# ---- destination ------------------------------------------------------------------------------------
def test_destination_saves_goal_kinds_and_sources(tmp_path, start_dash):
    srv, client = start_dash()
    source_key = next(iter(all_sources()))
    body = {
        "goal": "job", "employment": ["part-time", "full-time", "full-time"],
        "locations": ["Tunisia", "Remote", "tunisia"], "keywords": {"include": ["data"], "exclude": ["manager"]},
        "max_years_experience": "2", "sources": {source_key: True},
    }
    status, payload = client.call("POST", "/api/search-settings", body)
    assert status == 200
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert raw["search"]["goal"] == "job"
    assert raw["search"]["kinds"] == ["job", "graduate"]
    assert raw["search"]["employment"] == ["full-time", "part-time"]
    assert raw["search"]["locations"] == ["Tunisia", "Remote"]
    assert raw["search"]["keywords"] == {"include": ["data"], "exclude": ["manager"]}
    assert raw["search"]["max_years_experience"] == 2
    assert raw["sources"][source_key]["enabled"] is True

    status, got = client.call("GET", "/api/search-settings")
    assert got["goal"] == "job" and got["employment"] == ["full-time", "part-time"]
    listed = {s["key"]: s for s in got["sources"]}
    assert listed[source_key]["enabled"] is True and listed[source_key]["title"]


def test_destination_without_a_goal_or_with_no_experience_limit(tmp_path, dash_client):
    _, client = dash_client
    status, _ = client.call("POST", "/api/search-settings", {"goal": "", "max_years_experience": ""})
    assert status == 200
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert raw["search"]["goal"] == "" and raw["search"]["max_years_experience"] is None


@pytest.mark.parametrize("body", [
    {"goal": "astronaut"},
    {"employment": ["weekend"]},
    {"max_years_experience": "99"},
    {"sources": {"no_such_source": True}},
    {"sources": {"aiesec": "yes"}},
    {"locations": "Tunisia"},
])
def test_destination_rejects_bad_values(dash_client, body):
    _, client = dash_client
    status, payload = client.call("POST", "/api/search-settings", body)
    assert status == 400 and "error" in payload


# ---- offers ---------------------------------------------------------------------------------------
def test_offers_list_filters_and_status_change(tmp_path, start_dash, make_opp):
    _seed(tmp_path, make_opp)
    srv, client = start_dash()
    status, payload = client.call("GET", "/api/opportunities")
    assert status == 200
    assert [i["uid"] for i in payload["items"]] == ["testsrc:1", "testsrc:3"]  # blocked hidden, best first
    assert payload["items"][0]["title"] == "Data Science Internship"
    assert payload["items"][0]["url"] == "https://jobs.example.org/1"

    _, shown_all = client.call("GET", "/api/opportunities?hide_blocked=0")
    assert len(shown_all["items"]) == 3
    _, high = client.call("GET", "/api/opportunities?min_score=70")
    assert [i["uid"] for i in high["items"]] == ["testsrc:1"]
    _, text = client.call("GET", "/api/opportunities?q=PYTHON")
    assert [i["uid"] for i in text["items"]] == ["testsrc:3"]
    _, none = client.call("GET", "/api/opportunities?kind=pfe")
    assert none["items"] == []
    assert client.call("GET", "/api/opportunities?kind=wizard")[0] == 400
    assert client.call("GET", "/api/opportunities?status=maybe")[0] == 400
    assert client.call("GET", "/api/opportunities?min_score=abc")[0] == 400

    status, changed = client.call("POST", "/api/opportunities/status",
                                  {"uid": "testsrc:1", "status": "shortlisted", "note": "good fit"})
    assert status == 200 and changed["item"]["status"] == "shortlisted"
    store = Store(tmp_path / "data" / "oppilot.db")
    rec = store.get("testsrc:1")
    store.close()
    assert rec.status == "shortlisted" and rec.note == "good fit"

    assert client.call("POST", "/api/opportunities/status", {"uid": "testsrc:1", "status": "maybe"})[0] == 400
    assert client.call("POST", "/api/opportunities/status", {"uid": "testsrc:404", "status": "ignored"})[0] == 404
    assert client.call("POST", "/api/opportunities/status", {"status": "ignored"})[0] == 400


def test_applications_are_grouped_with_counts_and_history(tmp_path, start_dash, make_opp):
    _seed(tmp_path, make_opp)
    srv, client = start_dash()
    client.call("POST", "/api/opportunities/status", {"uid": "testsrc:3", "status": "applied", "note": "sent CV"})
    status, payload = client.call("GET", "/api/applications")
    assert status == 200
    assert payload["counts"]["applied"] == 1 and payload["counts"]["new"] == 2
    groups = {g["status"]: g for g in payload["groups"]}
    assert set(groups) == {"applied"}
    item = groups["applied"]["items"][0]
    assert item["uid"] == "testsrc:3" and item["note"] == "sent CV"
    assert any(ev["event"] == "status" for ev in item["events"])


def test_prepare_application_builds_a_draft_without_sending_or_leaking_identity(tmp_path, start_dash, make_opp):
    _seed(tmp_path, make_opp)
    srv, client = start_dash()
    client.call("POST", "/api/profile", PROFILE)
    client.call("POST", "/api/identity", {"set": IDENTITY})
    status, draft = client.call("POST", "/api/opportunities/draft", {"uid": "testsrc:1"})
    assert status == 200
    assert draft["to"] == "jobs@example.org"
    assert draft["subject"] == "Application: Data Science Internship"
    assert "Jane Doe" in draft["body"]
    assert draft["apply_url"] == "https://jobs.example.org/1"
    text = json.dumps(draft)
    for value in ("AB123456", "9876543", "2031-05-20"):
        assert value not in text
    assert not (tmp_path / "output" / "drafts").exists()  # nothing written to disk
    store = Store(tmp_path / "data" / "oppilot.db")
    rec = store.get("testsrc:1")
    store.close()
    assert rec.status == "new"  # preparing does not change the status
    assert client.call("POST", "/api/opportunities/draft", {"uid": "testsrc:404"})[0] == 404


def test_gmail_draft_needs_gmail_enabled_and_is_logged(tmp_path, start_dash, make_opp, monkeypatch):
    _seed(tmp_path, make_opp)
    srv, client = start_dash()
    status, payload = client.call("POST", "/api/opportunities/gmail-draft", {"uid": "testsrc:1"})
    assert status == 400 and "switched off" in payload["error"]

    calls = []
    import oppilot.gmail as gmail_mod
    monkeypatch.setattr(gmail_mod, "create_draft", lambda cfg, draft: calls.append(draft.uid) or "draft-123")
    srv2, client2 = start_dash({"gmail": {"enabled": True}}, cfg_dir=tmp_path / "g")
    _seed(tmp_path / "g", make_opp)
    status, payload = client2.call("POST", "/api/opportunities/gmail-draft", {"uid": "testsrc:1"})
    assert status == 200 and calls == ["testsrc:1"]
    store = Store(tmp_path / "g" / "data" / "oppilot.db")
    assert ("gmail_draft" in [e[1] for e in store.events("testsrc:1")])
    store.close()


def test_background_search_runs_and_reports_progress(tmp_path, start_dash, monkeypatch):
    monkeypatch.setitem(REGISTRY, FakeSource.name, FakeSource)
    fake = FakeHttp({FAKE_URL: JOBS}, allowed_domains=("example.org",))
    monkeypatch.setattr("oppilot.commands.search.Http", lambda domains, **kw: fake)
    srv, client = start_dash({"sources": {"fake_src": {"enabled": True}}})
    status, started = client.call("POST", "/api/search", {})
    assert status == 202 and started["state"] == "running"
    deadline = time.time() + 15
    progress = None
    while time.time() < deadline:
        status, progress = client.call("GET", "/api/search/progress")
        if progress["state"] != "running":
            break
        time.sleep(0.05)
    assert progress["state"] == "done", progress
    assert progress["done"] == progress["total"] == 1
    assert progress["results"][0]["name"] == "fake_src"
    assert progress["results"][0]["total"] == 3 and progress["results"][0]["new"] == 3
    assert progress["results"][0]["blocked"] == 2
    _, board = client.call("GET", "/api/opportunities?hide_blocked=0")
    assert {i["title"] for i in board["items"]} == {"Data Internship", "Senior Data Lead", "Python Intern"}


def test_a_second_search_is_refused_while_one_runs(dash_client):
    srv, client = dash_client
    assert srv.search.try_start() is True
    try:
        status, payload = client.call("POST", "/api/search", {})
        assert status == 409 and "already running" in payload["error"]
    finally:
        srv.search.finish()


def test_search_with_no_sources_says_so(dash_client):
    srv, client = dash_client
    status, _ = client.call("POST", "/api/search", {})
    assert status == 202
    deadline = time.time() + 10
    while time.time() < deadline:
        _, progress = client.call("GET", "/api/search/progress")
        if progress["state"] != "running":
            break
        time.sleep(0.05)
    assert progress["state"] == "done"
    assert "No sources are switched on" in progress.get("message", "")


# ---- schedule (system calls mocked) -----------------------------------------------------------------
def test_schedule_buttons_call_the_schedule_functions(tmp_path, start_dash, monkeypatch):
    calls = []
    installed = {"flag": False}

    def fake_install(config, workdir, hour, minute):
        calls.append(("install", hour, minute))
        installed["flag"] = True
        return "Installed (test)"

    def fake_remove():
        calls.append(("remove",))
        installed["flag"] = False
        return "Removed (test)"

    monkeypatch.setattr(schedule_mod, "install", fake_install)
    monkeypatch.setattr(schedule_mod, "remove", fake_remove)
    monkeypatch.setattr(dash, "schedule_installed", lambda: installed["flag"])
    srv, client = start_dash()

    status, payload = client.call("GET", "/api/schedule")
    assert status == 200 and payload["installed"] is False and payload["time"] == "08:00"
    assert "Daily run at 08:00" in payload["preview"]

    status, payload = client.call("POST", "/api/schedule/install", {"time": "07:30"})
    assert status == 200 and payload["installed"] is True and payload["message"] == "Installed (test)"
    assert calls == [("install", 7, 30)]
    assert yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))["schedule"]["time"] == "07:30"

    assert client.call("POST", "/api/schedule/install", {"time": "25:00"})[0] == 400
    status, payload = client.call("POST", "/api/schedule/remove", {})
    assert status == 200 and payload["installed"] is False
    assert calls[-1] == ("remove",)


# ---- command ----------------------------------------------------------------------------------------
def test_dashboard_command_is_listed_and_passes_its_options(tmp_path, monkeypatch, capsys):
    captured = {}

    def fake_serve(config_path, port=8765, open_browser=True):
        captured.update(config=Path(config_path), port=port, open_browser=open_browser)
        return 0

    monkeypatch.setattr(dash, "serve", fake_serve)
    cfg = tmp_path / "config.yaml"
    rc = cli.main(["-c", str(cfg), "dashboard", "--no-browser", "--port", "8799"])
    assert rc == 0
    assert captured == {"config": cfg.resolve(), "port": 8799, "open_browser": False}

    rc = cli.main(["-c", str(cfg), "dashboard", "--port", "70000"])
    assert rc == 2 and "--port" in capsys.readouterr().err

    with pytest.raises(SystemExit):
        cli.main(["--help"])
    assert "dashboard" in capsys.readouterr().out


def test_dashboard_config_path_comes_from_flag_then_env_then_cwd(tmp_path, monkeypatch):
    monkeypatch.delenv("OPPILOT_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)
    assert dashboard_cmd.config_path_for(None) == (tmp_path / "config.yaml").resolve()
    monkeypatch.setenv("OPPILOT_CONFIG", str(tmp_path / "env.yaml"))
    assert dashboard_cmd.config_path_for(None) == (tmp_path / "env.yaml").resolve()
    assert dashboard_cmd.config_path_for(str(tmp_path / "flag.yaml")) == (tmp_path / "flag.yaml").resolve()


def test_serve_reports_a_busy_port_instead_of_crashing(tmp_path, capsys):
    cfg = _write_config(tmp_path)
    first = dash.make_server(cfg, port=0)
    try:
        rc = dash.serve(cfg, port=first.server_address[1], open_browser=False)
        assert rc == 1
        assert "Try another port" in capsys.readouterr().err
    finally:
        first.server_close()


def test_mask_value_hides_all_but_the_last_three_characters():
    assert dash.mask_value("") == ""
    assert dash.mask_value("abc") == "•" * 3
    assert dash.mask_value("AB123456") == "•" * 5 + "456"
