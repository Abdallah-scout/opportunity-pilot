"""Tests for drafting.py and gmail.py message building. No network: the Ollama HTTP call is replaced by a fake."""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from oppilot import config, drafting, gmail
from oppilot.models import Opportunity

PROFILE = {
    "name": "Jane Doe",
    "email": "jane@example.com",
    "phone": "+000 00 000 000",
    "school": "Example University",
    "degree": "MSc Computer Science",
    "graduation": "Jul 2027",
    "skills": ["Python", "SQL", "Docker", "Rust"],
    "summary": "I enjoy turning messy data into clear tools, and I have built small Python projects for school.",
    "availability": "from March 2027",
    "github": "github.com/jane-doe",
    "linkedin": "linkedin.com/in/jane-doe",
}


def make_cfg(root: Path, drafting_over: dict | None = None, profile_over: dict | None = None) -> dict:
    data = {"profile": {**PROFILE, **(profile_over or {})}, "drafting": drafting_over or {}}
    return config.load(path=str(root), data=data)


def make_opp(**over) -> Opportunity:
    base = dict(
        source="demo", source_id="42", title="Data Engineering Capstone Project", org="Example Labs",
        url="https://jobs.example.org/offers/42", kind="pfe", location="Remote",
        description="We build data pipelines with Python and SQL for our analytics team.",
        apply_email="hiring@example.org", tags=["capstone"],
    )
    base.update(over)
    return Opportunity(**base)


def rec_for(opp: Opportunity, status: str = "new"):
    return SimpleNamespace(opp=opp, status=status, uid=opp.uid, score=80, blockers=[])


def words(text: str) -> int:
    return len(text.split())


DASH_CHARS = re.compile(r"[‒-―−]|--|(?:^|\s)-(?=\s|$)", re.M)


# ---- template method ------------------------------------------------------

def test_english_template_subject_recipient_and_length(tmp_path):
    cfg = make_cfg(tmp_path)
    d = drafting.build_draft(rec_for(make_opp()), cfg)
    assert d.method == "template"
    assert d.subject == "Application: Data Engineering Capstone Project"
    assert d.to == "hiring@example.org"
    assert "Dear Example Labs team," in d.body
    assert "Python and SQL" in d.body          # profile skills that appear in the offer
    assert "Rust" not in d.body and "Docker" not in d.body
    assert "$" not in d.body and "[" not in d.body
    assert d.warnings == []
    assert 120 <= words(d.body) <= 180, words(d.body)


def test_french_template(tmp_path):
    cfg = make_cfg(tmp_path, {"language": "fr"})
    d = drafting.build_draft(rec_for(make_opp()), cfg)
    assert d.subject == "Candidature : Data Engineering Capstone Project"
    assert "Bonjour l'équipe Example Labs," in d.body
    assert "Cordialement," in d.body
    assert DASH_CHARS.search(d.body) is None
    assert 120 <= words(d.body) <= 180, words(d.body)


def test_no_dashes_even_when_title_and_org_have_them(tmp_path):
    cfg = make_cfg(tmp_path)
    opp = make_opp(title="Data Engineering – Capstone (Remote - EU)", org="Example - Labs")
    d = drafting.build_draft(rec_for(opp), cfg)
    assert DASH_CHARS.search(d.subject) is None
    assert DASH_CHARS.search(d.body) is None
    assert "Example: Labs" in d.body
    assert d.warnings == []


def test_missing_profile_data_leaves_whole_lines_out(tmp_path):
    cfg = make_cfg(tmp_path, profile_over={"summary": "", "availability": "", "phone": "", "linkedin": "", "github": "", "skills": []})
    d = drafting.build_draft(rec_for(make_opp()), cfg)
    assert "such as" not in d.body
    assert "availability" not in d.body
    assert "Phone" not in d.body and "LinkedIn" not in d.body and "GitHub" not in d.body
    assert "$" not in d.body
    assert "  " not in d.body and " ." not in d.body
    assert d.body.startswith("Dear Example Labs team,")


def test_skills_match_is_case_insensitive_and_whole_word(tmp_path):
    cfg = make_cfg(tmp_path, profile_over={"skills": ["docker", "Java", "SQL"]})
    opp = make_opp(description="We run containers with Docker. Experience with sql helps.")
    d = drafting.build_draft(rec_for(opp), cfg)
    assert "docker and SQL" in d.body
    assert "Java" not in d.body


def test_cv_is_attached_only_when_the_file_exists(tmp_path):
    cfg = make_cfg(tmp_path)
    d = drafting.build_draft(rec_for(make_opp()), cfg)
    assert d.attachments == []
    assert "attached" not in d.body
    cv = Path(cfg["profile"]["cv_path"])
    cv.parent.mkdir(parents=True, exist_ok=True)
    cv.write_bytes(b"%PDF-1.4 test")
    d = drafting.build_draft(rec_for(make_opp()), cfg)
    assert [Path(p).resolve() for p in d.attachments] == [cv.resolve()]
    assert "I have attached my CV." in d.body


