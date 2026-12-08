# Source notes: candidate sources (checked 2026-12-08)

Rules applied to every source: official or site-operator domain only, https only, no login, no CAPTCHA or
Cloudflare handling, robots.txt checked by hand with curl before any page was used. `oppilot.http.Http`
enforces the domain and https rules at run time. It does not read robots.txt, so robots compliance is
a design-time check plus code that only requests paths the robots rules allow.

Summary:

| Source | Domain | Status | Live result (smoke run) |
|---|---|---|---|
| AIESEC global programmes | aiesec.org | implemented: sitemap plus the `opportunity_ids` you list (sitemap is incomplete) | 3 items |
| Hi Talents | hi-talents.com | **excluded**: its terms of use forbid automated access (see section 2) | n/a |
| EURAXESS jobs | euraxess.ec.europa.eu | implemented, page 1 of the search only | 10 items |
| Erasmus Mundus catalogue | eacea.ec.europa.eu (catalogue) | not implemented (robots disallows all) | n/a |
| DAAD International Programmes | www2.daad.de | implemented via the public search's JSON endpoint | 200 items (cap reached) |

---

## 1. AIESEC (aiesec.org): implemented as `aiesec.py`

- Fetch method: `https://aiesec.org/sitemap.xml` lists `sitemap-0.xml` and `server-sitemap.xml`. The server
  sitemap holds `/opportunity/<programme>/<id>` URLs. Each opportunity page is server-rendered Next.js; the
  record sits in the `self.__next_f` flight payload (`detailsSummary`, `role`, `availableSlots`, `company`).
  Anonymous, public pages only.
- robots.txt: HTTP 200. `User-agent: *` / `Allow: /`. Sitemaps are listed in it.
- Terms: `/terms` returned 404. The privacy policy is a PDF. Terms of use were not verified.
- **Coverage problem.** The server sitemap has 3193 `<loc>` entries but only 103 unique opportunity URLs
  (18 global-talent, 62 global-volunteer, 23 global-teacher). The sitemap undercounts live offers.
- Smoke check on a local list of 69 known global-talent ids (kept outside the repo): all 69 pages return a
  record, 65 have every slot live, 42 match the default keywords, and only 2 of the 69 appear in the sitemap.
- Not automatable without a decision: the public search page (`https://aiesec.org/search`) loads its results
  client-side from GraphQL at `https://gis-api.aiesec.org/graphql`. The client bundle falls back to a
  hard-coded access token when no login cookie is set. **Not used.** Anonymous intent is not clearly
  documented, and the token is an embedded credential. Planner or user decision needed. The token is not
  copied anywhere in this repo.
- Fee note: each item carries `extra["fee_note"]` from the source config.
- Keyword filter: whole-word match on title, background names and skill names. Closed records (no slot with
  status `live`) are skipped.
- `opportunity_ids` (default `[]`): AIESEC opportunity ids or links that the user lists. They are fetched first,
  in addition to the sitemap, and are not keyword-filtered because the user chose them. `programmes` filters
  them too. A bare id is tried under each programme in the filter. Bad entries and failed pages are logged and
  skipped.

## 2. Hi Talents (hi-talents.com): excluded

