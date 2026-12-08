"""Daily run for Linux (systemd user timer, cron as fallback), macOS (launchd) and Windows (Task Scheduler).

The pure builders (systemd_units, launchd_plist, schtasks_args, cron_line) only return text, so they can be
tested without installing anything. install(), remove() and show() are the only functions that touch the system.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

TASK_NAME = "OpportunityPilot"       # Windows scheduled task name
LAUNCHD_LABEL = "org.opportunity-pilot.daily"
UNIT = "oppilot"                     # systemd unit base name: oppilot.timer and oppilot.service
WIN_TASK_COMMAND_LIMIT = 261         # Task Scheduler limit for the /TR argument


class ScheduleError(Exception):
    """Scheduling could not be done. The message explains what to do."""


def parse_time(text: str | None) -> tuple[int, int]:
    """'08:00' -> (8, 0). Raises ValueError for anything else."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", text or "")
    if not m:
        raise ValueError(f"time must look like 08:00, got {text!r}")
    hour, minute = int(m.group(1)), int(m.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"time out of range: {text!r}")
    return hour, minute


def run_args(python: str | Path, config: str | Path) -> list[str]:
    """The command every scheduler runs: <venv python> -m oppilot.cli --config <abs config> run."""
    return [str(python), "-m", "oppilot.cli", "--config", str(config), "run"]


def _sd_word(arg: str) -> str:
    """Quote one ExecStart word for systemd. % is doubled because systemd treats it as a specifier."""
    if re.fullmatch(r"[A-Za-z0-9_./:=+-]+", arg):
        return arg
    return '"' + arg.replace("%", "%%").replace("\\", "\\\\").replace('"', '\\"') + '"'


def systemd_service(python: str | Path, config: str | Path, workdir: str | Path) -> str:
    exec_start = " ".join(_sd_word(a) for a in run_args(python, config))
    return (
        "[Unit]\n"
        "Description=Opportunity Pilot: daily search\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"WorkingDirectory={str(workdir).replace('%', '%%')}\n"
        f"ExecStart={exec_start}\n"
    )


def systemd_timer(hour: int, minute: int) -> str:
    return (
        "[Unit]\n"
        f"Description=Opportunity Pilot: run every day at {hour:02d}:{minute:02d}\n"
        "\n"
        "[Timer]\n"
        f"OnCalendar=*-*-* {hour:02d}:{minute:02d}:00\n"
        "Persistent=true\n"
        f"Unit={UNIT}.service\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


def systemd_units(python, config, workdir, hour: int, minute: int) -> dict[str, str]:
    return {
        f"{UNIT}.service": systemd_service(python, config, workdir),
        f"{UNIT}.timer": systemd_timer(hour, minute),
    }


def cron_line(hour: int, minute: int, python, config, workdir) -> str:
    """Fallback for Linux systems without a user systemd session."""
    cmd = " ".join(shlex.quote(a) for a in run_args(python, config))
    return f"{minute} {hour} * * * cd {shlex.quote(str(workdir))} && {cmd}"


def launchd_plist(python, config, workdir, hour: int, minute: int, log_path) -> str:
    args = "".join(f"    <string>{escape(a)}</string>\n" for a in run_args(python, config))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTD/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n'
        "<dict>\n"
        "  <key>Label</key>\n"
        f"  <string>{LAUNCHD_LABEL}</string>\n"
        "  <key>ProgramArguments</key>\n"
        "  <array>\n"
        f"{args}"
        "  </array>\n"
        "  <key>WorkingDirectory</key>\n"
        f"  <string>{escape(str(workdir))}</string>\n"
        "  <key>StartCalendarInterval</key>\n"
        "  <dict>\n"
        "    <key>Hour</key>\n"
        f"    <integer>{hour}</integer>\n"
        "    <key>Minute</key>\n"
        f"    <integer>{minute}</integer>\n"
        "  </dict>\n"
        "  <key>StandardOutPath</key>\n"
        f"  <string>{escape(str(log_path))}</string>\n"
        "  <key>StandardErrorPath</key>\n"
        f"  <string>{escape(str(log_path))}</string>\n"
        "</dict>\n"
        "</plist>\n"
    )


def schtasks_args(python, config, hour: int, minute: int) -> list[str]:
    """Arguments for schtasks.exe. Raises ScheduleError if the command is too long for Task Scheduler."""
    def word(a: str) -> str:
        return f'"{a}"' if (" " in a or "\t" in a) else a

    tr = " ".join(word(a) for a in run_args(python, config))
    if len(tr) > WIN_TASK_COMMAND_LIMIT:
        raise ScheduleError(
            f"the command is {len(tr)} characters, Task Scheduler allows {WIN_TASK_COMMAND_LIMIT}. "
            "Move the project folder to a shorter path."
        )
    return ["schtasks", "/Create", "/SC", "DAILY", "/TN", TASK_NAME, "/TR", tr,
            "/ST", f"{hour:02d}:{minute:02d}", "/F"]


# ---- system actions -------------------------------------------------------

def _systemd_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "systemd" / "user"


def _systemctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)


def _cron_hint(hour, minute, python, config, workdir) -> str:
    return ("Add this line to your crontab (run `crontab -e`):\n"
            + cron_line(hour, minute, python, config, workdir))


