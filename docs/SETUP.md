# Setup, step by step

This guide assumes no programming background. Allow about 30 minutes the first time. You only do it once.

You will need:

- A computer with an internet connection.
- Your CV as a PDF file.

Each step has a "check" line. If the check does not show what is described, stop and read the troubleshooting section at the end before going on.

## 1. Install Python

Python is the language oppilot is written in. You need version 3.10 or newer.

### Windows

1. Open https://www.python.org/downloads/ in your browser and click the big **Download Python 3** button.
2. Run the installer you downloaded.
3. **Important:** on the first screen, tick the box **Add python.exe to PATH** at the bottom. Without it, the later steps fail.
4. Click **Install Now** and wait until it finishes.

Check: press the Windows key, type `cmd`, and open **Command Prompt**. Type this and press Enter:

```
py --version
```

You should see something like `Python 3.12.x`.

### macOS

1. Open https://www.python.org/downloads/ and download the macOS installer. Run it and follow the steps.
2. Or, if you already use Homebrew: `brew install python`.

Check: open **Terminal** (press Command and Space, type `Terminal`). Type `python3 --version` and press Enter.

### Linux

On Ubuntu or Debian, open a terminal and run:

```
sudo apt update
sudo apt install python3 python3-venv git
```

On Fedora:

```
sudo dnf install python3 git
```

Check: `python3 --version`.

## 2. Install Git

Git downloads the project and keeps it up to date.

- **Windows:** download the installer from https://git-scm.com/download/win and click through it with the default choices.
- **macOS:** open Terminal and run `xcode-select --install`, or run `brew install git` with Homebrew.
- **Linux:** already installed in step 1.

Check: `git --version` in Command Prompt or Terminal.

## 3. Download the project

Open a terminal (Command Prompt on Windows, Terminal on macOS and Linux). Go to the folder where you want the project, for example your Documents folder:

Windows:

```
cd %USERPROFILE%\Documents
```

macOS and Linux:

```
cd ~/Documents
```

Then download the project. Replace `OWNER` with the account the project is published under:

```
git clone https://github.com/OWNER/opportunity-pilot.git
cd opportunity-pilot
```

No Git? Open the project page in your browser, click **Code**, then **Download ZIP**, and unzip it into Documents. Rename the folder to `opportunity-pilot`, then open a terminal inside it.

## 4. Create the environment and install oppilot

A "virtual environment" is a private box for this project's packages, so nothing clashes with the rest of your computer. Create it once, then activate it each time you open a new terminal.

### Windows (Command Prompt)

```
py -m venv .venv
.venv\Scripts\activate
python -m pip install -e .
```

If you use PowerShell instead and it refuses to run the activate script, run this once, then try again:

```
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

### macOS and Linux

```
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

Check: after activation, the start of the prompt shows `(.venv)`. Then run:

```
oppilot --version
```

You should see `oppilot 0.1.0`.

Remember: every time you open a new terminal in the project folder, run the **activate** line again before using `oppilot`.

## 5. Create your settings file

```
oppilot init
```

This creates `config.yaml` in the project folder. Open it with a plain text editor: Notepad on Windows, TextEdit (set to plain text) on macOS, or any editor on Linux.

Fill in the `profile` section with your own details. Keep the quotation marks around values, and keep the indentation (two spaces) the same. An example:

```yaml
profile:
  name: Jane Doe
  email: jane@example.com
  phone: "+000 00 000 000"
  school: Example University
  degree: MSc Computer Science
  graduation: Jun 2028
  nationality: ""
  languages: {}
  skills: [Python, SQL, Docker]
  summary: I enjoy turning messy data into clear tools.
  availability: from January 2028
  github: github.com/jane-doe
  linkedin: linkedin.com/in/jane-doe
```

Tips:

- `skills` is a list. Write the tools and methods you really use. oppilot only uses them to find matches in each offer.
- `summary` is a short paragraph about you in your own words. Keep it true.
- Leave `drafting.language` as `en` for English emails or set it to `fr` for French emails.
- You can leave the other sections alone to start with.

Save the file.

## 6. Put your CV in place

Inside the project folder, create a folder called `private` and copy your CV into it, named `cv.pdf`.

- Windows: open the project folder in File Explorer, right-click, **New**, **Folder**, and name it `private`. Then copy your CV into it and rename it `cv.pdf`.
- macOS and Linux: `mkdir private`, then copy the file in with your file manager.

The `private` folder is never uploaded to the internet by this project. Keep it on your computer.

## 7. Run your first search

```
oppilot run
```

The first run can take several minutes because it visits the official sites one at a time, politely. When it finishes, open the file `output/report.html` in the project folder by double-clicking it. It opens in your browser and lists the offers, best matches first.

Also in `output/`: `opportunities.csv`, a spreadsheet you can open in Excel or LibreOffice.

## 8. Write application drafts (optional)

```
oppilot draft
```

This writes one text file per good match into `output/drafts`. Each file has the email address to write to (only when the offer printed one), the subject, your attachments, and the email body. Read each one, change what you want, then copy it into your own email program and send it yourself. oppilot never sends anything.

## 9. Run every day (optional)

First, see exactly what will be created:

```
oppilot schedule show --time 08:00
```

If you are happy with it, install the daily run:

```
oppilot schedule install --time 08:00
```

To remove it later:

```
oppilot schedule remove
```

On Linux computers without a user systemd session, oppilot prints a `cron` line instead. Copy it, then run `crontab -e` and paste it at the bottom.

## 10. Optional extras

- Gmail drafts: follow [GMAIL.md](GMAIL.md).
- Web dashboard (fill in your details and track offers in a browser page): see [DASHBOARD.md](DASHBOARD.md).
- Free local AI for better drafts: see the "Optional: free local AI" section of the README.

## Troubleshooting

**`oppilot` is not recognized, or `command not found`.** The environment is not active. Go to the project folder and run the **activate** line from step 4 first.

**`py` is not recognized (Windows).** Python was installed without **Add python.exe to PATH**. Run the Python installer again, choose **Modify** or reinstall, and tick that box.

**`config.yaml not found`.** You are not in the project folder, or you have not run `oppilot init` yet. Use `cd` to go to the folder that contains `config.yaml`, or pass the file with `oppilot --config path\to\config.yaml run`.

**`externally-managed-environment` (Linux).** The environment is not active, so pip tried to change the system Python. Activate `.venv` and run the install again.

**An offer link does not work.** Some sites change their addresses. Open the official site yourself and search for the offer title.

**"Gmail support needs two extra packages".** Run `python -m pip install -e ".[gmail]"` in the active environment. See [GMAIL.md](GMAIL.md).

**No drafts were written.** Your best offers may be below `drafting.min_score` (70 by default). Try `oppilot draft --top 5`, which takes the five best new offers whatever their score.
