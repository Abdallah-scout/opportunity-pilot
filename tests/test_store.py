"""Tests for oppilot.store: upsert rules, status protection, queries, events and timestamps."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from oppilot import store as store_mod
from oppilot.scoring import ScoreResult
from oppilot.store import STATUSES, Store, open_store


@pytest.fixture
def clock(monkeypatch):
    """Make store timestamps deterministic: each call returns the next minute of 2026-12-08 UTC."""
    ticks = iter(f"2026-12-08T10:{m:02d}:00+00:00" for m in range(0, 60))
    monkeypatch.setattr(store_mod, "_now", lambda: next(ticks))


def _res(score: int = 50, blockers: list[str] | None = None, reasons: list[str] | None = None) -> ScoreResult:
    return ScoreResult(score=score, reasons=reasons or ["Kind: internship"], blockers=blockers or [])


def test_statuses_are_the_contract_list():
    assert STATUSES == ("new", "shortlisted", "drafted", "applied", "interview", "offer", "rejected", "ignored", "closed")


def test_upsert_reports_new_uids_only_once(store, make_opp, clock):
    a = make_opp(source="s", source_id="a")
    b = make_opp(source="s", source_id="b")
    assert sorted(store.upsert([(a, _res(60)), (b, _res(30))])) == ["s:a", "s:b"]
    assert store.upsert([(a, _res(61))]) == []


def test_upsert_creates_a_new_record_with_status_new(store, make_opp, clock):
    opp = make_opp(source="s", source_id="1", title="Data Internship")
    store.upsert([(opp, _res(70, reasons=["Kind: internship"]))])
    rec = store.get("s:1")
    assert rec is not None
    assert rec.status == "new"
    assert rec.score == 70
    assert rec.reasons == ["Kind: internship"]
    assert rec.blockers == []
    assert rec.note == ""
    assert rec.opp == opp


def test_get_unknown_uid_returns_none(store):
    assert store.get("nope:1") is None


def test_upsert_refreshes_data_score_and_last_seen_but_keeps_first_seen(store, make_opp, clock):
    first = make_opp(source="s", source_id="1", title="Data Internship")
    store.upsert([(first, _res(40))])
    before = store.get("s:1")
    updated = make_opp(source="s", source_id="1", title="Data Internship (2027)", description="new text")
    store.upsert([(updated, _res(75, reasons=["Kind: pfe"]))])
    after = store.get("s:1")
    assert after.opp.title == "Data Internship (2027)"
    assert after.opp.description == "new text"
    assert after.score == 75
    assert after.reasons == ["Kind: pfe"]
    assert after.first_seen == before.first_seen
    assert after.last_seen > before.last_seen


def test_upsert_never_overwrites_a_status_the_user_set(store, make_opp, clock):
    opp = make_opp(source="s", source_id="1")
    store.upsert([(opp, _res(50))])
    store.set_status("s:1", "applied", note="sent CV")
    store.upsert([(opp, _res(90, blockers=["Deadline passed on 2020-01-01."]))])
    rec = store.get("s:1")
    assert rec.status == "applied"
    assert rec.note == "sent CV"
    assert rec.score == 90  # the store keeps the score it is given; capping is the scoring module's job
    assert rec.blockers == ["Deadline passed on 2020-01-01."]


@pytest.mark.parametrize("status", [s for s in STATUSES if s != "new"])
def test_every_user_status_survives_a_second_search(store, make_opp, clock, status):
    opp = make_opp(source="s", source_id="1")
    store.upsert([(opp, _res(50))])
    store.set_status("s:1", status)
    store.upsert([(opp, _res(50))])
    assert store.get("s:1").status == status


def test_set_status_rejects_unknown_status_and_unknown_uid(store, make_opp, clock):
    store.upsert([(make_opp(source="s", source_id="1"), _res())])
    with pytest.raises(ValueError):
        store.set_status("s:1", "maybe")
    with pytest.raises(KeyError):
        store.set_status("s:404", "applied")


def test_set_status_keeps_the_existing_note_when_no_note_is_given(store, make_opp, clock):
    store.upsert([(make_opp(source="s", source_id="1"), _res())])
    store.set_status("s:1", "shortlisted", note="good team")
    store.set_status("s:1", "applied")
    rec = store.get("s:1")
    assert rec.status == "applied"
    assert rec.note == "good team"


def test_query_sorts_by_score_and_filters_by_status_min_score_kinds_and_limit(store, make_opp, clock):
    rows = [
        (make_opp(source="s", source_id="1", kind="internship"), _res(30)),
        (make_opp(source="s", source_id="2", kind="pfe"), _res(90)),
        (make_opp(source="s", source_id="3", kind="job"), _res(60)),
        (make_opp(source="s", source_id="4", kind="pfe"), _res(10)),
    ]
    store.upsert(rows)
    store.set_status("s:3", "applied")
    assert [r.opp.source_id for r in store.query()] == ["2", "3", "1", "4"]
    assert [r.opp.source_id for r in store.query(min_score=30)] == ["2", "3", "1"]
    assert [r.opp.source_id for r in store.query(status="applied")] == ["3"]
    assert [r.opp.source_id for r in store.query(kinds=["pfe"])] == ["2", "4"]
    assert [r.opp.source_id for r in store.query(limit=2)] == ["2", "3"]


def test_query_hides_blocked_offers_unless_asked(store, make_opp, clock):
    store.upsert([
        (make_opp(source="s", source_id="ok"), _res(50)),
        (make_opp(source="s", source_id="bad"), _res(20, blockers=["Deadline passed on 2020-01-01."])),
    ])
    assert [r.opp.source_id for r in store.query()] == ["ok"]
    both = store.query(include_blocked=True)
    assert [r.opp.source_id for r in both] == ["ok", "bad"]
    assert both[1].blockers == ["Deadline passed on 2020-01-01."]


def test_query_new_since_uses_first_seen(store, make_opp, monkeypatch):
    times = iter(["2026-12-01T09:00:00+00:00", "2026-12-08T09:00:00+00:00"])
    monkeypatch.setattr(store_mod, "_now", lambda: next(times))
    store.upsert([(make_opp(source="s", source_id="old"), _res())])
    store.upsert([(make_opp(source="s", source_id="recent"), _res())])
    got = store.query(new_since="2026-12-07T00:00:00+00:00")
    assert [r.opp.source_id for r in got] == ["recent"]


def test_events_record_new_offers_and_status_changes_in_order(store, make_opp, clock):
    opp = make_opp(source="s", source_id="1")
    store.upsert([(opp, _res())])
    store.set_status("s:1", "applied", note="sent")
    store.log("s:1", "email", "draft created")
    events = store.events("s:1")
    assert [e[1] for e in events] == ["new", "status", "email"]
    assert events[1][2] == "new -> applied: sent"
    assert events[2][2] == "draft created"
    assert all(len(e) == 3 for e in events)


def test_events_are_empty_for_unknown_uid(store):
    assert store.events("nope:1") == []


def test_timestamps_are_iso_utc(store, make_opp):
    store.upsert([(make_opp(source="s", source_id="1"), _res())])
    rec = store.get("s:1")
    parsed = datetime.fromisoformat(rec.first_seen)
    assert parsed.tzinfo is not None
    assert parsed.utcoffset().total_seconds() == 0
    assert rec.last_seen >= rec.first_seen


def test_data_survives_reopening_the_file(tmp_path, make_opp, clock):
    path = tmp_path / "db" / "oppilot.db"
    first = Store(path)
    first.upsert([(make_opp(source="s", source_id="1", title="Accents: français é"), _res(55))])
    first.set_status("s:1", "interview")
    first.close()
    second = Store(path)
    rec = second.get("s:1")
    second.close()
    assert rec.opp.title == "Accents: français é"
    assert rec.status == "interview"
    assert rec.score == 55


def test_store_creates_missing_parent_folders(tmp_path):
    st = Store(tmp_path / "a" / "b" / "x.db")
    st.close()
    assert (tmp_path / "a" / "b" / "x.db").exists()


def test_open_store_uses_the_data_folder_from_config(cfg):
    st = open_store(cfg)
    try:
        assert st.path.name == "oppilot.db"
        assert st.path.parent == Path(cfg["paths"]["data"])
        assert st.path.exists()
    finally:
        st.close()


def test_upsert_with_odd_extra_data_does_not_fail(store, make_opp, clock):
    opp = make_opp(source="s", source_id="1", extra={"when": object()})
    assert store.upsert([(opp, _res())]) == ["s:1"]
