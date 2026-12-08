# Internal contract (read before changing code)

Package `oppilot` lives in `src/oppilot`. Python 3.10+. Runtime deps: requests, pyyaml, beautifulsoup4 only.
Optional extra `gmail`: google-api-python-client, google-auth-oauthlib (import lazily, only inside functions).
Dev venv: `.venv` (run tests with `.venv/bin/pytest -q`). Tests never touch the network: use fixtures in `tests/fixtures/` and a fake Http.

## Fixed files (do not change their public API)
- `models.py`: `Opportunity` dataclass, `KINDS`. `uid = f"{source}:{source_id}"`.
- `http.py`: `Http(allowed_domains, delay, timeout, retries)`. Methods `get`, `get_json`, `get_text`, `post_json`. Only https and declared domains, redirects re-checked. Raises `DomainNotAllowed`.
- `sources/base.py`: `Source` (name, title, homepage, domains, kinds, default_config, enabled_by_default, `fetch(http, cfg)`), `@register`.
  `sources/__init__.py`: `all_sources()` auto-imports every module in the package.
- `config.py`: `load(path=None, data=None) -> dict` (merged and resolved; `cfg["sources"][name]` always exists with `enabled`), `DEFAULTS`, `ConfigError`.
- `cli.py`: discovers `oppilot/commands/*.py`. Each command module defines `NAME`, `HELP`, optional `NEEDS_CONFIG = True`, `add_arguments(p)`, `run(args, cfg) -> int`.

## Core API (owned by the core module authors, used by everyone)
`store.py`
```python
STATUSES = ("new", "shortlisted", "drafted", "applied", "interview", "offer", "rejected", "ignored", "closed")
@dataclass class Record: opp: Opportunity; score: int; reasons: list[str]; blockers: list[str]; status: str; first_seen: str; last_seen: str; note: str
class Store:
    def __init__(self, path: str | Path)                      # SQLite file, created if missing
    def upsert(self, scored: list[tuple[Opportunity, "ScoreResult"]]) -> list[str]   # returns uids seen for the first time; never downgrades a status the user set
    def get(self, uid: str) -> Record | None
    def query(self, status=None, min_score=None, kinds=None, new_since=None, include_blocked=False, limit=None) -> list[Record]  # sorted by score desc
    def set_status(self, uid: str, status: str, note: str = "") -> None
    def log(self, uid: str, event: str, detail: str = "") -> None
    def events(self, uid: str) -> list[tuple[str, str, str]]   # (timestamp, event, detail)
def open_store(cfg) -> Store                                      # Store(Path(cfg["paths"]["data"]) / "oppilot.db")
```
`scoring.py`
```python
@dataclass class ScoreResult: score: int; reasons: list[str]; blockers: list[str]
def score(opp: Opportunity, cfg: dict) -> ScoreResult   # 0..100; blockers = hard reasons it does not fit
```
`drafting.py` (owned by the drafting author)
```python
@dataclass class Draft: uid: str; to: str | None; subject: str; body: str; attachments: list[str]; method: str; warnings: list[str]
def build_draft(rec: Record, cfg: dict) -> Draft
def validate(draft: Draft, cfg: dict) -> list[str]           # problems; empty = OK
def draft_new(cfg: dict, store: Store) -> int               # drafts eligible new records (drafting.min_score, top), returns count
```
`gmail.py`: `authorize(cfg) -> None`, `create_draft(cfg, draft: Draft) -> str` (draft id). Never sends.

## Output layout
`output/report.html`, `output/report.md`, `output/opportunities.csv`, `output/drafts/<uid with : replaced by _>.txt`.
Data: `data/oppilot.db`. Private (never committed): `config.yaml`, `private/` (CV, Gmail credentials and token).

## Rules for everyone
- No personal data in the repo. Use `Jane Doe`, `jane@example.com`, `+000 00 000 000` in examples and tests.
- Sources only call official domains declared in `domains`, over https, through the given Http. Never log in, never solve CAPTCHAs, respect robots.txt.
- One bad item never breaks a whole source: skip it. One broken source never breaks `search`: report and continue.
- Plain, short code. Type hints. Docstring at top of each module.
