"""Polite HTTP client. Each source may only contact the official domains it declares (https only)."""
from __future__ import annotations

import time
from urllib.parse import urlparse

import requests

USER_AGENT = "opportunity-pilot/0.1 (open-source job and internship search tool)"
_last_hit: dict[str, float] = {}


class DomainNotAllowed(Exception):
    pass


class Http:
    def __init__(self, allowed_domains, delay: float = 1.0, timeout: float = 25, retries: int = 2, session=None):
        self.allowed = tuple(d.lower() for d in allowed_domains)
        self.delay, self.timeout, self.retries = delay, timeout, retries
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en,fr;q=0.8"})

    def check(self, url: str) -> str:
        p = urlparse(url)
        host = (p.hostname or "").lower()
        if p.scheme != "https" or not any(host == d or host.endswith("." + d) for d in self.allowed):
            raise DomainNotAllowed(f"{url} is not on an allowed https domain {self.allowed}")
        return host

    def request(self, method: str, url: str, **kw) -> requests.Response:
        host = self.check(url)
        kw.setdefault("timeout", self.timeout)
        for attempt in range(self.retries + 1):
            wait = self.delay - (time.monotonic() - _last_hit.get(host, 0))
            if wait > 0:
                time.sleep(wait)
            _last_hit[host] = time.monotonic()
            try:
                r = self.session.request(method, url, **kw)
                if r.status_code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    time.sleep(2 * (attempt + 1))
                    continue
                if r.is_redirect or r.history:
                    self.check(r.url)
                return r
            except requests.RequestException:
                if attempt >= self.retries:
                    raise
                time.sleep(2 * (attempt + 1))
        raise RuntimeError("unreachable")

    def get(self, url: str, **kw) -> requests.Response:
        return self.request("GET", url, **kw)

    def get_json(self, url: str, **kw):
        r = self.get(url, **kw)
        r.raise_for_status()
        return r.json()

    def get_text(self, url: str, **kw) -> str:
        r = self.get(url, **kw)
        r.raise_for_status()
        return r.text

    def post_json(self, url: str, payload: dict, **kw):
        r = self.request("POST", url, json=payload, **kw)
        r.raise_for_status()
        return r.json()
