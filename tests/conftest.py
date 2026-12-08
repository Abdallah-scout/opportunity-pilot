"""Shared test fixtures. Personal details in tests are always Jane Doe / jane@example.com.

Fixtures:
- cfg / make_cfg: a merged config from config.load(path=tmp_path, data=...), paths inside tmp_path.
- make_opp: factory for Opportunity objects with sensible defaults.
- store: a fresh Store in tmp_path.
- fake_http: factory for FakeHttp, a stand-in for oppilot.http.Http keyed by full URL.

FakeHttp can also be imported in other test modules: `from conftest import FakeHttp`
(pytest puts tests/ on sys.path in the default import mode).
"""
from __future__ import annotations

import copy
import json
from typing import Any
from urllib.parse import urlparse

import pytest
import requests

from oppilot import config as config_mod
from oppilot.http import DomainNotAllowed
from oppilot.models import Opportunity
from oppilot.store import Store

TEST_DATA: dict = {
    "profile": {
        "name": "Jane Doe",
        "email": "jane@example.com",
        "phone": "+000 00 000 000",
        "school": "Example University",
        "degree": "Computer Science",
        "graduation": "2027-07",
        "nationality": "Moroccan",
        "languages": {"English": "C1", "French": "B2"},
        "skills": ["python", "sql"],
        "summary": "Final-year student in data engineering.",
        "availability": "from 2027-02",
    },
    "search": {
        "kinds": ["internship", "pfe"],
        "keywords": {"include": ["data", "python"], "exclude": ["senior", "manager", "lead", "head of"]},
        "locations": ["Morocco", "Remote"],
        "max_years_experience": 1,
        "min_score": 40,
    },
    "sources": {},
}


class FakeResponse:
    """Minimal stand-in for requests.Response."""

    def __init__(self, body: Any, url: str = "", status: int = 200):
        self.status_code = status
        self.url = url
        self.is_redirect = False
        self.history: list = []
        if isinstance(body, (dict, list)):
            self._json: Any = body
            self.text = json.dumps(body, ensure_ascii=False)
        else:
            self._json = None
            self.text = str(body)
        self.content = self.text.encode("utf-8")

    def json(self) -> Any:
        return self._json if self._json is not None else json.loads(self.text)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error for {self.url}")


class FakeHttp:
    """Stands in for oppilot.http.Http in tests.

    responses maps a full URL to a dict/list (served as JSON), a str (served as text), or an Exception
    instance (raised). Unknown URLs raise RuntimeError so a test never reaches the network by accident.
    allowed_domains, if given, is enforced like the real client: https and a matching host only.
    """

    def __init__(self, responses: dict | None = None, allowed_domains=None):
        self.responses = dict(responses or {})
        self.allowed = tuple(d.lower() for d in allowed_domains) if allowed_domains is not None else None
        self.calls: list[tuple[str, str]] = []

    def check(self, url: str) -> str:
        parts = urlparse(url)
        host = (parts.hostname or "").lower()
        if self.allowed is not None:
            ok = parts.scheme == "https" and any(host == d or host.endswith("." + d) for d in self.allowed)
            if not ok:
                raise DomainNotAllowed(f"{url} is not on an allowed https domain {self.allowed}")
        return host

    def request(self, method: str, url: str, **kw) -> FakeResponse:
        self.check(url)
        self.calls.append((method, url))
        if url not in self.responses:
            raise RuntimeError(f"FakeHttp: no canned response for {url}")
        body = self.responses[url]
        if isinstance(body, BaseException):
            raise body
        return FakeResponse(body, url=url)

    def get(self, url: str, **kw) -> FakeResponse:
        return self.request("GET", url, **kw)

    def get_json(self, url: str, **kw):
        res = self.get(url, **kw)
        res.raise_for_status()
        return res.json()

    def get_text(self, url: str, **kw) -> str:
        res = self.get(url, **kw)
        res.raise_for_status()
        return res.text

    def post_json(self, url: str, payload: dict, **kw):
        res = self.request("POST", url, json=payload, **kw)
        res.raise_for_status()
        return res.json()


@pytest.fixture
def make_cfg(tmp_path):
    """Factory: make_cfg(data=None) -> merged config rooted at tmp_path. data is deep-merged over TEST_DATA."""

    def make(data: dict | None = None) -> dict:
        merged = config_mod.deep_merge(TEST_DATA, data or {})
        return config_mod.load(path=str(tmp_path), data=copy.deepcopy(merged))

    return make


@pytest.fixture
def cfg(make_cfg) -> dict:
    # scoring tests assume an internship seeker, so the goal boost applies
    return make_cfg({"search": {"goal": "internship"}})


@pytest.fixture
def make_opp():
    """Factory: make_opp(**fields) -> Opportunity. Defaults describe a Rabat data internship."""

    def make(**fields) -> Opportunity:
        base = dict(
            source="testsrc",
            source_id="1",
            title="Data Science Internship",
            org="Example Corp",
            url="https://jobs.example.org/1",
            kind="internship",
            location="Rabat, Morocco",
            country="Morocco",
            remote=None,
            description="",
        )
        base.update(fields)
        return Opportunity(**base)

    return make


@pytest.fixture
def store(tmp_path) -> Store:
    st = Store(tmp_path / "test.db")
    yield st
    st.close()


@pytest.fixture
def fake_http():
    """Factory: fake_http(responses=None, allowed_domains=None) -> FakeHttp."""

    def make(responses: dict | None = None, allowed_domains=None) -> FakeHttp:
        return FakeHttp(responses, allowed_domains)

    return make
