"""Tests for oppilot.scoring: points, every blocker rule, and the false-positive checks for each rule.

Defaults from conftest: profile nationality Moroccan, languages English and French, search kinds internship and pfe,
include keywords data and python, exclude senior/manager/lead/head of, locations Morocco and Remote, max 1 year.
A default make_opp() is a Rabat data internship and scores 65 (title keyword 15, kind 20, location 15, entry 15),
plus 10 for the default goal "internship" (GOAL_POINTS), so 75 with the config defaults.
"""
from __future__ import annotations

import datetime as dt

import pytest

from oppilot import scoring
from oppilot.scoring import BLOCKED_CAP, GOAL_POINTS, score

TODAY = dt.date(2026, 12, 8)


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr(scoring, "_today", lambda: TODAY)
    return TODAY


def blockers_of(make_opp, cfg, **fields) -> list[str]:
    return score(make_opp(**fields), cfg).blockers


def reasons_of(make_opp, cfg, **fields) -> list[str]:
    return score(make_opp(**fields), cfg).reasons


# ---- points -----------------------------------------------------------------------------------------
def test_default_offer_scores_the_sum_of_its_points(make_opp, cfg):
    res = score(make_opp(), cfg)
    assert res.score == 65 + GOAL_POINTS  # the default goal is internship, which this offer is
    assert res.blockers == []
    assert res.reasons == [
        "Title keywords: data",
        "Kind: internship",
        "Goal: internship",
        "Location: Morocco",
        'Entry-level wording in title: "Internship"',
    ]


def test_title_keyword_scores_more_than_description_keyword(make_opp, cfg):
    in_title = score(make_opp(title="Data Internship", description=""), cfg).score
    in_desc = score(make_opp(title="Internship", description="We work with data."), cfg).score
    assert in_title - in_desc == 15 - 4


def test_keyword_must_be_a_whole_word(make_opp, cfg):
    assert not any("keywords" in r for r in reasons_of(make_opp, cfg, title="Database Internship"))


def test_keyword_matches_case_insensitively_and_across_spaces(make_opp, cfg):
    assert "Title keywords: python" in reasons_of(make_opp, cfg, title="PYTHON Internship")


def test_title_keyword_points_are_capped(make_cfg, make_opp):
    cfg = make_cfg({"search": {"goal": "internship", "keywords": {"include": ["data", "python", "sql", "ml", "ai"]}}})
    res = score(make_opp(title="Data Python AI ML SQL Internship"), cfg)
    assert "Title keywords: data, python, sql, ml, ai" in res.reasons
    assert res.score == 40 + 20 + GOAL_POINTS + 15 + 15  # keyword cap 40, kind, goal, location, entry


def test_no_keywords_configured_means_no_keyword_points(make_cfg, make_opp):
    cfg = make_cfg({"search": {"keywords": {"include": []}}})
    assert not any("keywords" in r for r in score(make_opp(), cfg).reasons)


def test_kind_in_search_kinds_adds_points(make_opp, cfg):
    yes = score(make_opp(kind="pfe"), cfg).score
    no = score(make_opp(kind="masters"), cfg).score
    assert yes - no == 20
    assert "Kind: pfe" in score(make_opp(kind="pfe"), cfg).reasons


def test_location_matches_the_country_name(make_opp, make_cfg):
    cfg = make_cfg({"search": {"locations": ["Morocco"]}})
    assert "Location: Morocco" in reasons_of(make_opp, cfg, location="Casablanca, Morocco", country="")
    assert "Location: Morocco" in reasons_of(make_opp, cfg, location="", country="Morocco")


def test_location_does_not_match_inside_another_word(make_opp, make_cfg):
    """False-positive check: "Oman" is inside "Romania"."""
    cfg = make_cfg({"search": {"locations": ["Oman"]}})
    res = score(make_opp(location="Bucharest, Romania", country="Romania", title="Data Internship"), cfg)
    assert not any(r.startswith("Location") for r in res.reasons)


def test_remote_location_matches_remote_flag(make_opp, make_cfg):
    cfg = make_cfg({"search": {"locations": ["Remote"]}})
    assert "Location: Remote" in reasons_of(make_opp, cfg, location="Paris", remote=True)


