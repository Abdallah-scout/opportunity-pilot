"""Tests for oppilot.report: HTML/Markdown/CSV output, escaping, NEW badges, blocked section and sorting hooks."""
from __future__ import annotations

import csv
import re
from pathlib import Path

import pytest

from oppilot.report import write_reports
from oppilot.scoring import ScoreResult


def _seed(store, make_opp):
    """Three offers: one strong, one weak, one blocked. Returns nothing; use the store."""
    strong = make_opp(source="s", source_id="strong", title="Data Platform Internship", url="https://jobs.example.org/1")
    weak = make_opp(source="s", source_id="weak", title="Office Assistant", url="https://jobs.example.org/2",
                    kind="job", location="Lima", country="Peru")
    blocked = make_opp(source="s", source_id="bad", title="Senior Data Lead", url="https://jobs.example.org/3")
    store.upsert([
        (weak, ScoreResult(score=30, reasons=["Location: Morocco"], blockers=[])),
        (strong, ScoreResult(score=85, reasons=["Kind: internship", "Title keywords: data"], blockers=[])),
        (blocked, ScoreResult(score=20, reasons=["Kind: internship"], blockers=['Title has an excluded word: "Senior".'])),
    ])


def _rows(html: str) -> list[str]:
    return re.findall(r"<tr>(.*?)</tr>", html, flags=re.S)


def _main_section(html: str) -> str:
    return html.split("<h2>Offers</h2>", 1)[1].split('<details class="blocked">', 1)[0]


@pytest.fixture
def report(cfg, store, make_opp):
    _seed(store, make_opp)
    paths = write_reports(cfg, store, ["s:strong"])
    return {k: Path(v).read_text(encoding="utf-8") for k, v in paths.items() if k in ("html", "md")} | {"paths": paths}


def test_write_reports_creates_three_files_in_the_output_folder(cfg, store, make_opp):
    _seed(store, make_opp)
    paths = write_reports(cfg, store, [])
    assert set(paths) == {"html", "md", "csv"}
    out = Path(cfg["paths"]["output"])
    assert Path(paths["html"]) == out / "report.html"
    assert Path(paths["md"]) == out / "report.md"
    assert Path(paths["csv"]) == out / "opportunities.csv"
    for p in paths.values():
        assert Path(p).is_file()


def test_html_is_one_self_contained_file(report):
    html = report["html"]
    assert "<link" not in html
    assert "<script src" not in html
    assert "src=" not in html
    assert html.count("<script>") == 1
    assert "<style>" in html


def test_html_sort_script_and_numeric_score_column_are_present(report):
    html = report["html"]
    assert 'class="sortable"' in html
    assert 'data-type="num"' in html
    assert "addEventListener" in html


def test_html_escapes_text_from_sources(cfg, store, make_opp):
    evil = make_opp(source="s", source_id="x", title='<img src=x onerror=alert(1)> & "Co"', org="<b>bold</b>",
                    url="https://jobs.example.org/x")
    store.upsert([(evil, ScoreResult(score=50, reasons=["<script>alert(2)</script>"], blockers=[]))])
    html = Path(write_reports(cfg, store, [])["html"]).read_text(encoding="utf-8")
    assert "<img src=x" not in html
    assert "&lt;img src=x onerror=alert(1)&gt; &amp; &quot;Co&quot;" in html
    assert "&lt;b&gt;bold&lt;/b&gt;" in html
    assert "<script>alert(2)" not in html
    assert "&lt;script&gt;alert(2)&lt;/script&gt;" in html


def test_only_http_and_https_links_are_clickable(cfg, store, make_opp):
    bad = make_opp(source="s", source_id="js", title="Click me", url="javascript:alert(1)")
    good = make_opp(source="s", source_id="ok", title="Read me", url="https://jobs.example.org/ok")
    store.upsert([(bad, ScoreResult(score=50, reasons=[], blockers=[])),
                  (good, ScoreResult(score=40, reasons=[], blockers=[]))])
    html = Path(write_reports(cfg, store, [])["html"]).read_text(encoding="utf-8")
    assert "javascript:" not in html
    assert "Click me" in html
    assert 'href="https://jobs.example.org/ok"' in html


def test_main_table_is_sorted_by_score_best_first(report):
    main = _main_section(report["html"])
    assert main.index("Data Platform Internship") < main.index("Office Assistant")


