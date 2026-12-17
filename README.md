# Opportunity Pilot

Opportunity Pilot finds opportunities for students and new graduates, from official sites, and ranks them for you:

- capstone projects (PFE)
- internships
- graduate jobs
- master's programmes
- UN opportunities
- AIESEC opportunities

It reads each offer, scores it against your profile (skills, degree, location, languages), hides the ones that clearly do not fit, and writes an HTML report and a spreadsheet. For the best matches it can also write a short application email for you to review. It runs on your own computer. You do not need an AI subscription.

It never applies for you and never sends an email. You stay in control.

## Quick start

Full instructions, including how to install Python and Git on Windows, are in [docs/SETUP.md](docs/SETUP.md). The short version:

### Linux or macOS

```
git clone https://github.com/Abdallah-scout/opportunity-pilot.git
cd opportunity-pilot
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
oppilot init
```

Edit `config.yaml` with your details. Put your CV as a PDF at `private/cv.pdf`. Then:

```
oppilot run
```

Open `output/report.html` in your browser. To run it every day:

```
oppilot schedule install --time 08:00
```

### Windows

In Command Prompt (or PowerShell):

```
git clone https://github.com/Abdallah-scout/opportunity-pilot.git
cd opportunity-pilot
py -m venv .venv
.venv\Scripts\activate
python -m pip install -e .
oppilot init
```

Then edit `config.yaml`, put your CV at `private\cv.pdf`, run `oppilot run`, and open `output\report.html`. For the daily run, use `oppilot schedule install --time 08:00`.

Remember to activate the environment (`source .venv/bin/activate` or `.venv\Scripts\activate`) each time you open a new terminal.

## Commands

| Command | What it does |
| --- | --- |
| `oppilot init` | Creates `config.yaml` from the example. |
| `oppilot run` | Searches the official sources, scores the offers, and writes the report files in `output/`. |
| `oppilot draft` | Writes application drafts for the best new offers into `output/drafts`. |
| `oppilot draft --uid ID` | Writes a draft for one offer. The ID looks like `source:number`, for example `pfe:123`. |
| `oppilot draft --top N` | Writes drafts for the N best new offers. |
| `oppilot draft --print` | Prints the drafts on screen instead of saving them. |
| `oppilot draft --gmail` | Also creates the drafts in your Gmail Drafts folder (see [docs/GMAIL.md](docs/GMAIL.md)). |
| `oppilot gmail-auth` | Connects your Gmail once, for `--gmail`. |
| `oppilot schedule install --time HH:MM` | Runs the search every day at that time. |
| `oppilot schedule show` | Shows exactly what the daily run will look like, without changing anything. |
| `oppilot schedule remove` | Removes the daily run. |
| `oppilot --help` | Lists every command. |

Output files, all in the `output` folder:

- `report.html` opens in any browser and is the easiest way to read the results.
- `report.md` and `opportunities.csv` hold the same results as text and as a spreadsheet.
- `drafts/` holds the application drafts, one text file each.

## Dashboard

Prefer clicking to typing? Run:

```
oppilot dashboard
```

A page opens in your browser at `http://127.0.0.1:8765/`. It has four steps (Profile, Destination, Search, Applications) and a Schedule step for the daily run. You fill in your details once, press **Search now**, and open each offer from the board to shortlist it, mark it applied, or prepare an application. Nothing is sent for you.

The dashboard runs only on your computer, works offline, and keeps your data in the same `config.yaml`, `private` and `data` places the commands use. Options: `--port 8799` to pick another port, `--no-browser` to skip opening the browser. Details, including how your identity documents are kept, are in [docs/DASHBOARD.md](docs/DASHBOARD.md).

## Sources

oppilot reads these sources. Each one is an official website or a public job list, and you can switch each one on or off in `config.yaml`:

- AIESEC global programmes (aiesec.org)
- Arbeitnow (arbeitnow.com)
- Company job boards: Greenhouse, Lever, Ashby, Workable, Recruitee and Personio (listed under `sources.ats.boards`)
- DAAD International Programmes, masters in Germany (www2.daad.de)
- EURAXESS jobs and PhD offers (euraxess.ec.europa.eu)
- UN Careers (careers.un.org)

The full table, the settings of each source, and the sources that were left out on purpose (and why) are in [docs/SOURCES.md](docs/SOURCES.md).

## Your privacy

- Everything stays on your computer. The tool has no server and no account of its own. It only visits the official websites of the sources you enable.
- `config.yaml`, the `private` folder and the `data` folder are excluded from Git, so they are never committed or uploaded by the project. Your CV and Gmail keys belong in `private`.
- The project never includes personal data. Examples use Jane Doe and jane@example.com.

## Staying safe

Read [docs/SAFETY.md](docs/SAFETY.md). The essentials:

- The tool only uses official sources, over https, and respects each site's rules. It never logs in, fills in forms or solves CAPTCHAs.
- Never pay to get an internship or a job. Some exchange programmes, such as AIESEC, may ask for a fee, but only after you have been accepted.
- Drafts are never sent automatically. Read each one, change what you need, and send it yourself.

## Optional: free local AI for drafts

The built-in template works without any AI. For more natural drafts you can run a free model on your own computer with Ollama:

1. Install Ollama from https://ollama.com and start it.
2. In a terminal run `ollama pull llama3.1:8b` (a one-time download).
3. In `config.yaml`, under `drafting`, set `method: ollama`.

Everything runs on your computer. oppilot only talks to an Ollama server on this machine, and it falls back to the template if Ollama is not running or its answer breaks a rule.

## Optional: Gmail drafts

oppilot can create drafts in your Gmail account, but never sends them. Setup takes about 15 minutes and is described in [docs/GMAIL.md](docs/GMAIL.md).

## Daily runs

`oppilot schedule install` sets up a task that runs the search every day for your user account:

- Linux: a systemd user timer (or a cron line if systemd is not available).
- macOS: a launchd job in your user's LaunchAgents folder.
- Windows: a Task Scheduler task called OpportunityPilot.

Use `oppilot schedule show` to see what will be created, and `oppilot schedule remove` to delete it.

## Contributing

To add a website as a new source, read [docs/ADDING_A_SOURCE.md](docs/ADDING_A_SOURCE.md). To run the tests:

```
python -m pip install -e ".[dev]"
pytest -q
python scripts/privacy_check.py
```

## License

GNU AGPL-3.0-or-later. See [LICENSE](LICENSE). You may use, study and share it freely; if you modify it and distribute it or run it as a service, you must publish your source under the same license. For a commercial license, contact the author.