def test_remote_location_matches_the_word_remote_in_location_text(make_opp, make_cfg):
    cfg = make_cfg({"search": {"locations": ["Remote"]}})
    assert "Location: Remote" in reasons_of(make_opp, cfg, location="Remote, France", remote=None)


def test_non_remote_offer_does_not_match_remote(make_opp, make_cfg):
    cfg = make_cfg({"search": {"locations": ["Remote"]}})
    assert not any(r.startswith("Location") for r in reasons_of(make_opp, cfg, location="Paris", remote=False))


def test_entry_level_title_scores_more_than_description_only(make_opp, cfg):
    base = score(make_opp(title="Data Analyst", description=""), cfg).score
    desc = score(make_opp(title="Data Analyst", description="Open to graduates."), cfg).score
    title = score(make_opp(title="Data Graduate Analyst", description=""), cfg).score
    assert desc - base == 5
    assert title - base == 15


@pytest.mark.parametrize("title", ["Stage PFE Data", "Stage de fin d'études en data", "Junior Data Analyst",
                                   "Trainee in data", "Fresh graduates: data"])
def test_entry_level_words_are_recognised(make_opp, cfg, title):
    assert any(r.startswith("Entry-level wording in title") for r in reasons_of(make_opp, cfg, title=title))


@pytest.mark.parametrize("description", [
    "This is an early stage startup.",
    "The project is at this stage.",
    "Reached the final stage of development.",
    "The team is in a late stage of growth.",
])
def test_stage_as_a_phase_word_is_not_entry_level(make_opp, cfg, description):
    """False-positive check: "stage" used as "phase" must not boost the offer."""
    with_text = score(make_opp(title="Data Analyst", description=description), cfg).score
    without = score(make_opp(title="Data Analyst", description=""), cfg).score
    assert with_text == without


def test_data_entry_is_not_entry_level(make_opp, cfg):
    """False-positive check: "data entry" is clerical work, not an internship."""
    res = score(make_opp(title="Data entry clerk"), cfg)
    assert not any("Entry-level" in r for r in res.reasons)


def test_score_is_capped_at_100(make_opp, make_cfg):
    cfg = make_cfg({"search": {"keywords": {"include": ["data", "python", "sql", "ml", "ai"]},
                               "locations": ["Morocco"]}})
    res = score(make_opp(title="Data Python AI ML SQL Internship", description="data python sql ml ai"), cfg)
    assert res.score == 100


def test_unrelated_offer_scores_zero_with_no_reasons(make_opp, cfg):
    res = score(make_opp(title="Accountant", description="", kind="job", location="Lima", country="Peru"), cfg)
    assert res.score == 0
    assert res.reasons == []
    assert res.blockers == []


def test_missing_fields_do_not_break_scoring(make_opp):
    opp = make_opp(title="", description="", location="", country="", kind="")
    assert score(opp, {}).score == 0
    assert score(opp, {"search": None, "profile": None, "sources": None}).score == 0


# ---- excluded title words ---------------------------------------------------------------------------
def test_excluded_word_in_title_is_a_blocker_and_caps_the_score(make_opp, cfg):
    res = score(make_opp(title="Senior Data Engineer"), cfg)
    assert res.blockers == ['Title has an excluded word: "Senior".']
    assert res.score <= BLOCKED_CAP


def test_excluded_word_in_description_is_not_a_blocker(make_opp, cfg):
    """False-positive check: the exclude list is for titles only."""
    assert blockers_of(make_opp, cfg, title="Data Internship", description="Senior staff will mentor you.") == []


@pytest.mark.parametrize("title", ["Management Trainee", "Leadership Internship", "Staffing data intern"])
def test_excluded_word_must_match_a_whole_word(make_opp, cfg, title):
    """False-positive check: "manager" is not "Management", "lead" is not "Leadership"."""
    assert blockers_of(make_opp, cfg, title=title) == []


def test_excluded_phrase_matches_with_any_spacing(make_opp, cfg):
    assert blockers_of(make_opp, cfg, title="Head  of Data") == ['Title has an excluded word: "Head of".']


def test_project_manager_is_blocked(make_opp, cfg):
    assert blockers_of(make_opp, cfg, title="Project Manager Internship") == ['Title has an excluded word: "Manager".']


# ---- deadline ---------------------------------------------------------------------------------------
def test_passed_deadline_is_a_blocker(make_opp, cfg, today):
    assert blockers_of(make_opp, cfg, deadline="2026-12-07") == ["Deadline passed on 2026-12-07."]


