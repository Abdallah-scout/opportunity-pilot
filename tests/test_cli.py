"""End-to-end tests of the commands through oppilot.cli.main. No test touches the network.

Sources: a fake source is registered for the test and fetched through FakeHttp; every real source is disabled
in the test config so nothing else runs.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest
import yaml

from conftest import TEST_DATA, FakeHttp
from oppilot import cli
from oppilot.commands import init as init_cmd
from oppilot.config import deep_merge
from oppilot.models import Opportunity
from oppilot.sources import all_sources
from oppilot.sources.base import REGISTRY, Source
from oppilot.store import Store

COMMANDS = ("init", "sources", "search", "report", "list", "mark", "run", "doctor")
FAKE_URL = "https://example.org/api/jobs"


class FakeSource(Source):
    name = "fake_src"
    title = "Fake Source"
    homepage = "https://example.org"
    domains = ("example.org",)
    kinds = ("internship",)

    def fetch(self, http, cfg):
        for item in http.get_json(FAKE_URL):
            yield Opportunity(
                source=self.name, source_id=str(item["id"]), title=item["title"], org="Example Org",
                url=f"https://example.org/jobs/{item['id']}", kind="internship", location="Rabat, Morocco",
                country="Morocco", description=item.get("description", ""),
            )


class BrokenSource(Source):
    name = "bad_src"
    title = "Broken Source"
    homepage = "https://example.org"
    domains = ("example.org",)
    kinds = ("internship",)

    def fetch(self, http, cfg):
        raise RuntimeError("the site is down")
        yield  # pragma: no cover


class HalfBrokenSource(Source):
    name = "half_src"
    title = "Half Broken"
    homepage = "https://example.org"
    domains = ("example.org",)
    kinds = ("internship",)

    def fetch(self, http, cfg):
        yield Opportunity(source=self.name, source_id="1", title="Data Internship", org="Example Org",
                          url="https://example.org/half/1", kind="internship", location="Rabat, Morocco")
        raise ValueError("page layout changed")


JOBS = [
    {"id": 1, "title": "Data Internship", "description": ""},
    {"id": 2, "title": "Senior Data Lead", "description": ""},
    {"id": 3, "title": "Python Intern", "description": "A registration fee applies."},
]


def _write_config(folder: Path, data: dict | None = None) -> Path:
    path = folder / "config.yaml"
    path.write_text(yaml.safe_dump(deep_merge(TEST_DATA, data or {}), allow_unicode=True), encoding="utf-8")
    return path


def _only(enabled: str | None) -> dict:
    """sources block: exactly one source enabled (or none), every other registered source disabled."""
    return {name: {"enabled": name == enabled} for name in all_sources()}


@pytest.fixture
def fake_registry(monkeypatch):
    for cls in (FakeSource, BrokenSource, HalfBrokenSource):
        monkeypatch.setitem(REGISTRY, cls.name, cls)
    return REGISTRY


@pytest.fixture
def http_for(monkeypatch):
    """Route oppilot.commands.search.Http to a FakeHttp serving the given responses."""

    def install(responses: dict):
        fake = FakeHttp(responses, allowed_domains=("example.org",))
        monkeypatch.setattr("oppilot.commands.search.Http", lambda domains, **kw: fake)
        return fake

    return install


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    """A folder with no config.yaml, used as the current directory."""
    folder = tmp_path / "work"
    folder.mkdir()
    monkeypatch.chdir(folder)
    monkeypatch.delenv("OPPILOT_CONFIG", raising=False)
    return folder


def test_help_lists_every_command(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for name in COMMANDS:
        assert name in out


def test_module_entry_point_shows_help():
    res = subprocess.run([sys.executable, "-m", "oppilot.cli", "--help"], capture_output=True, text=True)
    assert res.returncode == 0
    assert "search" in res.stdout


# ---- init -------------------------------------------------------------------------------------------
@pytest.fixture
def example_file(tmp_path, monkeypatch):
    example = tmp_path / "example" / "config.example.yaml"
    example.parent.mkdir()
    example.write_text("profile:\n  name: \"\"\n# example\n", encoding="utf-8")
    monkeypatch.setattr(init_cmd, "example_path", lambda: example)
    return example


def test_init_copies_the_example_and_creates_the_folders(tmp_path, example_file, capsys):
    target_dir = tmp_path / "new"
    target_dir.mkdir()
    rc = cli.main(["-c", str(target_dir / "config.yaml"), "init"])
    assert rc == 0
    assert (target_dir / "config.yaml").read_text(encoding="utf-8") == example_file.read_text(encoding="utf-8")
    for sub in ("private", "data", "output"):
        assert (target_dir / sub).is_dir()
    assert "Next steps" in capsys.readouterr().out


def test_init_keeps_an_existing_config_unless_forced(tmp_path, example_file, capsys):
    target = tmp_path / "config.yaml"
    target.write_text("profile:\n  name: Jane Doe\n", encoding="utf-8")
    assert cli.main(["-c", str(target), "init"]) == 0
    assert target.read_text(encoding="utf-8") == "profile:\n  name: Jane Doe\n"
    assert "already exists" in capsys.readouterr().out
    assert cli.main(["-c", str(target), "init", "--force"]) == 0
    assert target.read_text(encoding="utf-8") == example_file.read_text(encoding="utf-8")


def test_init_fails_cleanly_when_no_example_exists(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(init_cmd, "example_path", lambda: None)
    rc = cli.main(["-c", str(tmp_path / "config.yaml"), "init"])
    assert rc == 1
    assert "config.example.yaml not found" in capsys.readouterr().err
    assert not (tmp_path / "config.yaml").exists()


# ---- sources ----------------------------------------------------------------------------------------
def test_sources_lists_each_registered_source_with_its_state(tmp_path, fake_registry, capsys):
    cfg_file = _write_config(tmp_path, {"sources": _only("fake_src")})
    assert cli.main(["-c", str(cfg_file), "sources"]) == 0
    out = capsys.readouterr().out
    assert "fake_src" in out and "Fake Source" in out and "https://example.org" in out and "example.org" in out
    line = next(line for line in out.splitlines() if line.startswith("fake_src"))
    assert " yes " in line


def test_sources_markdown_is_a_table_for_the_docs(fake_registry, capsys):
    assert cli.main(["sources", "--markdown"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("| Source | Key | Kinds | Domains | On by default |")
    assert "| [Fake Source](https://example.org) | `fake_src` | internship | example.org | yes |" in out


# ---- search -----------------------------------------------------------------------------------------
def test_search_dry_run_with_zero_sources_exits_zero_and_writes_nothing(tmp_path, capsys):
    cfg_file = _write_config(tmp_path, {"sources": _only(None)})
    assert cli.main(["-c", str(cfg_file), "search", "--dry-run"]) == 0
    assert "No enabled sources" in capsys.readouterr().out
    assert not (tmp_path / "data").exists()


def test_search_with_zero_sources_also_writes_nothing(tmp_path, capsys):
    cfg_file = _write_config(tmp_path, {"sources": _only(None)})
    assert cli.main(["-c", str(cfg_file), "search"]) == 0
    assert not (tmp_path / "data" / "oppilot.db").exists()


def test_search_stores_offers_and_counts_new_and_blocked(tmp_path, fake_registry, http_for, capsys):
    http_for({FAKE_URL: JOBS})
    cfg_file = _write_config(tmp_path, {"sources": _only("fake_src")})
    assert cli.main(["-c", str(cfg_file), "search"]) == 0
    out = capsys.readouterr().out
    assert "fake_src: 3 offers, 3 new, 2 blocked" in out
    store = Store(tmp_path / "data" / "oppilot.db")
    assert len(store.query(include_blocked=True)) == 3
    store.close()
    capsys.readouterr()
    assert cli.main(["-c", str(cfg_file), "search"]) == 0
    assert "fake_src: 3 offers, 0 new, 2 blocked" in capsys.readouterr().out


def test_search_dry_run_reports_new_offers_without_writing(tmp_path, fake_registry, http_for, capsys):
    http_for({FAKE_URL: JOBS})
    cfg_file = _write_config(tmp_path, {"sources": _only("fake_src")})
    assert cli.main(["-c", str(cfg_file), "search"]) == 0
    store = Store(tmp_path / "data" / "oppilot.db")
    before = len(store.query(include_blocked=True))
    store.close()
    capsys.readouterr()
    http_for({FAKE_URL: JOBS + [{"id": 4, "title": "Data Analyst Intern", "description": ""}]})
    assert cli.main(["-c", str(cfg_file), "search", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "fake_src: 4 offers, 1 new, 2 blocked" in out
    assert "Dry run" in out
    store = Store(tmp_path / "data" / "oppilot.db")
    assert len(store.query(include_blocked=True)) == before
    store.close()


def test_one_failing_source_does_not_stop_the_others(tmp_path, fake_registry, http_for, capsys):
    http_for({FAKE_URL: JOBS})
    cfg_file = _write_config(tmp_path, {"sources": {**_only(None), "fake_src": {"enabled": True},
                                                    "bad_src": {"enabled": True}}})
    rc = cli.main(["-c", str(cfg_file), "search"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "fake_src: 3 offers, 3 new" in out
    assert "bad_src: 0 offers, 0 new, 0 blocked | ERROR RuntimeError: the site is down" in out
    assert "1 failed" in out


def test_exit_code_is_one_only_when_every_source_fails(tmp_path, fake_registry, http_for, capsys):
    http_for({})
    cfg_file = _write_config(tmp_path, {"sources": {**_only(None), "bad_src": {"enabled": True}}})
    assert cli.main(["-c", str(cfg_file), "search"]) == 1


def test_items_fetched_before_an_error_are_kept(tmp_path, fake_registry, http_for, capsys):
    http_for({})
    cfg_file = _write_config(tmp_path, {"sources": _only("half_src")})
    rc = cli.main(["-c", str(cfg_file), "search"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "half_src: 1 offers, 1 new" in out and "ERROR ValueError: page layout changed" in out
    store = Store(tmp_path / "data" / "oppilot.db")
    assert [r.opp.source_id for r in store.query(include_blocked=True)] == ["1"]
    store.close()


def test_unknown_source_name_is_an_error(tmp_path, fake_registry, capsys):
    cfg_file = _write_config(tmp_path, {"sources": _only(None)})
    assert cli.main(["-c", str(cfg_file), "search", "--source", "nope"]) == 2
    assert "unknown source(s): nope" in capsys.readouterr().err


def test_disabled_source_named_on_the_command_line_is_skipped(tmp_path, fake_registry, capsys):
    cfg_file = _write_config(tmp_path, {"sources": _only(None)})
    assert cli.main(["-c", str(cfg_file), "search", "--source", "fake_src"]) == 0
    out = capsys.readouterr().out
    assert "fake_src: disabled in config, skipped" in out
    assert "No enabled sources" in out


# ---- list, mark -------------------------------------------------------------------------------------
@pytest.fixture
def searched(tmp_path, fake_registry, http_for, capsys):
    http_for({FAKE_URL: JOBS})
    cfg_file = _write_config(tmp_path, {"sources": _only("fake_src")})
    assert cli.main(["-c", str(cfg_file), "search"]) == 0
    capsys.readouterr()
    return cfg_file


def test_list_prints_a_compact_table_of_unblocked_offers(searched, capsys):
    assert cli.main(["-c", str(searched), "list"]) == 0
    out = capsys.readouterr().out
    assert "SCORE" in out and "fake_src:1" in out
    assert "Senior Data Lead" not in out  # blocked offers are not listed


def test_list_filters_by_status_min_score_new_and_limit(searched, capsys):
    cfg = str(searched)
    assert cli.main(["-c", cfg, "list", "--min-score", "90"]) == 0
    assert "No matching offers." in capsys.readouterr().out
    assert cli.main(["-c", cfg, "list", "--new", "--limit", "1"]) == 0
    lines = [line for line in capsys.readouterr().out.splitlines()[1:] if line.strip()]
    assert len(lines) == 1
    assert cli.main(["-c", cfg, "list", "--status", "applied"]) == 0
    assert "No matching offers." in capsys.readouterr().out


def test_mark_sets_status_and_note_and_list_shows_it(searched, capsys):
    cfg = str(searched)
    assert cli.main(["-c", cfg, "mark", "fake_src:1", "applied", "--note", "sent CV"]) == 0
    assert "fake_src:1: new -> applied" in capsys.readouterr().out
    assert cli.main(["-c", cfg, "list", "--status", "applied"]) == 0
    assert "fake_src:1" in capsys.readouterr().out
    store = Store(Path(searched).parent / "data" / "oppilot.db")
    rec = store.get("fake_src:1")
    store.close()
    assert (rec.status, rec.note) == ("applied", "sent CV")


def test_mark_unknown_uid_fails(searched, capsys):
    assert cli.main(["-c", str(searched), "mark", "fake_src:404", "applied"]) == 1
    assert "no offer with uid 'fake_src:404'" in capsys.readouterr().err


def test_mark_rejects_an_unknown_status(searched):
    with pytest.raises(SystemExit) as exc:
        cli.main(["-c", str(searched), "mark", "fake_src:1", "maybe"])
    assert exc.value.code == 2


# ---- report, run ------------------------------------------------------------------------------------
def test_report_command_writes_the_three_files(searched, capsys):
    assert cli.main(["-c", str(searched), "report"]) == 0
    out_dir = Path(searched).parent / "output"
    out = capsys.readouterr().out
    for name in ("report.html", "report.md", "opportunities.csv"):
        assert (out_dir / name).is_file()
        assert name in out


def test_run_searches_then_writes_reports_with_new_badges(tmp_path, fake_registry, http_for, capsys):
    http_for({FAKE_URL: JOBS})
    cfg_file = _write_config(tmp_path, {"sources": _only("fake_src")})
    assert cli.main(["-c", str(cfg_file), "run"]) == 0
    out = capsys.readouterr().out
    assert "fake_src: 3 offers, 3 new, 2 blocked" in out
    html = (tmp_path / "output" / "report.html").read_text(encoding="utf-8")
    main = html.split("<h2>Offers</h2>", 1)[1].split('<details class="blocked">', 1)[0]
    assert main.count('class="badge"') == 1  # the one unblocked offer is new in this run
    assert html.count('class="badge"') == 3  # blocked offers are new too, and keep their badge in the blocked section
    assert "report:" in out and "csv:" in out


def test_run_with_drafting_auto_off_does_not_draft(tmp_path, fake_registry, http_for, monkeypatch, capsys):
    http_for({FAKE_URL: JOBS})
    calls: list = []
    fake_module = types.ModuleType("oppilot.drafting")
    fake_module.draft_new = lambda cfg, store: calls.append(1) or 0
    monkeypatch.setitem(sys.modules, "oppilot.drafting", fake_module)
    cfg_file = _write_config(tmp_path, {"sources": _only("fake_src"), "drafting": {"auto": False}})
    assert cli.main(["-c", str(cfg_file), "run"]) == 0
    assert calls == []


def test_run_with_drafting_auto_on_calls_draft_new(tmp_path, fake_registry, http_for, monkeypatch, capsys):
    http_for({FAKE_URL: JOBS})
    fake_module = types.ModuleType("oppilot.drafting")
    fake_module.draft_new = lambda cfg, store: 2
    monkeypatch.setitem(sys.modules, "oppilot.drafting", fake_module)
    cfg_file = _write_config(tmp_path, {"sources": _only("fake_src"), "drafting": {"auto": True}})
    assert cli.main(["-c", str(cfg_file), "run"]) == 0
    assert "drafting: 2 draft(s)" in capsys.readouterr().out


def test_run_with_drafting_auto_on_but_no_drafting_module_says_so(tmp_path, fake_registry, http_for, monkeypatch,
                                                                    capsys):
    http_for({FAKE_URL: JOBS})
    monkeypatch.setitem(sys.modules, "oppilot.drafting", None)  # makes the import raise ImportError
    cfg_file = _write_config(tmp_path, {"sources": _only("fake_src"), "drafting": {"auto": True}})
    assert cli.main(["-c", str(cfg_file), "run"]) == 0
    assert "drafting: skipped" in capsys.readouterr().out


def test_run_with_no_enabled_sources_still_writes_reports(tmp_path, capsys):
    cfg_file = _write_config(tmp_path, {"sources": _only(None)})
    assert cli.main(["-c", str(cfg_file), "run"]) == 0
    assert (tmp_path / "output" / "report.html").is_file()
    assert "No enabled sources" in capsys.readouterr().out


# ---- doctor -----------------------------------------------------------------------------------------
def test_doctor_prints_ok_and_warn_lines(tmp_path, capsys):
    cfg_file = _write_config(tmp_path, {"profile": {"phone": "", "cv_path": "private/cv.pdf"}})
    assert cli.main(["-c", str(cfg_file), "doctor"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines and all(line.startswith(("OK", "WARN")) for line in lines)
    assert any(line.startswith("OK") and "python" in line for line in lines)
    assert any(line.startswith("WARN profile") and "phone" in line for line in lines)
    assert any(line.startswith("WARN cv") for line in lines)


def test_doctor_runs_without_a_config_file(workdir, capsys):
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "WARN config" in out and "oppilot init" in out


def test_doctor_checks_gitignore_inside_a_git_repo(tmp_path, capsys):
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("config.yaml\nprivate/\n", encoding="utf-8")
    cfg_file = _write_config(tmp_path)
    assert cli.main(["-c", str(cfg_file), "doctor"]) == 0
    out = capsys.readouterr().out
    assert "OK   git ignore: config.yaml is git-ignored" in out
    assert "OK   git ignore: private/ is git-ignored" in out


def test_doctor_warns_when_config_is_not_gitignored(tmp_path, capsys):
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    cfg_file = _write_config(tmp_path)
    assert cli.main(["-c", str(cfg_file), "doctor"]) == 0
    assert "WARN git ignore: config.yaml is NOT git-ignored" in capsys.readouterr().out
