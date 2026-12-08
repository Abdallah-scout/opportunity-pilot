# Adding a source

A source is one Python file that fetches offers from one official website and turns each one into an `Opportunity`. Sources live in `src/oppilot/sources/`. Every file there is loaded automatically.

Read `docs/CONTRACT.md` first. It lists the rules everyone follows.

## The rules

- Only contact the official domains your source declares, over **https**. The HTTP client refuses anything else.
- Respect robots.txt and the rate limits. The shared `http` object already waits between requests.
- Never log in, never fill in forms and never solve CAPTCHAs. If the site needs any of those, the source is not suitable.
- Skip one bad item instead of failing the whole source.
- Never put personal data in code, fixtures or tests. Use `Jane Doe`, `jane@example.com` and `+000 00 000 000` for examples.

## A minimal source

Create `src/oppilot/sources/example_jobs.py`:

```python
"""Example source for the (made up) Example Jobs board at jobs.example.org."""
from __future__ import annotations

from typing import Iterable

from ..models import Opportunity
from .base import Source, register


@register
class ExampleJobs(Source):
    name = "example_jobs"                      # unique, lowercase; also the key in config.yaml
    title = "Example Jobs"
    homepage = "https://jobs.example.org/"
    domains = ("jobs.example.org",)           # the only hosts this source may contact
    kinds = ("internship", "job")
    default_config = {}
    enabled_by_default = False

    def fetch(self, http, cfg: dict) -> Iterable[Opportunity]:
        data = http.get_json("https://jobs.example.org/api/offers")
        for item in data.get("offers", []):
            try:
                yield Opportunity(
                    source=self.name,
                    source_id=str(item["id"]),
                    title=item["title"],
                    org=item["company"],
                    url=item["url"],
                    kind="internship",
                    location=item.get("location", ""),
                    description=str(item.get("description", ""))[:6000],
                )
            except (KeyError, TypeError):
                continue  # one bad item is skipped, the rest still count
```

Key points:

- `name` must be unique. Users switch the source on or off with `sources.<name>.enabled` in `config.yaml`.
- `kind` must be one of the values in `KINDS` in `models.py`.
- `uid` is built from `source` and `source_id`, so `source_id` must be stable across runs.
- `apply_email` is only for an address printed on the official page. Never guess one.
- `url` should point to the official offer page, so the user can read it and apply there.

## Testing a source without the network

Tests never touch the internet. Save a small, made-up copy of the site's response in `tests/fixtures/`, then replace the HTTP client with a fake:

```python
from oppilot.sources.example_jobs import ExampleJobs


class FakeHttp:
    def get_json(self, url, **kw):
        return {"offers": [{"id": 1, "title": "Data Intern", "company": "Example Labs",
                            "url": "https://jobs.example.org/offers/1"}, {"id": 2}]}


def test_example_jobs_skips_bad_items():
    offers = list(ExampleJobs().fetch(FakeHttp(), {}))
    assert [o.source_id for o in offers] == ["1"]
```

Run the tests with `pytest -q`, then the privacy check with `python scripts/privacy_check.py`.

## Checklist before you open a pull request

- [ ] Only official https domains are listed in `domains`.
- [ ] The source works with a fake HTTP client in a test.
- [ ] One bad item does not break the others.
- [ ] No personal data in code, fixtures or docs.
- [ ] `pytest -q` and `python scripts/privacy_check.py` both pass.