def test_deadline_today_is_not_passed(make_opp, cfg, today):
    assert blockers_of(make_opp, cfg, deadline="2026-12-08") == []


@pytest.mark.parametrize("deadline", ["2027-01-01", "soon", None, ""])
def test_future_or_unreadable_deadline_is_not_a_blocker(make_opp, cfg, today, deadline):
    assert blockers_of(make_opp, cfg, deadline=deadline) == []


# ---- years of experience ----------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Requires 3+ years of experience.",
    "You have at least 4 years of experience in Python.",
    "Minimum of 2 years of relevant experience.",
    "3 ans d'expérience requis.",
    "Au moins 2 ans d'expérience professionnelle.",
    "3-5 years of experience.",
    "Requires 2 years experience.",
])
def test_more_experience_than_the_limit_is_a_blocker(make_opp, cfg, text):
    res = score(make_opp(description=text), cfg)
    assert len(res.blockers) == 1
    assert res.blockers[0].startswith("Asks for ")
    assert res.score <= BLOCKED_CAP


@pytest.mark.parametrize("text", [
    "1 year of experience preferred.",
    "1-3 years of experience.",          # a range asks for its lower bound
    "Company founded 5+ years ago.",     # false-positive check: company age
    "Requires 2 years of university study.",  # study, not experience
    "We have 10 years of history.",
    "Our team has 20 years of experience in the sector.",   # describes the company
    "With over 20 years of experience, we are a leading firm.",
    "Our company brings 15+ years of experience to clients.",
    "Work-study: 2 ans de formation en alternance.",
])
def test_experience_that_is_not_a_requirement_is_not_a_blocker(make_opp, cfg, text):
    assert blockers_of(make_opp, cfg, description=text) == []


@pytest.mark.parametrize("text", [
    "We require 3 years of experience.",          # "we" is near, but "require" makes it a requirement
    "Over 3 years of experience required.",       # a requirement word follows the number
    "Candidates must have 3 years of experience.",
])
def test_requirement_wording_near_company_words_is_still_a_blocker(make_opp, cfg, text):
    assert blockers_of(make_opp, cfg, description=text) != []


def test_experience_limit_comes_from_config(make_opp, make_cfg):
    text = "Requires 3+ years of experience."
    assert blockers_of(make_opp, make_cfg({"search": {"max_years_experience": 3}}), description=text) == []
    assert blockers_of(make_opp, make_cfg({"search": {"max_years_experience": 2}}), description=text) != []


def test_experience_blocker_quotes_the_text_it_found(make_opp, cfg):
    res = score(make_opp(description="We need 3+ years of experience."), cfg)
    assert res.blockers == ['Asks for 3 years of experience: "3+ years" (your limit is 1).']


def test_range_blocker_quotes_the_whole_range(make_opp, cfg):
    res = score(make_opp(description="3-5 years of experience."), cfg)
    assert res.blockers == ['Asks for 3 years of experience: "3-5 years of experience" (your limit is 1).']


# ---- nationality-only wording -----------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Saudi nationals only.",
    "Open to Emirati National candidates.",
    "UAE nationals preferred.",
    "Qatari nationals are required.",
    "You must be a US citizen.",
    "Reserved for Saudi Arabian nationals.",
    "Nationals of Kuwait only.",
])
def test_named_nationality_restriction_blocks_a_candidate_of_another_nationality(make_opp, cfg, text):
    blockers = blockers_of(make_opp, cfg, description=text)
    assert len(blockers) == 1
    assert blockers[0].startswith("Nationality restriction: ")


def test_matching_nationality_is_not_a_blocker(make_opp, cfg):
    assert blockers_of(make_opp, cfg, description="Moroccan nationals only.") == []


def test_nationality_matches_by_country_name_too(make_opp, cfg):
    """Profile says Moroccan; the offer says Morocco nationals."""
    assert blockers_of(make_opp, cfg, description="Morocco nationals only.") == []


def test_nationality_restriction_blocks_when_profile_has_no_nationality(make_opp, make_cfg):
    cfg = make_cfg({"profile": {"nationality": ""}})
    assert blockers_of(make_opp, cfg, description="Moroccan nationals only.") != []


