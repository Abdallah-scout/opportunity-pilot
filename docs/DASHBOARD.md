# The dashboard

`oppilot dashboard` opens a page in your browser where you can do everything from one place:
fill in your profile, choose what you are looking for, search the sources, prepare applications,
and keep track of them. You do not need to type commands after the first start.

```
oppilot dashboard
```

The page opens at `http://127.0.0.1:8765/`. Keep the terminal window open while you use it, and press
Ctrl+C in that window to stop the dashboard.

Options:

| Option | What it does |
| --- | --- |
| `--port 8799` | Use another port (default 8765). `--port 0` picks a free one. |
| `--no-browser` | Do not open a browser window. Open the address above yourself. |
| `-c PATH` | Use this config file (default: `config.yaml` in the current folder). |

The dashboard works offline. It loads no fonts, scripts or images from the internet, and it talks only to itself.

## The pages

The left side is the flight plan. The four steps are a sequence, and each one shows where you are:

1. **Profile**: your name, contact details, school, degree, graduation month, languages, skills, a short
   summary, optional grades, your CV (PDF, up to 5 MB), and optional identity documents (see below).
   The step shows how complete the profile is.
2. **Destination**: what you are looking for (PFE, internship, master's or PhD, job), work pattern for jobs,
   places you would accept, keywords to look for and to rule out, the most years of experience you accept,
   and which sources to search.
3. **Search**: press **Search now**. The sources run one after another in the background, and the page
   checks progress every two seconds. The top of the page lists the next deadlines among offers you have
   not dealt with yet. Below it is the board of offers, best score first. Press **Details** on a row to see
   why it scores as it does, what blocks it, and the buttons **Prepare application**, **Shortlist**,
   **Mark applied** and **Ignore**. **Gmail draft** appears only when Gmail drafts are switched on.
4. **Applications**: how many offers are in each status, and each offer you shortlisted or applied to,
   with its notes and history.

**Schedule** sits at the bottom of the left side. It shows whether the daily run is installed, lets you
choose the time, and has **Install daily run** and **Remove daily run** buttons. It uses the same
mechanism as `oppilot schedule install`.

## Prepare application never sends anything

**Prepare application** builds the same draft as `oppilot draft --uid`, and shows the subject and the text in a
window. You can copy each part with **Copy subject** and **Copy text**, and open the official application page.
Nothing is written to disk and nothing is sent. The status of the offer does not change.

**Gmail draft** (only when `gmail.enabled` is true, see [GMAIL.md](GMAIL.md)) places the draft in your Gmail
Drafts folder. You review it there and send it yourself.

## Where your data is kept

Everything stays on your computer.

| What | Where |
| --- | --- |
| Profile, destination, sources, daily run time | `config.yaml`, the same file the commands use |
| CV | `private/cv.pdf` (the dashboard also sets `profile.cv_path` to this file) |
| Identity documents | `private/identity.yaml`, readable only by your user account (mode 0600) |
| Offers, statuses, notes, history | `data/oppilot.db` |

Saving the profile, destination or schedule rewrites `config.yaml` with the values you changed. Keys the
dashboard does not manage stay as they were. Comments in the file are not kept after a save, so keep your
own notes elsewhere if you rely on them. If `config.yaml` does not exist yet, the first save creates it from
`config.example.yaml`.

### Identity documents

Passport number, passport expiry date and CIN (national ID number) are optional. They are stored only in
`private/identity.yaml`. They are never written to `config.yaml`, never put in drafts, reports, logs, or in any
list response. The page shows only the last three characters of each value. The **Copy** button fetches the
full value once, puts it on your clipboard, and drops it from the page. The page says so in plain words:
stored only on this computer, used only when you copy it into an application form yourself.

## How the goal is used

The four goals map to offer kinds (defined in `src/oppilot/goals.py`):

| Goal | Kinds searched |
| --- | --- |
| End-of-studies project (PFE) | `pfe`, `internship` |
| Internship | `internship` |
| Master's or PhD | `masters`, `scholarship`, `phd` |
| Job | `job`, `graduate` |

When you save the destination, the dashboard writes `search.goal` and also sets `search.kinds` to the
matching list, so `oppilot run` searches the same kinds. Work pattern (`search.employment`, full-time and/or
part-time) is saved for the scoring step.

## Safety of the local server

- **Only this computer.** The server listens on `127.0.0.1` and never on other network addresses.
- **Host check.** Every request must say it is for `127.0.0.1:<port>` or `localhost:<port>`. A web page that
  reaches the port through another name (DNS rebinding) is refused with HTTP 403.
- **Token.** Each time the dashboard starts it creates a random token and writes it into the page. Every
  request that changes something (every POST) must send that token in the `X-Oppilot-Token` header. A page
  from another website cannot read the token, so it cannot make changes.
- **Origin check.** A POST that carries an `Origin` header must come from the dashboard's own address.
- **Strict page policy.** Responses carry a Content-Security-Policy that allows only the page's own scripts and
  styles, no inline code, and no framing. Responses are marked `no-store`.
- **Text is shown as text.** Offer titles, organisations and every other value from the internet are written
  to the page as plain text, never as HTML. Links to offers are shown only for `http` and `https` addresses,
  and open in a new window with `rel="noopener noreferrer"`.
- **Quiet terminal.** The terminal shows no request lines, so no personal data is printed.

## The API

The page talks to these JSON endpoints. Errors come back as `{"error": "..."}` with a suitable status code.
Endpoints marked POST need the `X-Oppilot-Token` header.

| Method and path | Purpose |
| --- | --- |
| `GET /api/meta` | Version, statuses, kinds, goals, suggestions, whether Gmail is on |
| `GET /api/profile` | Profile values (no identity values) and CV status |
| `POST /api/profile` | Save the profile |
| `POST /api/cv` | Upload a CV. Body is the raw PDF with `Content-Type: application/pdf`. PDF only, 5 MB at most |
| `GET /api/identity` | Identity fields with masked values only |
| `POST /api/identity` | Save or remove identity values: `{"set": {...}, "clear": [...]}` |
| `POST /api/identity/copy` | Return one full identity value: `{"field": "cin"}`. The only place a value leaves the server |
| `GET /api/search-settings` | Destination settings and the sources with their on/off state |
| `POST /api/search-settings` | Save the destination and the sources |
| `POST /api/search` | Start a search in the background (HTTP 409 if one is already running) |
| `GET /api/search/progress` | State of the search: running, done or error, with results per source |
| `GET /api/opportunities` | Offers. Filters: `min_score`, `kind`, `status`, `q`, `hide_blocked`, `new_only`, `limit` |
| `POST /api/opportunities/status` | Set a status: `{"uid": "...", "status": "shortlisted", "note": ""}` |
| `POST /api/opportunities/draft` | Build a draft to show. Saves nothing and sends nothing |
| `POST /api/opportunities/gmail-draft` | Create a Gmail draft, only when Gmail is on |
| `GET /api/applications` | Counts per status, and offers grouped by status with their history |
| `GET /api/schedule` | Whether the daily run is installed, its time, and a preview |
| `POST /api/schedule/install` | Install the daily run, optionally with `{"time": "HH:MM"}` |
| `POST /api/schedule/remove` | Remove the daily run |

## Limits

- The daily-run status detects the systemd timer (Linux), the launchd job (macOS) and the Task Scheduler
  task (Windows). A cron line that you added by hand is not detected.
- A search from the dashboard fetches and stores offers. It does not rewrite the report files; run
  `oppilot report` or `oppilot run` for those.
- The dashboard runs on one computer for one person. It has no accounts and no sharing.