def _install_linux(python, config, workdir, hour, minute) -> str:
    if shutil.which("systemctl") is None:
        return "systemd was not found on this computer.\n" + _cron_hint(hour, minute, python, config, workdir)
    d = _systemd_dir()
    d.mkdir(parents=True, exist_ok=True)
    units = systemd_units(python, config, workdir, hour, minute)
    for name, text in units.items():
        (d / name).write_text(text, encoding="utf-8")
    r = _systemctl("daemon-reload")
    if r.returncode == 0:
        r = _systemctl("enable", "--now", f"{UNIT}.timer")
    if r.returncode != 0:
        for name in units:
            (d / name).unlink(missing_ok=True)
        detail = (r.stderr or r.stdout).strip() or "no systemd user session"
        return (f"systemd user timer could not be enabled ({detail}).\n"
                + _cron_hint(hour, minute, python, config, workdir))
    return (f"Installed {d / (UNIT + '.timer')}\n"
            f"It runs every day at {hour:02d}:{minute:02d}. Check with: systemctl --user list-timers")


def _remove_linux() -> str:
    d = _systemd_dir()
    have_systemctl = shutil.which("systemctl") is not None
    if have_systemctl:
        _systemctl("disable", "--now", f"{UNIT}.timer")
    removed = []
    for name in (f"{UNIT}.timer", f"{UNIT}.service"):
        p = d / name
        if p.exists():
            p.unlink()
            removed.append(str(p))
    if have_systemctl:
        _systemctl("daemon-reload")
    if not removed:
        return "No systemd timer was installed by oppilot."
    return "Removed " + ", ".join(removed) + ". If you added a crontab line by hand, remove it with crontab -e."


def _plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"


def _log_path() -> Path:
    return Path.home() / "Library" / "Logs" / "oppilot.log"


def _install_mac(python, config, workdir, hour, minute) -> str:
    p = _plist_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    _log_path().parent.mkdir(parents=True, exist_ok=True)
    p.write_text(launchd_plist(python, config, workdir, hour, minute, _log_path()), encoding="utf-8")
    subprocess.run(["launchctl", "unload", "-w", str(p)], capture_output=True)  # not loaded yet is fine
    r = subprocess.run(["launchctl", "load", "-w", str(p)], capture_output=True, text=True)
    if r.returncode != 0:
        raise ScheduleError(f"launchctl could not load {p}: {(r.stderr or r.stdout).strip()}")
    return f"Installed {p}\nIt runs every day at {hour:02d}:{minute:02d}. Log: {_log_path()}"


def _remove_mac() -> str:
    p = _plist_path()
    if not p.exists():
        return "No launchd job was installed by oppilot."
    subprocess.run(["launchctl", "unload", "-w", str(p)], capture_output=True)
    p.unlink()
    return f"Removed {p}"


def _install_windows(python, config, workdir, hour, minute) -> str:
    r = subprocess.run(schtasks_args(python, config, hour, minute), capture_output=True, text=True)
    if r.returncode != 0:
        raise ScheduleError(f"schtasks failed: {(r.stderr or r.stdout).strip()}")
    return f"Installed scheduled task {TASK_NAME}. It runs every day at {hour:02d}:{minute:02d}."


def _remove_windows() -> str:
    r = subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True, text=True)
    if r.returncode != 0:
        return f"No scheduled task named {TASK_NAME} was found."
    return f"Removed scheduled task {TASK_NAME}."


def _platform() -> str:
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "mac"
    if sys.platform == "win32":
        return "windows"
    return "other"


def install(config: str | Path, workdir: str | Path, hour: int, minute: int) -> str:
    python = sys.executable
    note = ""
    if sys.prefix == sys.base_prefix:
        note = ("Note: this Python is not in a virtual environment. The schedule will use it, "
                "so run this command from the environment where oppilot is installed.\n")
    kind = _platform()
    if kind == "linux":
        msg = _install_linux(python, config, workdir, hour, minute)
    elif kind == "mac":
        msg = _install_mac(python, config, workdir, hour, minute)
    elif kind == "windows":
        msg = _install_windows(python, config, workdir, hour, minute)
    else:
        msg = "Automatic scheduling is not supported on this system. " + _cron_hint(hour, minute, python, config, workdir)
    return note + msg


def remove() -> str:
    kind = _platform()
    if kind == "linux":
        return _remove_linux()
    if kind == "mac":
        return _remove_mac()
    if kind == "windows":
        return _remove_windows()
    return "Automatic scheduling is not supported on this system, so there is nothing to remove."


def show(config: str | Path, workdir: str | Path, hour: int, minute: int) -> str:
    """Print what install would write. Changes nothing."""
    python = sys.executable
    kind = _platform()
    lines = [f"Daily run at {hour:02d}:{minute:02d}", ""]
    if kind == "linux":
        for name, text in systemd_units(python, config, workdir, hour, minute).items():
            lines += [f"--- {name} ---", text]
    elif kind == "mac":
        lines += [f"--- {_plist_path()} ---",
                  launchd_plist(python, config, workdir, hour, minute, _log_path())]
    elif kind == "windows":
        lines += ["schtasks command:", " ".join(schtasks_args(python, config, hour, minute))]
    lines += ["", "Cron fallback (Linux and macOS without launchd):",
              cron_line(hour, minute, python, config, workdir)]
    return "\n".join(lines)