def test_citizens_only_blocks_unless_offer_country_is_the_candidates(make_opp, cfg):
    assert blockers_of(make_opp, cfg, description="Citizens only.", country="France") == [
        'Nationality restriction: "Citizens only".'
    ]
    assert blockers_of(make_opp, cfg, description="Citizens only.", country="Morocco") == []


@pytest.mark.parametrize("text", [
    "A security clearance is required.",
    "Applicants must hold a security clearance.",
])
def test_security_clearance_blocks(make_opp, cfg, text):
    assert blockers_of(make_opp, cfg, description=text, country="France") != []


@pytest.mark.parametrize("text", [
    "No security clearance required.",
    "Security clearance is not required.",
    "Non-US citizens are welcome.",
])
def test_negated_nationality_wording_is_not_a_blocker(make_opp, cfg, text):
    """False-positive check: the rule is about requirements, not about saying a requirement does not apply."""
    assert blockers_of(make_opp, cfg, description=text, country="France") == []


def test_french_national_research_centre_is_not_a_nationality_rule(make_opp, cfg):
    """False-positive check: "French National Centre for ..." is an organisation name."""
    text = "Hosted by the French National Centre for Scientific Research."
    assert blockers_of(make_opp, cfg, description=text, org="CNRS") == []


def test_us_national_institutes_is_not_a_nationality_rule(make_opp, cfg):
    assert blockers_of(make_opp, cfg, description="Work with the US National Institutes of Health.") == []


# ---- required languages -----------------------------------------------------------------------------
def test_required_language_missing_from_profile_is_a_blocker_naming_the_sentence(make_opp, cfg):
    res = score(make_opp(description="Fluency in English and Chinese is required."), cfg)
    assert res.blockers == ['Requires Chinese but it is not in your profile: "Fluency in English and Chinese is required".']


def test_each_missing_required_language_is_reported_once(make_opp, cfg):
    res = score(make_opp(description="Fluency in English, German and Chinese is required."), cfg)
    assert [b.split(' but ')[0] for b in res.blockers] == ["Requires German", "Requires Chinese"]


def test_required_language_present_in_profile_is_not_a_blocker(make_opp, cfg):
    assert blockers_of(make_opp, cfg, description="English is required.") == []


def test_single_required_language_missing_is_a_blocker(make_opp, cfg):
    assert blockers_of(make_opp, cfg, description="Chinese is required.") != []


def test_french_requirement_wording_is_understood(make_opp, cfg):
    assert blockers_of(make_opp, cfg, description="Maîtrise de l'allemand exigée.") != []


def test_mandarin_is_the_same_language_as_chinese(make_opp, cfg):
    assert blockers_of(make_opp, cfg, description="Mandarin is required.") != []


def test_profile_key_mandarin_covers_chinese_requirements(make_opp, make_cfg):
    cfg = make_cfg({"profile": {"languages": {"Mandarin": "B2"}}})
    assert blockers_of(make_opp, cfg, description="Chinese is required.") == []


def test_profile_languages_may_be_a_list(make_opp, make_cfg):
    cfg = make_cfg({"profile": {"languages": ["English", "Chinese"]}})
    assert blockers_of(make_opp, cfg, description="Chinese is required.") == []


def test_empty_profile_languages_block_any_required_language(make_opp, cfg):
    cfg["profile"]["languages"] = {}  # deep_merge keeps base keys, so clear the dict directly
    assert blockers_of(make_opp, cfg, description="English is required.") != []


@pytest.mark.parametrize("text", [
    "Knowledge of Chinese is a plus.",
    "Chinese preferred, English required.",       # Chinese is only preferred; English is in the profile
    "Chinese speakers are welcome.",
    "Chinese is not required.",
    "Chinese-speaking colleagues will mentor you.",
    "Chinese is a nice to have.",
])
def test_preferred_or_unrelated_language_is_not_a_blocker(make_opp, cfg, text):
    """False-positive checks: preferences and mentions without a requirement are not blockers."""
    assert blockers_of(make_opp, cfg, description=text) == []


def test_required_language_after_a_preference_is_still_a_blocker(make_opp, make_cfg):
    cfg = make_cfg({"profile": {"languages": {"English": "C1"}}})
    res = score(make_opp(description="Chinese preferred, German required."), cfg)
    assert [b.split(' but ')[0] for b in res.blockers] == ["Requires German"]