def test_to_is_only_the_address_on_the_offer(tmp_path):
    cfg = make_cfg(tmp_path)
    assert drafting.build_draft(rec_for(make_opp(apply_email=None)), cfg).to is None
    d = drafting.build_draft(rec_for(make_opp(apply_email="not-an-email")), cfg)
    assert d.to is None
    assert any("not a valid address" in w for w in d.warnings)


def test_missing_name_is_warned(tmp_path):
    cfg = make_cfg(tmp_path, profile_over={"name": ""})
    d = drafting.build_draft(rec_for(make_opp()), cfg)
    assert any("profile.name is empty" in w for w in d.warnings)
    assert "Jane Doe" not in d.body


def test_blocked_offer_gets_a_warning(tmp_path):
    cfg = make_cfg(tmp_path)
    rec = SimpleNamespace(opp=make_opp(), status="new", uid="demo:42", score=95, blockers=["needs 5 years"])
    d = drafting.build_draft(rec, cfg)
    assert any("has blockers" in w and "needs 5 years" in w for w in d.warnings)


def test_custom_template_file(tmp_path):
    tpl = tmp_path / "my.txt"
    tpl.write_text("Hello $org.\n\n$title\n\nSee $missing here.\n", encoding="utf-8")
    cfg = make_cfg(tmp_path, {"template": str(tpl)})
    d = drafting.build_draft(rec_for(make_opp()), cfg)
    assert d.body == "Hello Example Labs.\n\nData Engineering Capstone Project"


def test_missing_custom_template_is_an_error(tmp_path):
    cfg = make_cfg(tmp_path, {"template": str(tmp_path / "nope.txt")})
    with pytest.raises(drafting.DraftError):
        drafting.build_draft(rec_for(make_opp()), cfg)


# ---- validation -----------------------------------------------------------

GOOD = "Dear Example Labs team,\n\nI would like to help with this data pipeline project."


@pytest.mark.parametrize("body", [
    "Dear Example Labs team, I want the role – really.",
    "Dear Example Labs team — hello there.",
    "Dear Example Labs team, - I am interested.",
    "Dear Example Labs team,\n- first point",
    "Dear Example Labs team, I am $name.",
    "Dear Example Labs team, [Your Name]",
    "Dear Example Labs team, {company} is great.",
    "Dear Example Labs team " + "word " * 300,
    "Dear someone else, hello there.",
    "   ",
])
def test_validate_flags_bad_bodies(tmp_path, body):
    cfg = make_cfg(tmp_path)
    d = drafting.Draft("demo:1", "hiring@example.org", "Application: X", body, [], "template", [])
    assert drafting.validate(d, cfg, org="Example Labs") != []


def test_validate_accepts_good_body_and_checks_address(tmp_path):
    cfg = make_cfg(tmp_path)
    good = drafting.Draft("demo:1", "hiring@example.org", "Application: X", GOOD, [], "template", [])
    assert drafting.validate(good, cfg, org="Example Labs") == []
    bad_to = drafting.Draft("demo:1", "hiring at example", "Application: X", GOOD, [], "template", [])
    assert drafting.validate(bad_to, cfg, org="Example Labs") != []
    no_to = drafting.Draft("demo:1", None, "Application: X", GOOD, [], "template", [])
    assert drafting.validate(no_to, cfg, org="Example Labs") == []


def test_dashes_allowed_when_no_dashes_is_off(tmp_path):
    cfg = make_cfg(tmp_path, {"no_dashes": False})
    d = drafting.Draft("demo:1", None, "Application: X", GOOD + " — yes", [], "template", [])
    assert drafting.validate(d, cfg, org="Example Labs") == []


# ---- ollama method (HTTP replaced by a fake) --------------------------------

class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def fake_ollama(monkeypatch, text: str) -> list[dict]:
    calls: list[dict] = []

    class Session:
        trust_env = True

        def post(self, url, json=None, timeout=None):
            calls.append({"url": url, "json": json, "timeout": timeout, "trust_env": self.trust_env})
            return FakeResponse({"response": text})

    monkeypatch.setattr(drafting.requests, "Session", Session)
    return calls


def ollama_cfg(tmp_path, **over):
    return make_cfg(tmp_path, {"method": "ollama", **over})


def test_ollama_success_sends_only_profile_facts_and_offer(tmp_path, monkeypatch):
    calls = fake_ollama(monkeypatch, GOOD)
    d = drafting.build_draft(rec_for(make_opp()), ollama_cfg(tmp_path))
    assert d.method == "ollama"
    assert d.body == GOOD
    assert d.to == "hiring@example.org"
    assert len(calls) == 1
    call = calls[0]
    assert call["url"] == "http://localhost:11434/api/generate"
    assert call["json"]["stream"] is False
    assert call["trust_env"] is False
    prompt = call["json"]["prompt"]
    assert "Name: Jane Doe" in prompt
    assert "Data Engineering Capstone Project" in prompt
    assert "hypothesis" in prompt
    assert "Do not use any dash character" in prompt
    assert "jane@example.com" not in prompt      # contact details are not sent to the model
    assert "+000 00 000 000" not in prompt


