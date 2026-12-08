"""Write the offer reports from the store: output/report.html (one self-contained file with a sortable table),
output/report.md and output/opportunities.csv. Every value from a source is HTML- or Markdown-escaped.
Blocked offers go to their own collapsed section (HTML) or table (Markdown), and to the CSV with blocked=yes.
"""
from __future__ import annotations

import csv
import html
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

from .store import Record, Store

CSV_FIELDS = ("uid", "score", "status", "blocked", "new_in_run", "title", "org", "kind", "location", "country",
              "remote", "posted", "deadline", "source", "url", "apply_email", "reasons", "blockers",
              "first_seen", "last_seen", "note")
TABLE_HEAD = ("Score", "Title", "Organisation", "Kind", "Location", "Deadline", "Source", "Status", "Why")

HTML_HEAD = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Opportunity Pilot report</title>
<style>
body { font-family: system-ui, sans-serif; margin: 1.5rem; color: #1d1d1f; }
table { border-collapse: collapse; width: 100%; font-size: 0.9rem; }
th, td { border-bottom: 1px solid #ddd; padding: 0.35rem 0.5rem; text-align: left; vertical-align: top; }
th { cursor: pointer; background: #f4f4f6; position: sticky; top: 0; }
tr:hover td { background: #fafafa; }
.badge { background: #0a7d32; color: #fff; border-radius: 4px; padding: 0 0.35rem; font-size: 0.75rem; }
.muted { color: #666; }
details summary { cursor: pointer; }
details.blocked > summary { color: #9a3412; margin: 1rem 0; }
li.blocker { color: #9a3412; }
</style>
</head>
<body>
"""

HTML_SCRIPT = """
(function () {
  function cellValue(row, col) {
    var cell = row.cells[col];
    if (!cell) { return ""; }
    var v = cell.getAttribute("data-v");
    return (v !== null ? v : cell.textContent).trim();
  }
  document.querySelectorAll("table.sortable").forEach(function (table) {
    var heads = table.tHead ? table.tHead.rows[0].cells : [];
    Array.prototype.forEach.call(heads, function (th, col) {
      th.addEventListener("click", function () {
        var body = table.tBodies[0];
        var asc = th.getAttribute("data-dir") !== "asc";
        Array.prototype.forEach.call(heads, function (h) { h.removeAttribute("data-dir"); });
        th.setAttribute("data-dir", asc ? "asc" : "desc");
        var numeric = th.getAttribute("data-type") === "num";
        var rows = Array.prototype.slice.call(body.rows);
        rows.sort(function (a, b) {
          var x = cellValue(a, col), y = cellValue(b, col);
          var r = numeric ? (parseFloat(x) || 0) - (parseFloat(y) || 0) : x.localeCompare(y);
          return asc ? r : -r;
        });
        rows.forEach(function (row) { body.appendChild(row); });
      });
    });
  });
})();
"""

_MD_ESCAPES = str.maketrans({"\\": "\\\\", "|": "\\|", "*": "\\*", "_": "\\_", "`": "\\`",
                             "[": "\\[", "]": "\\]", "<": "&lt;", ">": "&gt;"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _e(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _md(value) -> str:
    return " ".join(("" if value is None else str(value)).split()).translate(_MD_ESCAPES)


def _safe_href(url: str | None) -> str:
    """Only http(s) links are clickable; anything else (javascript:, data:, empty) is shown as plain text."""
    parts = urlparse(url or "")
    return (url or "").strip() if parts.scheme in ("http", "https") and parts.netloc else ""


def _csv_cell(value):
    """Stop spreadsheet formula injection: text starting with = + - @ or a tab is prefixed with an apostrophe."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _location(r: Record) -> str:
    return r.opp.location or r.opp.country or ""


def _why_html(r: Record) -> str:
    items = [f"<li class='blocker'>{_e(b)}</li>" for b in r.blockers]
    items += [f"<li>{_e(x)}</li>" for x in r.reasons]
    label = f"{len(r.reasons)} reason(s)" + (f", {len(r.blockers)} blocker(s)" if r.blockers else "")
    body = "".join(items) or "<li class='muted'>No details</li>"
    return f"<details><summary>{_e(label)}</summary><ul>{body}</ul></details>"


def _row_html(r: Record, new: set[str]) -> str:
    o = r.opp
    title = o.title or "(untitled)"
    href = _safe_href(o.url)
    link = (f'<a href="{_e(href)}" rel="noopener noreferrer" target="_blank">{_e(title)}</a>'
            if href else _e(title))
    badge = ' <span class="badge">NEW</span>' if o.uid in new else ""
    cells = [
        f'<td data-v="{r.score}">{r.score}</td>',
        f'<td data-v="{_e(title)}">{link}{badge}</td>',
        f"<td>{_e(o.org)}</td>",
        f"<td>{_e(o.kind)}</td>",
        f"<td>{_e(_location(r))}</td>",
        f"<td>{_e(o.deadline or '')}</td>",
        f"<td>{_e(o.source)}</td>",
        f"<td>{_e(r.status)}</td>",
        f"<td>{_why_html(r)}</td>",
    ]
    return "<tr>" + "".join(cells) + "</tr>"


def _table_html(records: list[Record], new: set[str]) -> str:
    head = "".join(
        '<th data-type="num">Score</th>' if h == "Score" else f"<th>{_e(h)}</th>" for h in TABLE_HEAD
    )
    rows = "\n".join(_row_html(r, new) for r in records)
    return f'<table class="sortable"><thead><tr>{head}</tr></thead><tbody>\n{rows}\n</tbody></table>'


def render_html(shown: list[Record], blocked: list[Record], new: set[str], generated: str) -> str:
    parts = [
        HTML_HEAD,
        "<h1>Opportunity Pilot</h1>",
        f'<p class="muted">Generated {_e(generated)}. {len(shown)} offers, {len(blocked)} blocked, '
        f"{len(new)} new in this run.</p>",
        "<h2>Offers</h2>",
    ]
    if shown:
        parts.append(_table_html(shown, new))
    else:
        parts.append('<p class="muted">No offers yet. Run <code>oppilot search</code>, then <code>oppilot report</code>.</p>')
    parts.append(f'<details class="blocked"><summary>Blocked offers ({len(blocked)})</summary>')
    parts.append(_table_html(blocked, new) if blocked else '<p class="muted">None.</p>')
    parts.append("</details>")
    parts.append(f"<script>{HTML_SCRIPT}</script>")
    parts.append("</body>\n</html>\n")
    return "\n".join(parts)


def _md_table(headers: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def _md_title(r: Record) -> str:
    text = _md(r.opp.title or "(untitled)")
    href = _safe_href(r.opp.url)
    if not href:
        return text
    safe = href.replace(" ", "%20").replace("(", "%28").replace(")", "%29").replace("|", "%7C")
    return f"[{text}]({safe})"


def render_md(shown: list[Record], blocked: list[Record], new: set[str], generated: str) -> str:
    lines = [
        "# Opportunity Pilot report",
        "",
        f"Generated {generated}. {len(shown)} offers, {len(blocked)} blocked, {len(new)} new in this run.",
        "",
        "## Offers",
        "",
    ]
    if shown:
        rows = [
            [str(r.score), _md_title(r), _md(r.opp.org), _md(r.opp.kind), _md(_location(r)),
             _md(r.opp.deadline or ""), _md(r.opp.source), _md(r.status),
             "NEW" if r.opp.uid in new else "", _md("; ".join(r.reasons))]
            for r in shown
        ]
        lines += _md_table(["Score", "Title", "Organisation", "Kind", "Location", "Deadline", "Source", "Status",
                            "New", "Why"], rows)
    else:
        lines.append("No offers yet. Run `oppilot search`, then `oppilot report`.")
    lines += ["", f"## Blocked ({len(blocked)})", ""]
    if blocked:
        rows = [
            [str(r.score), _md_title(r), _md(r.opp.org), _md(r.opp.kind), _md(r.opp.source),
             _md("; ".join(r.blockers))]
            for r in blocked
        ]
        lines += _md_table(["Score", "Title", "Organisation", "Kind", "Source", "Blockers"], rows)
    else:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def _write_csv(path: Path, records: list[Record], new: set[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(CSV_FIELDS)
        for r in records:
            o = r.opp
            row = {
                "uid": o.uid, "score": r.score, "status": r.status,
                "blocked": "yes" if r.blockers else "no", "new_in_run": "yes" if o.uid in new else "no",
                "title": o.title, "org": o.org, "kind": o.kind, "location": o.location, "country": o.country,
                "remote": "" if o.remote is None else ("yes" if o.remote else "no"),
                "posted": o.posted or "", "deadline": o.deadline or "", "source": o.source, "url": o.url,
                "apply_email": o.apply_email or "", "reasons": " | ".join(r.reasons),
                "blockers": " | ".join(r.blockers), "first_seen": r.first_seen, "last_seen": r.last_seen,
                "note": r.note,
            }
            writer.writerow([_csv_cell(row[name]) for name in CSV_FIELDS])


def write_reports(cfg: dict, store: Store, new_uids: Iterable[str]) -> dict[str, str]:
    """Write report.html, report.md and opportunities.csv into cfg paths.output. Returns {"html", "md", "csv"} paths.
    new_uids are the offers first seen in this run (they get the NEW badge)."""
    out_dir = Path(cfg["paths"]["output"])
    out_dir.mkdir(parents=True, exist_ok=True)
    new = set(new_uids or [])
    generated = _now()
    everything = store.query(include_blocked=True)
    shown = [r for r in everything if not r.blockers]
    blocked = [r for r in everything if r.blockers]
    paths = {"html": out_dir / "report.html", "md": out_dir / "report.md", "csv": out_dir / "opportunities.csv"}
    paths["html"].write_text(render_html(shown, blocked, new, generated), encoding="utf-8")
    paths["md"].write_text(render_md(shown, blocked, new, generated), encoding="utf-8")
    _write_csv(paths["csv"], everything, new)
    return {name: str(path) for name, path in paths.items()}