def test_new_badge_only_on_offers_first_seen_in_this_run(report):
    rows = _rows(report["html"])
    with_badge = [r for r in rows if "NEW" in r]
    assert len(with_badge) == 1
    assert "Data Platform Internship" in with_badge[0]


def test_blocked_offers_are_in_the_collapsed_section_only(report):
    html = report["html"]
    main = _main_section(html)
    assert "Senior Data Lead" not in main
    blocked_part = html.split('<details class="blocked">', 1)[1]
    assert "Senior Data Lead" in blocked_part
    assert blocked_part.index("Senior Data Lead") < blocked_part.index("</details>")
    assert "<summary>Blocked offers (1)</summary>" in html


def test_details_cell_lists_reasons_and_blockers(report):
    html = report["html"]
    assert "<li>Kind: internship</li>" in html
    assert "<li class='blocker'>Title has an excluded word: &quot;Senior&quot;.</li>" in html


def test_links_open_in_a_new_tab_safely(report):
    assert 'rel="noopener noreferrer"' in report["html"]


def test_markdown_has_offers_and_blocked_tables_with_escaped_pipes(cfg, store, make_opp):
    tricky = make_opp(source="s", source_id="p", title="A | B *star* [x]", url="https://jobs.example.org/p")
    store.upsert([(tricky, ScoreResult(score=50, reasons=["Kind: internship"], blockers=[]))])
    md = Path(write_reports(cfg, store, [])["md"]).read_text(encoding="utf-8")
    assert "| Score | Title | Organisation | Kind | Location | Deadline | Source | Status | New | Why |" in md
    assert r"A \| B \*star\* \[x\]" in md
    assert "[A" in md and "](https://jobs.example.org/p)" in md
    assert "## Blocked (0)" in md


def test_markdown_lists_blocked_offers_with_their_blockers(report):
    md = report["md"]
    assert "## Blocked (1)" in md
    assert 'Title has an excluded word: "Senior".' in md


def test_markdown_marks_new_offers(report):
    md = report["md"]
    assert "| NEW |" in md


def test_csv_has_header_one_row_per_offer_and_flags(cfg, store, make_opp):
    _seed(store, make_opp)
    paths = write_reports(cfg, store, ["s:strong"])
    with open(paths["csv"], newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 3
    assert rows[0]["uid"] == "s:strong" and rows[0]["score"] == "85"
    by_uid = {r["uid"]: r for r in rows}
    assert by_uid["s:strong"]["new_in_run"] == "yes"
    assert by_uid["s:weak"]["new_in_run"] == "no"
    assert by_uid["s:bad"]["blocked"] == "yes"
    assert by_uid["s:bad"]["blockers"].startswith("Title has an excluded word")
    assert by_uid["s:strong"]["blocked"] == "no"
    assert by_uid["s:strong"]["url"] == "https://jobs.example.org/1"


def test_csv_neutralises_spreadsheet_formulas(cfg, store, make_opp):
    evil = make_opp(source="s", source_id="f", title='=HYPERLINK("http://x.example","click")', org="+SUM(1)",
                    url="https://jobs.example.org/f")
    store.upsert([(evil, ScoreResult(score=50, reasons=[], blockers=[]))])
    paths = write_reports(cfg, store, [])
    with open(paths["csv"], newline="", encoding="utf-8") as fh:
        row = next(csv.DictReader(fh))
    assert row["title"].startswith("'=HYPERLINK")
    assert row["org"].startswith("'+SUM")


def test_empty_store_still_writes_all_three_files(cfg, store):
    paths = write_reports(cfg, store, [])
    assert "No offers yet" in Path(paths["html"]).read_text(encoding="utf-8")
    assert "No offers yet" in Path(paths["md"]).read_text(encoding="utf-8")
    with open(paths["csv"], newline="", encoding="utf-8") as fh:
        assert fh.readline().startswith("uid,score,status,blocked,new_in_run")
        assert fh.readline() == ""


def test_reports_are_utf8_with_accents_preserved(cfg, store, make_opp):
    accent = make_opp(source="s", source_id="u", title="Stage PFE: génie électrique", url="https://jobs.example.org/u")
    store.upsert([(accent, ScoreResult(score=60, reasons=["Kind: pfe"], blockers=[]))])
    paths = write_reports(cfg, store, [])
    assert "génie électrique" in Path(paths["html"]).read_text(encoding="utf-8")
    assert "génie électrique" in Path(paths["md"]).read_text(encoding="utf-8")
