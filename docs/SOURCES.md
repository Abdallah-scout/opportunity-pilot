# Sources

oppilot reads offers only from the official websites and public job lists below. A source is contacted only when it is enabled in `config.yaml` (`sources.<key>.enabled: true`). Every request uses https, and only the domains listed for that source are contacted. Run `oppilot sources` to see which sources are on for your settings.

The table is the output of `oppilot sources --markdown`, copied here. The settings of each source are in `config.example.yaml`.

## Sources in the code

| Source | Key | Kinds | Domains | On by default |
|---|---|---|---|---|
| [AIESEC global programmes](https://aiesec.org) | `aiesec` | internship, volunteer | aiesec.org | yes |
| [Arbeitnow](https://www.arbeitnow.com) | `arbeitnow` | job, internship, graduate | arbeitnow.com | yes |
| Company job boards (Greenhouse, Lever, Ashby, Workable, Recruitee, Personio) | `ats` | internship, graduate, job | greenhouse.io, lever.co, ashbyhq.com, workable.com, recruitee.com, personio.de | yes |
| [DAAD International Programmes (masters in Germany)](https://www2.daad.de/deutschland/studienangebote/international-programmes/en/) | `daad` | masters | www2.daad.de | yes |
| [EURAXESS jobs and PhD offers](https://euraxess.ec.europa.eu) | `euraxess` | phd, job, scholarship | euraxess.ec.europa.eu | yes |
| [UN Careers](https://careers.un.org) | `un_careers` | internship, job, other | careers.un.org | yes |

## Excluded sources and why

These sources were looked at and are **not** in the code. They are not in `config.example.yaml` either.

| Source | Why it is excluded |
|---|---|
| Remotive | Its robots.txt does not allow automated access, so oppilot does not read it. |
| SmartRecruiters (`api.smartrecruiters.com`) | Its robots.txt says `Disallow: /` for every client. Boards on this system are reported as errors and are never requested. |
| The Muse | Its public API is no longer available, so there is nothing to read. |
| Erasmus Mundus catalogue (`eacea.ec.europa.eu`) | Its robots.txt disallows every path for generic crawlers. |
| Hi Talents (`hi-talents.com`) | Its terms of use forbid automated access, even though its robots.txt allows crawling. |
| AIESEC GraphQL search (`gis-api.aiesec.org`) | The search needs an access token that is built into the public website's code. oppilot does not use that token and does not call that API. The AIESEC source reads the public opportunity pages instead, and it accepts opportunity ids or links that you list yourself (`opportunity_ids`). |
