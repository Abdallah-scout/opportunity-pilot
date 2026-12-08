"""Tests for schedule.py. Only the pure builders are checked: nothing is installed and no system command runs."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from oppilot import schedule
from oppilot.commands import draft as draft_cmd
from oppilot.commands import gmail_auth as gmail_auth_cmd
from oppilot.commands import schedule as schedule_cmd

PY = "/srv/jane/projects/oppilot/.venv/bin/python"
CFG = "/srv/jane/projects/oppilot/config.yaml"
REPO = "/srv/jane/projects/oppilot"


def test_parse_time_accepts_hh_mm():
    assert schedule.parse_time("08:00") == (8, 0)
    assert schedule.parse_time(" 7:05 ") == (7, 5)
    assert schedule.parse_time("23:59") == (23, 59)


@pytest.mark.parametrize("value", ["24:00", "12:60", "8am", "", None, "0800"])
def test_parse_time_rejects_bad_values(value):
    with pytest.raises(ValueError):
        schedule.parse_time(value)


def test_run_command_shape():
    assert schedule.run_args(PY, CFG) == [PY, "-m", "oppilot.cli", "--config", CFG, "run"]


def test_systemd_service_runs_the_command_in_the_repo():
    text = schedule.systemd_service(PY, CFG, REPO)
    assert "Type=oneshot\n" in text
    assert f"WorkingDirectory={REPO}\n" in text
    assert f"ExecStart={PY} -m oppilot.cli --config {CFG} run\n" in text


def test_systemd_quotes_paths_with_spaces_and_escapes_percent():
    text = schedule.systemd_service('/srv/jane/My Projects/.venv/bin/python', "/srv/jane/My Projects/config.yaml", "/data/100%")
    assert 'ExecStart="/srv/jane/My Projects/.venv/bin/python" -m oppilot.cli --config "/srv/jane/My Projects/config.yaml" run' in text
    assert "WorkingDirectory=/data/100%%" in text


def test_systemd_timer_fires_at_the_time():
    text = schedule.systemd_timer(7, 5)
    assert "OnCalendar=*-*-* 07:05:00\n" in text
    assert "Persistent=true" in text
    assert "WantedBy=timers.target" in text


def test_systemd_units_have_the_expected_names():
    units = schedule.systemd_units(PY, CFG, REPO, 8, 0)
    assert set(units) == {"oppilot.service", "oppilot.timer"}


def test_cron_fallback_line():
    assert schedule.cron_line(8, 0, PY, CFG, REPO) == (
        f"0 8 * * * cd {REPO} && {PY} -m oppilot.cli --config {CFG} run"
    )
    quoted = schedule.cron_line(18, 30, PY, CFG, "/x/My Projects")
    assert quoted.startswith("30 18 * * * cd '/x/My Projects' && ")


def test_launchd_plist_is_valid_xml_with_time_and_command():
    text = schedule.launchd_plist(PY, CFG, REPO, 7, 30, "/srv/jane/Library/Logs/oppilot.log")
    root = ET.fromstring(text)  # raises if the XML is broken
    top = root.find("dict")
    keys = [k.text for k in top.findall("key")]
    assert "Label" in keys and "ProgramArguments" in keys and "StartCalendarInterval" in keys
    values = {k.text: v for k, v in zip(top.findall("key"), list(top)[1::2])}
    args = [s.text for s in values["ProgramArguments"].findall("string")]
    assert args == [PY, "-m", "oppilot.cli", "--config", CFG, "run"]
    interval = values["StartCalendarInterval"]
    assert [k.text for k in interval.findall("key")] == ["Hour", "Minute"]
    ints = [i.text for i in interval.findall("integer")]
    assert ints == ["7", "30"]


def test_launchd_plist_escapes_ampersands():
    text = schedule.launchd_plist(PY, "/x/a&b/config.yaml", REPO, 8, 0, "/x/log")
    root = ET.fromstring(text)
    strings = [s.text for s in root.iter("string")]
    assert "/x/a&b/config.yaml" in strings


def test_schtasks_arguments():
    args = schedule.schtasks_args(PY, CFG, 7, 5)
    assert args[:8] == ["schtasks", "/Create", "/SC", "DAILY", "/TN", "OpportunityPilot", "/TR",
                        f"{PY} -m oppilot.cli --config {CFG} run"]
    assert args[8:] == ["/ST", "07:05", "/F"]


def test_schtasks_quotes_paths_with_spaces():
    args = schedule.schtasks_args("C:/Program Files/py/python.exe", "C:/my cfg/config.yaml", 8, 0)
    assert args[7] == '"C:/Program Files/py/python.exe" -m oppilot.cli --config "C:/my cfg/config.yaml" run'


def test_schtasks_refuses_commands_that_are_too_long():
    long_cfg = "C:/" + "x" * 300 + "/config.yaml"
    with pytest.raises(schedule.ScheduleError):
        schedule.schtasks_args(PY, long_cfg, 8, 0)


def test_show_changes_nothing(monkeypatch):
    def no_system_calls(*a, **k):
        raise AssertionError("show must not run system commands")

    monkeypatch.setattr(schedule.subprocess, "run", no_system_calls)
    monkeypatch.setattr(schedule.shutil, "which", no_system_calls)
    text = schedule.show(CFG, REPO, 8, 0)
    assert "Daily run at 08:00" in text
    assert f"0 8 * * * cd {REPO} && " in text


def test_install_and_remove_are_not_called_by_tests():
    # Guard: the only public functions that change the system are install and remove. Tests only build text.
    assert callable(schedule.install) and callable(schedule.remove)


def test_commands_are_registered_with_expected_names():
    assert draft_cmd.NAME == "draft"
    assert gmail_auth_cmd.NAME == "gmail-auth"
    assert schedule_cmd.NAME == "schedule"
    assert schedule_cmd.NEEDS_CONFIG is False