# ---- fee to apply -----------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "A registration fee of 50 EUR applies.",
    "You will need to pay to apply.",
    "Training fee: 1500 EUR.",
    "Frais de formation: 2000 DH.",
    "Frais d'inscription obligatoires.",
    "Application fee: 30 USD.",
])
def test_asking_the_candidate_to_pay_is_a_blocker(make_opp, cfg, text):
    blockers = blockers_of(make_opp, cfg, description=text)
    assert len(blockers) == 1
    assert blockers[0].startswith("Asks you to pay: ")


@pytest.mark.parametrize("text", [
    "There is no registration fee.",
    "Application fee waived.",
    "Free of registration fees.",
    "Registration fee: none.",
    "The registration fee is covered by the programme.",
])
def test_no_fee_or_fee_waived_is_not_a_blocker(make_opp, cfg, text):
    """False-positive check: the fee words appear, but the candidate pays nothing."""
    assert blockers_of(make_opp, cfg, description=text) == []


def test_fee_note_for_the_source_lifts_the_fee_blocker(make_opp, make_cfg):
    cfg = make_cfg({"sources": {"testsrc": {"fee_note": "Tuition and fees are paid by the candidate, read the page."}}})
    assert blockers_of(make_opp, cfg, description="A registration fee applies.") == []


def test_fee_blocker_still_applies_to_other_sources(make_opp, make_cfg):
    cfg = make_cfg({"sources": {"othersrc": {"fee_note": "known"}}})
    assert blockers_of(make_opp, cfg, description="A registration fee applies.") != []


# ---- blockers as a whole ----------------------------------------------------------------------------
def test_blocked_offers_are_capped_at_the_blocked_cap(make_opp, cfg):
    opp = make_opp(title="Data Python Internship", description="Requires 4+ years of experience.")
    res = score(opp, cfg)
    assert res.blockers
    assert res.score == BLOCKED_CAP


def test_the_same_offer_without_blockers_keeps_its_full_score(make_opp, cfg):
    res = score(make_opp(title="Data Python Internship", description=""), cfg)
    assert res.blockers == []
    # two title keywords (30), kind (20), goal (10), location (15), entry (15)
    assert res.score == 30 + 20 + GOAL_POINTS + 15 + 15


def test_all_blockers_are_listed(make_opp, cfg):
    res = score(make_opp(title="Senior Data Analyst", description=(
        "Requires 4+ years of experience. Saudi nationals only. A registration fee applies. Chinese is required."
    )), cfg)
    assert [b.split(":")[0] for b in res.blockers] == [
        'Title has an excluded word',
        'Asks for 4 years of experience',
        'Nationality restriction',
        'Requires Chinese but it is not in your profile',
        'Asks you to pay',
    ]


def test_blocked_offer_still_reports_its_positive_reasons(make_opp, cfg):
    res = score(make_opp(description="Saudi nationals only."), cfg)
    assert res.reasons  # kind, location and title keyword still explain the points
    assert res.score == BLOCKED_CAP


# ---- goal boost (search.goal) -----------------------------------------------------------------------
def test_goal_adds_points_only_to_offers_of_that_kind(make_opp, make_cfg):
    cfg = make_cfg({"search": {"goal": "pfe", "kinds": ["internship", "pfe"]}})
    pfe = score(make_opp(kind="pfe"), cfg)
    internship = score(make_opp(kind="internship"), cfg)
    assert "Goal: pfe" in pfe.reasons
    assert not any(r.startswith("Goal") for r in internship.reasons)
    assert pfe.score - internship.score == GOAL_POINTS


def test_goal_does_not_change_the_kinds_searched(make_opp, make_cfg):
    cfg = make_cfg({"search": {"goal": "masters", "kinds": ["internship", "pfe"]}})
    assert cfg["search"]["kinds"] == ["internship", "pfe"]
    res = score(make_opp(kind="masters"), cfg)
    assert "Goal: masters" in res.reasons
    assert not any(r.startswith("Kind:") for r in res.reasons)  # masters is not in kinds, so no kind points


def test_goal_is_read_without_regard_to_case(make_opp, make_cfg):
    cfg = make_cfg({"search": {"goal": "Internship"}})
    assert "Goal: internship" in score(make_opp(kind="internship"), cfg).reasons