def test_ollama_output_with_dash_falls_back_to_template(tmp_path, monkeypatch):
    fake_ollama(monkeypatch, GOOD + " – great")
    d = drafting.build_draft(rec_for(make_opp()), ollama_cfg(tmp_path))
    assert d.method == "template"
    assert any("ollama draft not used" in w for w in d.warnings)
    assert "Dear Example Labs team," in d.body


def test_ollama_unreachable_falls_back_to_template(tmp_path, monkeypatch):
    class Broken:
        trust_env = True

        def post(self, *a, **k):
            raise requests.ConnectionError("connection refused")

    monkeypatch.setattr(drafting.requests, "Session", Broken)
    d = drafting.build_draft(rec_for(make_opp()), ollama_cfg(tmp_path))
    assert d.method == "template"
    assert any("Ollama is not running" in w for w in d.warnings)


def test_ollama_remote_address_is_refused_before_any_request(tmp_path, monkeypatch):
    class MustNotBeCreated:
        def __init__(self):
            raise AssertionError("no request may be made to a remote Ollama address")

    monkeypatch.setattr(drafting.requests, "Session", MustNotBeCreated)
    cfg = ollama_cfg(tmp_path, ollama_url="http://ollama.example.org:11434")
    d = drafting.build_draft(rec_for(make_opp()), cfg)
    assert d.method == "template"
    assert any("must point to this computer" in w for w in d.warnings)


def test_ollama_empty_answer_falls_back(tmp_path, monkeypatch):
    fake_ollama(monkeypatch, "   ")
    d = drafting.build_draft(rec_for(make_opp()), ollama_cfg(tmp_path))
    assert d.method == "template"


# ---- files, Gmail message, draft_new ----------------------------------------

def test_render_layout_and_file_name(tmp_path):
    cfg = make_cfg(tmp_path)
    d = drafting.build_draft(rec_for(make_opp()), cfg)
    text = drafting.render(d)
    assert text.startswith("To: hiring@example.org\nSubject: Application: Data Engineering Capstone Project\nAttachments: \n\nDear Example Labs team,")
    assert drafting.draft_path(cfg, "demo:42") == tmp_path / "output" / "drafts" / "demo_42.txt"


def test_gmail_message_is_plain_text_with_pdf(tmp_path):
    cfg = make_cfg(tmp_path)
    cv = Path(cfg["profile"]["cv_path"])
    cv.parent.mkdir(parents=True, exist_ok=True)
    cv.write_bytes(b"%PDF-1.4 test")
    d = drafting.build_draft(rec_for(make_opp()), cfg)
    msg = gmail.build_message(d)
    assert msg["To"] == "hiring@example.org"
    assert msg["Subject"] == "Application: Data Engineering Capstone Project"
    assert "Example Labs" in msg.get_body(preferencelist=("plain",)).get_content()
    attachments = list(msg.iter_attachments())
    assert len(attachments) == 1
    assert attachments[0].get_content_type() == "application/pdf"
    assert attachments[0].get_filename() == "cv.pdf"
    assert gmail.raw_message(d)  # base64 text, ready for users.drafts.create


def test_gmail_never_sends(tmp_path):
    src = Path(gmail.__file__).read_text(encoding="utf-8") + Path(drafting.__file__).read_text(encoding="utf-8")
    assert re.search(r"\.send\(|send_message|messages\(\)\.send|sendMail", src) is None


def test_draft_new_writes_files_and_marks_drafted(tmp_path):
    store_mod = pytest.importorskip("oppilot.store")
    scoring = pytest.importorskip("oppilot.scoring")
    store = store_mod.Store(tmp_path / "oppilot.db")
    good = make_opp(source_id="a", apply_email="a@example.org")
    no_mail = make_opp(source_id="b", apply_email=None)
    low = make_opp(source_id="c")
    blocked = make_opp(source_id="d")
    store.upsert([
        (good, scoring.ScoreResult(score=90, reasons=[], blockers=[])),
        (no_mail, scoring.ScoreResult(score=85, reasons=[], blockers=[])),
        (low, scoring.ScoreResult(score=10, reasons=[], blockers=[])),
        (blocked, scoring.ScoreResult(score=95, reasons=[], blockers=["senior role"])),
    ])
    cfg = make_cfg(tmp_path, {"min_score": 70, "top": 10})
    assert drafting.draft_new(cfg, store) == 2
    assert store.get(good.uid).status == "drafted"
    assert store.get(no_mail.uid).status == "drafted"
    assert store.get(low.uid).status == "new"
    assert store.get(blocked.uid).status == "new"
    assert (tmp_path / "output" / "drafts" / "demo_a.txt").is_file()
    assert not (tmp_path / "output" / "drafts" / "demo_c.txt").exists()
