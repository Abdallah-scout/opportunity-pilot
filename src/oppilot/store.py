"""SQLite store for offers: one row per uid with the latest data and score, the user's status and notes, and an event log.

upsert() never downgrades the user's work: a status other than "new" survives later searches.
Timestamps are ISO 8601 in UTC with second precision, so string comparison orders them correctly.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from .models import Opportunity

if TYPE_CHECKING:  # pragma: no cover
    from .scoring import ScoreResult

STATUSES = ("new", "shortlisted", "drafted", "applied", "interview", "offer", "rejected", "ignored", "closed")

SCHEMA = """
CREATE TABLE IF NOT EXISTS opportunities (
    uid TEXT PRIMARY KEY,
    json TEXT NOT NULL,
    score INTEGER NOT NULL DEFAULT 0,
    reasons TEXT NOT NULL DEFAULT '[]',
    blockers TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'new',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT NOT NULL,
    ts TEXT NOT NULL,
    event TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS events_by_uid ON events (uid, id);
"""


@dataclass
class Record:
    opp: Opportunity
    score: int
    reasons: list[str]
    blockers: list[str]
    status: str
    first_seen: str
    last_seen: str
    note: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _record(row: sqlite3.Row) -> Record:
    return Record(
        opp=Opportunity.from_dict(json.loads(row["json"])),
        score=row["score"],
        reasons=json.loads(row["reasons"]),
        blockers=json.loads(row["blockers"]),
        status=row["status"],
        first_seen=row["first_seen"],
        last_seen=row["last_seen"],
        note=row["note"],
    )


class Store:
    """Thin wrapper around one SQLite file. Create with Store(path); close() when done."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path))
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def upsert(self, scored: list[tuple[Opportunity, "ScoreResult"]]) -> list[str]:
        """Insert or refresh offers. Returns the uids seen for the first time (they get a "new" event)."""
        now = _now()
        new_uids: list[str] = []
        with self._db:
            for opp, res in scored:
                uid = opp.uid
                payload = json.dumps(opp.to_dict(), ensure_ascii=False, default=str)
                reasons = json.dumps(list(res.reasons), ensure_ascii=False)
                blockers = json.dumps(list(res.blockers), ensure_ascii=False)
                exists = self._db.execute("SELECT 1 FROM opportunities WHERE uid = ?", (uid,)).fetchone()
                if exists is None:
                    self._db.execute(
                        "INSERT INTO opportunities (uid, json, score, reasons, blockers, status, first_seen, last_seen, note) "
                        "VALUES (?, ?, ?, ?, ?, 'new', ?, ?, '')",
                        (uid, payload, int(res.score), reasons, blockers, now, now),
                    )
                    self._log(uid, "new", opp.source, now)
                    new_uids.append(uid)
                else:
                    # Status and note are deliberately left alone: they belong to the user.
                    self._db.execute(
                        "UPDATE opportunities SET json = ?, score = ?, reasons = ?, blockers = ?, last_seen = ? WHERE uid = ?",
                        (payload, int(res.score), reasons, blockers, now, uid),
                    )
        return new_uids

    def get(self, uid: str) -> Record | None:
        row = self._db.execute("SELECT * FROM opportunities WHERE uid = ?", (uid,)).fetchone()
        return _record(row) if row else None

    def query(
        self,
        status: str | None = None,
        min_score: int | None = None,
        kinds=None,
        new_since: str | None = None,
        include_blocked: bool = False,
        limit: int | None = None,
    ) -> list[Record]:
        """Records sorted by score (highest first). Blocked offers are left out unless include_blocked."""
        where: list[str] = []
        args: list = []
        if status:
            where.append("status = ?")
            args.append(status)
        if min_score is not None:
            where.append("score >= ?")
            args.append(int(min_score))
        if new_since:
            where.append("first_seen >= ?")
            args.append(new_since)
        if not include_blocked:
            where.append("blockers = '[]'")
        sql = "SELECT * FROM opportunities"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY score DESC, first_seen DESC, uid"
        records = [_record(row) for row in self._db.execute(sql, args)]
        if kinds:
            wanted = set(kinds)
            records = [r for r in records if r.opp.kind in wanted]
        if limit is not None:
            records = records[:limit]
        return records

    def set_status(self, uid: str, status: str, note: str = "") -> None:
        """Set the user's status (logged as a "status" event). An empty note keeps the existing one."""
        if status not in STATUSES:
            raise ValueError(f"unknown status {status!r}; use one of: {', '.join(STATUSES)}")
        row = self._db.execute("SELECT status FROM opportunities WHERE uid = ?", (uid,)).fetchone()
        if row is None:
            raise KeyError(uid)
        now = _now()
        with self._db:
            self._db.execute("UPDATE opportunities SET status = ? WHERE uid = ?", (status, uid))
            if note:
                self._db.execute("UPDATE opportunities SET note = ? WHERE uid = ?", (note, uid))
            detail = f"{row['status']} -> {status}" + (f": {note}" if note else "")
            self._log(uid, "status", detail, now)

    def log(self, uid: str, event: str, detail: str = "") -> None:
        with self._db:
            self._log(uid, event, detail, _now())

    def events(self, uid: str) -> list[tuple[str, str, str]]:
        rows = self._db.execute("SELECT ts, event, detail FROM events WHERE uid = ? ORDER BY id", (uid,)).fetchall()
        return [(row["ts"], row["event"], row["detail"]) for row in rows]

    def _log(self, uid: str, event: str, detail: str, ts: str) -> None:
        self._db.execute("INSERT INTO events (uid, ts, event, detail) VALUES (?, ?, ?, ?)", (uid, ts, event, detail))


def open_store(cfg: dict) -> Store:
    return Store(Path(cfg["paths"]["data"]) / "oppilot.db")
