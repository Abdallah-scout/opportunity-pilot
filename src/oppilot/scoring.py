"""Score an opportunity against the candidate's search and profile, and list the hard blockers.

score(opp, cfg) returns a ScoreResult:
- score: 0..100, from keyword, kind, goal, location and entry-level points (see the *_POINTS constants).
  search.goal ("pfe", "internship", "masters" or "job") adds GOAL_POINTS when the offer's kind is that goal.
  It never changes which kinds are searched (search.kinds).
- reasons: short notes that explain the points.
- blockers: one short sentence per hard reason the offer does not fit: an excluded title word, a passed
  deadline, more experience than search.max_years_experience, nationality-only wording, a required language
  missing from profile.languages, a fee to apply, or a working time that the offer is tagged with but
  search.employment does not list. Any blocker caps the score at BLOCKED_CAP. An offer with no working-time
  tag is never blocked for its working time. Grade point average (profile.gpa) is not used.

The rules are table-driven: extend the regex tables near the top of this file. Matching ignores case and
respects word boundaries. Known limits: language requirements are read per clause, so "knowledge of Chinese
culture is required" is flagged; experience is read only from "N years of experience", "N+ years" and
"N ans d'expérience" forms.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from .models import Opportunity

BLOCKED_CAP = 20
MAX_SCORE = 100

# Points
KIND_POINTS = 20
GOAL_POINTS = 10              # search.goal: the offer's kind is the goal
GOALS = ("pfe", "internship", "masters", "job")
EMPLOYMENT_TYPES = ("full-time", "part-time")
TITLE_KEYWORD_POINTS = 15     # per include-keyword found in the title (strong)
TITLE_KEYWORD_CAP = 40
DESC_KEYWORD_POINTS = 4       # per include-keyword found only in the description (weak)
DESC_KEYWORD_CAP = 16
LOCATION_POINTS = 15
ENTRY_TITLE_POINTS = 15
ENTRY_DESC_POINTS = 5

# ---- Entry-level wording (boost) -------------------------------------------------------------
ENTRY_WORDS = r"interns?|internships?|stages?|pfe|graduates?|juniors?|entry|trainees?|students?|fresh"
ENTRY_RE = re.compile(rf"(?<!\w)(?:{ENTRY_WORDS})(?!\w)", re.I)
# A hit is ignored when one of these words comes right before it ("early stage", "data entry").
ENTRY_CANCEL = {
    "stage": ("early", "late", "mid", "pre", "post", "development", "growth", "the", "this", "that", "at", "a",
              "an", "on", "next", "current", "beta", "design", "pilot", "final", "each", "every"),
    "entry": ("data", "key", "point of"),
}
_ENTRY_CANCEL_RE = {
    word: re.compile(rf"(?<!\w)(?:{'|'.join(before)})[\s-]+$", re.I) for word, before in ENTRY_CANCEL.items()
}

# ---- Years of experience (blocker) -----------------------------------------------------------
# Group "n" is the number. The first pattern is "3+ years" but not "3+ years ago" or "3 years old".
EXPERIENCE_RES = [
    re.compile(r"(?<!\w)(?P<n>\d{1,2})\s*(?:\+|plus)\s*(?:years?|yrs?)\b"
               r"(?!\s+(?:ago|old|of\s+(?:age|history|operation|existence|activity)|in\s+business))", re.I),
    re.compile(r"(?<!\w)(?P<n>\d{1,2})\s*(?:years?|yrs?)\s+(?:of\s+)?(?:[\w-]+\s+){0,2}?exp[ée]rience", re.I),
    re.compile(r"(?<!\w)(?P<n>\d{1,2})\s*ans?\s+(?:d['’]\s*|de\s+)(?:[\w-]+\s+){0,2}?exp[ée]rience", re.I),
]
# "1-3 years of experience" asks for 1, so a range before the number uses its lower bound.
RANGE_BEFORE_RE = re.compile(r"(?P<lo>\d{1,2})\s*(?:-|–|to|à)\s*$", re.I)
# "Our team has 20 years of experience" describes the company, not the candidate. Such a match is skipped
# unless a requirement word appears close by ("We require 3 years of experience", "Over 3 years ... required").
COMPANY_CLAIM_RE = re.compile(r"(?<!\w)(?:our|we|we['’]ve|team|company|over|more\s+than|nearly|almost)(?!\w)", re.I)
REQUIREMENT_RE = re.compile(
    r"(?<!\w)(?:at\s+least|minimum|min\.?|requir\w*|must|need\w*|essential|mandatory|au\s+moins|exig\w*|"
    r"demand\w*|requis\w*)(?!\w)",
    re.I,
)

# ---- Nationality-only wording (blocker) ------------------------------------------------------
# Canonical name for each nationality word or country name. Used to compare with profile.nationality.
NATIONALITY_ALIASES = {
    "saudi": "saudi", "saudi arabia": "saudi", "saudi arabian": "saudi",
    "uae": "uae", "u.a.e.": "uae", "emirati": "uae", "emirates": "uae", "united arab emirates": "uae",
    "qatar": "qatar", "qatari": "qatar", "kuwait": "kuwait", "kuwaiti": "kuwait",
    "oman": "oman", "omani": "oman", "bahrain": "bahrain", "bahraini": "bahrain",
    "yemen": "yemen", "yemeni": "yemen", "jordan": "jordan", "jordanian": "jordan",
    "lebanon": "lebanon", "lebanese": "lebanon", "syria": "syria", "syrian": "syria",
    "iraq": "iraq", "iraqi": "iraq", "egypt": "egypt", "egyptian": "egypt",
    "morocco": "morocco", "moroccan": "morocco", "tunisia": "tunisia", "tunisian": "tunisia",
    "algeria": "algeria", "algerian": "algeria", "libya": "libya", "libyan": "libya",
    "mauritania": "mauritania", "mauritanian": "mauritania", "sudan": "sudan", "sudanese": "sudan",
    "turkey": "turkey", "turkish": "turkey", "india": "india", "indian": "india",
    "pakistan": "pakistan", "pakistani": "pakistan", "china": "china", "chinese": "china",
    "france": "france", "french": "france", "germany": "germany", "german": "germany",
    "uk": "uk", "united kingdom": "uk", "britain": "uk", "british": "uk",
    "us": "us", "u.s.": "us", "usa": "us", "u.s.a.": "us", "united states": "us", "american": "us",
    "canada": "canada", "canadian": "canada", "italy": "italy", "italian": "italy",
    "spain": "spain", "spanish": "spain", "russia": "russia", "russian": "russia",
    "japan": "japan", "japanese": "japan", "korea": "korea", "korean": "korea",
}
_NAT_TERMS = "|".join(re.escape(t) for t in sorted(NATIONALITY_ALIASES, key=len, reverse=True))
# Words after "<Nationality> National" that show a place name (e.g. "French National Centre for ...").
NON_NATIONAL_NEXT = (
    r"(?:institutes?|cent(?:re|er)s?|research|agency|agencies|hospitals?|universit(?:y|ies)|schools?|parks?|"
    r"museums?|librar(?:y|ies)|banks?|offices?|labs?|laborator(?:y|ies)|councils?|associations?|"
    r"organi[sz]ations?|ministry|ministries|services?|airlines?|airways|compan(?:y|ies)|foundations?|"
    r"observator(?:y|ies)|oil|railways?|society|academy|college|corporation|bureau|archives?|stadium|telecom|group)"
)
NATIONALITY_NAMED_RES = [
    re.compile(rf"(?<!\w)(?P<nat>{_NAT_TERMS})\s+(?:nationals\b|citizens?\b|"
               rf"citizenship\b(?!\s+(?:and|&|services?)\b)|national\b(?!\s+{NON_NATIONAL_NEXT}\b))"
               r"(?:\s+only\b)?", re.I),
    re.compile(rf"(?<!\w)(?:nationals?|citizens?)\s+of\s+(?P<nat>{_NAT_TERMS})(?!\w)(?:\s+only\b)?", re.I),
]
# Wording that names no country: it only clears when the offer's country is the candidate's nationality.
NATIONALITY_GENERIC_RE = re.compile(
    r"(?<!\w)(?:citizens?|nationals?)\s+only\b|(?<!\w)only\s+(?:citizens?|nationals?)\b|"
    r"(?<!\w)security\s+clearance\b",
    re.I,
)
# "no X", "without X", "non-X" in front of a match cancels it. "X is not required" / "X is waived" after it too.
NEG_BEFORE_RE = re.compile(
    r"(?:\bno\b|\bnot\b|\bnon\b|\bwithout\b|\bnor\b|\bnever\b|\bfree\s+of\b|\bregardless\s+of\b)[\s-]*"
    r"(?:[\w']+[\s-]+){0,2}$",
    re.I,
)
NEG_AFTER_RE = re.compile(
    r"[\s,:]*(?:is\s+|are\s+)?(?:not\s+(?:be\s+)?(?:required|needed|necessary|mandatory|applicable|charged)|"
    r"waived\b|free\b|none\b|covered\b|reimbursed\b)",
    re.I,
)

# ---- Required languages (blocker) ------------------------------------------------------------
LANGUAGE_NAMES = {
    "english": ("English", "anglais"),
    "french": ("French", "français", "francais"),
    "arabic": ("Arabic", "arabe"),
    "german": ("German", "allemand"),
    "spanish": ("Spanish", "espagnol"),
    "italian": ("Italian", "italien"),
    "chinese": ("Chinese", "Mandarin", "Cantonese", "chinois"),
    "japanese": ("Japanese", "japonais"),
    "korean": ("Korean", "coréen", "coreen"),
    "portuguese": ("Portuguese", "portugais"),
    "russian": ("Russian", "russe"),
    "dutch": ("Dutch", "néerlandais", "neerlandais"),
    "turkish": ("Turkish", "turc"),
    "hindi": ("Hindi",),
    "persian": ("Persian", "Farsi"),
}
LANGUAGE_CANON = {name.lower(): canon for canon, names in LANGUAGE_NAMES.items() for name in names}
LANGUAGE_RE = re.compile(
    rf"(?<!\w)({'|'.join(re.escape(n) for n in sorted(LANGUAGE_CANON, key=len, reverse=True))})(?!\w)", re.I
)
REQUIRED_WORDS = (r"required|requires?|mandatory|essential|must|needed|necessary|doit|doivent|"
                  r"exig[ée]e?s?|requis[e]?s?|obligatoire|indispensable|n[ée]cessaire")
PREFERRED_WORDS = (r"not\s+(?:required|mandatory|essential|needed)|plus|asset|bonus|preferred|preferably|desired|"
                   r"nice\s+to\s+have|advantage|appreciated|optional|welcome|souhait\w*|atout|appr[ée]ci\w*|"
                   r"valoris\w*|bienvenue|facultatif")
LANGUAGE_TOKEN_RE = re.compile(rf"(?P<req>\b(?:{REQUIRED_WORDS})\b)|(?P<pref>\b(?:{PREFERRED_WORDS})\b)", re.I)
LANGUAGE_SEP_RE = re.compile(r"^(?:\s|,|/|&|and|or|et|ou)*$", re.I)
TAIL_BREAK_RE = re.compile(r"[,/&]|\b(?:but|while|whereas|however)\b", re.I)
SENTENCE_SPLIT_RE = re.compile(r"[.;!?\n•|]+")

# ---- Fee to apply (blocker) ------------------------------------------------------------------
FEE_RES = [
    re.compile(r"(?<!\w)(?:registration|application|enrol(?:l)?ment|admin(?:istrative)?|processing|"
               r"participation|training)\s+fees?(?!\w)", re.I),
    re.compile(r"(?<!\w)pay(?:ment)?\s+(?:a\s+)?(?:fee\s+)?(?:to|in\s+order\s+to)\s+"
               r"(?:apply|applying|register|enrol|enroll|participate|join)(?!\w)", re.I),
    re.compile(r"(?<!\w)frais\s+(?:d['’]\s*|de\s+)(?:inscription|admission|candidature|dossier|formation|"
               r"participation)(?!\w)", re.I),
]


@dataclass
class ScoreResult:
    score: int
    reasons: list[str]
    blockers: list[str]


# ---- helpers ---------------------------------------------------------------------------------
def _today() -> date:
    return date.today()


def _term_re(term: str) -> re.Pattern:
    """Case-insensitive, whole-word match; spaces match any whitespace, a trailing "s" is allowed."""
    body = r"\s+".join(re.escape(part) for part in term.split())
    return re.compile(rf"(?<!\w){body}s?(?!\w)", re.I)


def _clean(text: str, limit: int = 140) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _negated(text: str, start: int, end: int) -> bool:
    return bool(NEG_BEFORE_RE.search(text[max(0, start - 40):start])) or bool(NEG_AFTER_RE.match(text, end, end + 60))


def _canon_nationality(name: str | None) -> str:
    return NATIONALITY_ALIASES.get(" ".join((name or "").lower().split()), " ".join((name or "").lower().split()))


def _keyword_hits(terms: list[str], text: str) -> list[str]:
    return [t for t in terms if _term_re(t).search(text)]


def _location_hits(opp: Opportunity, locations: list[str]) -> list[str]:
    hay = f"{opp.location or ''} {opp.country or ''}"
    hits: list[str] = []
    for loc in locations:
        loc = str(loc or "").strip()
        if not loc:
            continue
        if loc.lower() == "remote":
            if opp.remote is True or _term_re("remote").search(opp.location or ""):
                hits.append("Remote")
        elif _term_re(loc).search(hay):
            hits.append(loc)
    return hits


def _entry_hit(text: str) -> str | None:
    for m in ENTRY_RE.finditer(text):
        word = m.group(0).lower().rstrip("s")
        cancel = _ENTRY_CANCEL_RE.get(word)
        if cancel and cancel.search(text[: m.start()]):
            continue
        return m.group(0)
    return None


# ---- blockers --------------------------------------------------------------------------------
def _excluded_title_words(title: str, excludes: list[str]) -> list[str]:
    out = []
    for term in excludes:
        term = str(term or "").strip()
        m = _term_re(term).search(title) if term else None
        if m:
            out.append(f'Title has an excluded word: "{_clean(m.group(0))}".')
    return out


def _deadline_blockers(deadline: str | None, today: date) -> list[str]:
    if not deadline:
        return []
    try:
        due = date.fromisoformat(str(deadline)[:10])
    except ValueError:
        return []
    return [f"Deadline passed on {due.isoformat()}."] if due < today else []


def _is_company_claim(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 40): start]
    after = text[end: end + 30]
    return bool(COMPANY_CLAIM_RE.search(before)) and not REQUIREMENT_RE.search(f"{before} {after}")


def _years_asked(text: str) -> tuple[int, str] | None:
    """Largest years requirement in text as (years, quoted text). A range counts its lower bound."""
    best = None
    for rx in EXPERIENCE_RES:
        for m in rx.finditer(text):
            if _is_company_claim(text, m.start(), m.end()):
                continue
            n, start = int(m.group("n")), m.start()
            low = RANGE_BEFORE_RE.search(text[:start])
            if low:
                n, start = int(low.group("lo")), low.start()
            if best is None or n > best[0]:
                best = (n, text[start: m.end()])
    return best


def _experience_blockers(text: str, limit) -> list[str]:
    if limit is None:
        return []
    asked = _years_asked(text)
    if asked and asked[0] > int(limit):
        return [f'Asks for {asked[0]} years of experience: "{_clean(asked[1])}" (your limit is {int(limit)}).']
    return []


def _nationality_blockers(text: str, country: str, profile_nationality: str) -> list[str]:
    mine = _canon_nationality(profile_nationality)
    out: list[str] = []
    seen: set[str] = set()

    def add(m: re.Match) -> None:
        quote = _clean(m.group(0))
        if quote.lower() not in seen:
            seen.add(quote.lower())
            out.append(f'Nationality restriction: "{quote}".')

    for rx in NATIONALITY_NAMED_RES:
        for m in rx.finditer(text):
            if _negated(text, m.start(), m.end()):
                continue
            if mine and _canon_nationality(m.group("nat")) == mine:
                continue
            add(m)
    for m in NATIONALITY_GENERIC_RE.finditer(text):
        if _negated(text, m.start(), m.end()):
            continue
        if mine and _canon_nationality(country) == mine:
            continue
        add(m)
    return out


def _profile_languages(profile: dict) -> set[str]:
    langs = profile.get("languages") or {}
    keys = langs.keys() if isinstance(langs, dict) else langs
    found: set[str] = set()
    for key in keys:
        for m in LANGUAGE_RE.finditer(str(key)):
            found.add(LANGUAGE_CANON[m.group(1).lower()])
    return found


def _language_groups(sentence: str, mentions: list[re.Match]) -> list[list[re.Match]]:
    """Consecutive language mentions joined only by separators ("English, French and Chinese") form one group."""
    groups: list[list[re.Match]] = []
    for m in mentions:
        if groups and LANGUAGE_SEP_RE.match(sentence[groups[-1][-1].end():m.start()]):
            groups[-1].append(m)
        else:
            groups.append([m])
    return groups


def _group_required(sentence: str, mentions: list[re.Match], group: list[re.Match]) -> bool:
    """A group is required when the first requirement word after it (same clause) is not a preference.
    If nothing follows, the last requirement word just before it decides ("Languages required: English")."""
    first, last = group[0], group[-1]
    next_start = next((m.start() for m in mentions if m.start() >= last.end()), len(sentence))
    tail = sentence[last.end(): min(next_start, last.end() + 60)]
    brk = TAIL_BREAK_RE.search(tail)
    if brk:
        tail = tail[: brk.start()]
    token = LANGUAGE_TOKEN_RE.search(tail)
    if token:
        return token.group("req") is not None
    prev_end = max((m.end() for m in mentions if m.end() <= first.start()), default=0)
    head = sentence[max(prev_end, first.start() - 25): first.start()]
    tokens = list(LANGUAGE_TOKEN_RE.finditer(head))
    return bool(tokens) and tokens[-1].group("req") is not None


def _language_blockers(text: str, have: set[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for sentence in SENTENCE_SPLIT_RE.split(text):
        mentions = list(LANGUAGE_RE.finditer(sentence))
        for group in _language_groups(sentence, mentions):
            if not _group_required(sentence, mentions, group):
                continue
            for m in group:
                lang = LANGUAGE_CANON[m.group(1).lower()]
                if lang in have or lang in seen:
                    continue
                seen.add(lang)
                out.append(f'Requires {lang.capitalize()} but it is not in your profile: "{_clean(sentence)}".')
    return out


def _fee_blockers(text: str, has_fee_note: bool) -> list[str]:
    if has_fee_note:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for rx in FEE_RES:
        for m in rx.finditer(text):
            if _negated(text, m.start(), m.end()):
                continue
            quote = _clean(m.group(0))
            if quote.lower() not in seen:
                seen.add(quote.lower())
                out.append(f'Asks you to pay: "{quote}".')
    return out


def _goal(search: dict) -> str:
    """search.goal when it is one of GOALS, else "" (no goal boost)."""
    goal = str(search.get("goal") or "").strip().lower()
    return goal if goal in GOALS else ""


_EMPLOYMENT_KEYS = {"fulltime": "full-time", "parttime": "part-time"}


def _employment_wanted(search: dict) -> list[str]:
    """search.employment as canonical names. [] (the default) means any working time."""
    raw = search.get("employment") or []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    wanted: list[str] = []
    for value in raw:
        name = _EMPLOYMENT_KEYS.get(re.sub(r"[\s_-]+", "", str(value or "").lower()), "")
        if name and name not in wanted:
            wanted.append(name)
    return wanted


def _employment_blockers(opp: Opportunity, wanted: list[str]) -> list[str]:
    """Blocks an offer tagged only with the working time the user did not ask for. Nothing is blocked when the
    user accepts both types or any type, and an offer with no full-time or part-time tag is never blocked."""
    if len(wanted) != 1:
        return []
    tags = {str(t).strip().lower() for t in opp.tags or []}
    offered = [t for t in EMPLOYMENT_TYPES if t in tags]
    if not offered or wanted[0] in offered:
        return []
    return [f"Offer is {offered[0]}, you asked for {wanted[0]}"]


def _blockers(opp: Opportunity, cfg: dict, search: dict, profile: dict, keywords: dict, text: str) -> list[str]:
    out: list[str] = []
    out += _excluded_title_words(opp.title or "", keywords.get("exclude") or [])
    out += _deadline_blockers(opp.deadline, _today())
    out += _experience_blockers(text, search.get("max_years_experience"))
    out += _nationality_blockers(text, opp.country or "", profile.get("nationality") or "")
    out += _language_blockers(text, _profile_languages(profile))
    source_cfg = (cfg.get("sources") or {}).get(opp.source) or {}
    out += _fee_blockers(text, bool(source_cfg.get("fee_note")))
    out += _employment_blockers(opp, _employment_wanted(search))
    return out


# ---- public API ------------------------------------------------------------------------------
def score(opp: Opportunity, cfg: dict) -> ScoreResult:
    """Score one offer from 0 to 100. Missing fields count as empty; blocked offers are capped at BLOCKED_CAP."""
    search = cfg.get("search") or {}
    profile = cfg.get("profile") or {}
    keywords = search.get("keywords") or {}
    title = opp.title or ""
    desc = opp.description or ""
    text = f"{title}\n{desc}"
    reasons: list[str] = []
    points = 0

    include = [str(t).strip() for t in keywords.get("include") or [] if str(t or "").strip()]
    in_title = _keyword_hits(include, title)
    if in_title:
        points += min(len(in_title) * TITLE_KEYWORD_POINTS, TITLE_KEYWORD_CAP)
        reasons.append("Title keywords: " + ", ".join(in_title))
    in_desc = _keyword_hits(include, desc)
    if in_desc:
        points += min(len(in_desc) * DESC_KEYWORD_POINTS, DESC_KEYWORD_CAP)
        reasons.append("Description keywords: " + ", ".join(in_desc))

    if opp.kind and opp.kind in (search.get("kinds") or []):
        points += KIND_POINTS
        reasons.append(f"Kind: {opp.kind}")

    goal = _goal(search)
    if goal and opp.kind == goal:
        points += GOAL_POINTS
        reasons.append(f"Goal: {goal}")

    hits = _location_hits(opp, search.get("locations") or [])
    if hits:
        points += LOCATION_POINTS
        reasons.append("Location: " + ", ".join(hits))

    word = _entry_hit(title)
    if word:
        points += ENTRY_TITLE_POINTS
        reasons.append(f'Entry-level wording in title: "{word}"')
    else:
        word = _entry_hit(desc)
        if word:
            points += ENTRY_DESC_POINTS
            reasons.append(f'Entry-level wording: "{word}"')

    blockers = _blockers(opp, cfg, search, profile, keywords, text)
    total = min(points, MAX_SCORE)
    if blockers:
        total = min(total, BLOCKED_CAP)
    return ScoreResult(score=max(0, total), reasons=reasons, blockers=blockers)