- **Excluded, because its terms of use forbid automated access.** Section 8 (Obligations de l'Utilisateur) says
  not to use automated systems (robots, scrapers) to access the platform. Section 11.1 forbids unauthorised
  reproduction or exploitation. Its robots.txt allows crawling, but the terms of use still apply. No code for
  this site is kept in the repo, and it is not in the sources list.
- robots.txt, for reference: HTTP 200, `User-agent: *` / `Allow: /`, with `Disallow` for `/api/`, `/admin/`,
  `/en/api/` and `/en/admin/`.
- Requests made to hi-talents.com while investigating, before the terms were read: the sitemap, two listing
  pages, three offer pages and `/legal/terms-of-use`. One queued smoke run was not cancelled when the terms were
  read. It started after the AIESEC run and was killed within seconds. Its exact request count was not logged
  (at most a handful). No request has been made since the terms were read.

## 3. EURAXESS (euraxess.ec.europa.eu): implemented as `euraxess.py` (limited)

- Fetch method: only `https://euraxess.ec.europa.eu/jobs/search` (no query string), which lists about 10
  current offers. Detail pages `/jobs/<id>` and `/jobs/hosting/<slug>` give title, organisation, country,
  city, posted date, deadline, description and `mailto:` apply address when printed on the page.
- robots.txt: HTTP 200. `User-agent: *` includes `Disallow: /*?` (every URL with a query string),
  `Disallow: /jobs/*=`, `Disallow: */api/*`. `Allow: /jobs` applies. The sitemap index names only three
  sub-sitemaps (basic pages, events, news) and no job sitemap. The sub-sitemaps themselves were not fetched.
- **Not automatable within robots.txt:** pagination, filtered searches (`?page=`, `?f[0]=`), and any
  list beyond page 1. Only about 10 offers per run are reachable.
- No RSS found: `/jobs/rss.xml` and `/jobs/rss` return 404. During probing, `/rss.xml`, `/jobs/feed`,
  `/global/rss` and `/news/rss.xml` returned HTTP 429 with a "Sorry" block page. Probing stopped there and
  nothing was retried or worked around.
- Legal notice (`commission.europa.eu/legal-notice_en`) returned 429 and was not retried. Not verified.
- Kinds: `phd` (PhD and predoctoral positions), `job`, `scholarship` (MSCA hosting offers and fellowship
  titles).

## 4. Erasmus Mundus catalogue: NOT implemented

- Official catalogue: `https://www.eacea.ec.europa.eu/scholarships/erasmus-mundus-catalogue_en`. It is linked
  from `erasmus-plus.ec.europa.eu/opportunities/individuals/students/erasmus-mundus-joint-masters`.
- robots.txt of `eacea.ec.europa.eu`: HTTP 200. The group `User-agent: *` contains `Disallow: /`, which
  disallows every path for generic crawlers. No catalogue page was fetched.
- `erasmus-plus.ec.europa.eu`: robots.txt is HTTP 200 and does not disallow the programme page. That page
  only describes the programme and links to EACEA, and it has no catalogue listing. `/sitemap.xml` is 404.
- Result: no robots-permitted way to reach the catalogue. Not implemented.

## 5. DAAD International Programmes (www2.daad.de): implemented as `daad.py`

- Fetch method: the public programme search at
  `https://www2.daad.de/deutschland/studienangebote/international-programmes/en/result/` builds its results in
  JavaScript. The results come from `https://www2.daad.de/deutschland/studienangebote/international-programmes/api/solr/en/search.json`,
  which answers anonymously without a token. `daad.py` calls that endpoint with `q` (quoted phrase), `degree[]=2`
  (Master's), `limit=50` and `offset`, one set of pages per keyword, and dedupes by programme id.
- robots.txt: `www2.daad.de/robots.txt` returns 404, so that host publishes no crawl rules. `www.daad.de`
  (main site) is HTTP 200 with `Crawl-delay: 2` and some path disallows. It does not cover the `www2` host.
  The code uses the default 1 s delay.
- **Please confirm.** The search endpoint is undocumented. It is the same JSON the public search page calls
  anonymously, and no login, token or CAPTCHA is involved. It is still an internal endpoint, so the user
  should confirm this use.
- Imprint: a general copyright notice applies to the site content. No statement against automated access was found.
- Deadlines: parsed from "Register by <date>" (first date). Several listed deadlines are already past
  (for example 2026-09-01). Programmes with "no deadline" have `deadline` empty.
- Not implemented: the DAAD scholarship database on `www2.daad.de` was not investigated.

---

## Tests and checks

- `tests/test_sources_b.py`: offline tests for AIESEC, EURAXESS and DAAD. A FakeSession serves files from `tests/fixtures/` through the
  real `Http` class (domain and https checks run). Fixture personal data was replaced with
  `jane@example.com` placeholders, and one personal website was replaced with `example.com`.
- Live smoke runs used the default source config and `Http(delay=1.0)`. Counts are in the Summary table above.