@pytest.mark.parametrize("goal", ["", None, "   ", "graduate", "phd"])
def test_empty_or_unlisted_goal_gives_no_boost(make_opp, make_cfg, goal):
    """False-positive check: only pfe, internship, masters and job are goals; "graduate" is a kind, not a goal."""
    cfg = make_cfg({"search": {"goal": goal}})
    for kind in ("internship", "pfe", "masters", "job", "graduate", "phd"):
        assert not any(r.startswith("Goal") for r in score(make_opp(kind=kind), cfg).reasons)


def test_goal_job_does_not_boost_graduate_offers(make_opp, make_cfg):
    """False-positive check: a graduate offer is not a job offer for the goal, the kind must match exactly."""
    cfg = make_cfg({"search": {"goal": "job", "kinds": ["graduate", "job"]}})
    assert not any(r.startswith("Goal") for r in score(make_opp(kind="graduate"), cfg).reasons)
    assert "Goal: job" in score(make_opp(kind="job"), cfg).reasons


def test_goal_boost_never_adds_a_blocker(make_opp, cfg):
    assert blockers_of(make_opp, cfg, kind="internship") == []


def test_grade_point_average_is_not_used_in_scoring(make_opp, make_cfg):
    plain = score(make_opp(), make_cfg()).score
    with_gpa = score(make_opp(), make_cfg({"profile": {"gpa": "3.9", "gpa_scale": "4.0"}})).score
    assert with_gpa == plain


# ---- working time (search.employment) ---------------------------------------------------------------
def test_offer_tagged_with_the_other_working_time_is_blocked(make_opp, make_cfg):
    cfg = make_cfg({"search": {"employment": ["full-time"]}})
    res = score(make_opp(tags=["part-time"]), cfg)
    assert res.blockers == ["Offer is part-time, you asked for full-time"]
    assert res.score <= BLOCKED_CAP


def test_reverse_working_time_mismatch_is_blocked(make_opp, make_cfg):
    cfg = make_cfg({"search": {"employment": ["part-time"]}})
    assert blockers_of(make_opp, cfg, tags=["full-time"]) == ["Offer is full-time, you asked for part-time"]


@pytest.mark.parametrize("employment", [["full-time"], "full-time", ["Full time"], ["fulltime"], ["Full_Time"]])
def test_employment_setting_is_read_loosely(make_opp, make_cfg, employment):
    cfg = make_cfg({"search": {"employment": employment}})
    assert blockers_of(make_opp, cfg, tags=["part-time"]) == ["Offer is part-time, you asked for full-time"]


@pytest.mark.parametrize("tags", [
    ["full-time"],                # the working time the user asked for
    ["internship"],              # a contract type, not a working time: not blocked here
    ["full-time", "part-time"],  # the offer is open to both
    ["Part-time Support"],       # false-positive check: only the exact tag counts, not a department name
    [],                          # untagged offers are never blocked for their working time
])
def test_offers_that_match_or_say_nothing_about_working_time_are_not_blocked(make_opp, make_cfg, tags):
    cfg = make_cfg({"search": {"employment": ["full-time"]}})
    assert blockers_of(make_opp, cfg, tags=tags) == []


def test_empty_employment_list_accepts_any_working_time(make_opp, cfg):
    assert blockers_of(make_opp, cfg, tags=["part-time"]) == []


def test_accepting_both_working_times_blocks_nothing(make_opp, make_cfg):
    cfg = make_cfg({"search": {"employment": ["full-time", "part-time"]}})
    assert blockers_of(make_opp, cfg, tags=["part-time"]) == []


def test_unknown_employment_word_does_not_restrict_anything(make_opp, make_cfg):
    """False-positive check: "freelance" is not one of the two working times, so it leaves every offer open."""
    cfg = make_cfg({"search": {"employment": ["freelance"]}})
    assert blockers_of(make_opp, cfg, tags=["part-time"]) == []


def test_working_time_blocker_is_listed_with_the_other_blockers(make_opp, make_cfg):
    cfg = make_cfg({"search": {"employment": ["full-time"]}})
    res = score(make_opp(title="Senior Data Internship", tags=["part-time"]), cfg)
    assert [b.split(",")[0] for b in res.blockers] == [
        'Title has an excluded word: "Senior".',
        "Offer is part-time",
    ]
