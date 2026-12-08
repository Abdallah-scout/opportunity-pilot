"""Tests for config.deep_merge, config.load and the shipped config.example.yaml. No network.

Personal details in these tests are always the placeholders Jane Doe / jane@example.com.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from oppilot import cli
from oppilot.config import DEFAULTS, deep_merge, load
from oppilot.sources import all_sources

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "config.example.yaml"


def test_deep_merge_empty_dict_replaces_the_default():
    base = {"profile": {"languages": {"English": "C1"}}}
    out = deep_merge(base, {"profile": {"languages": {}}})
    assert out["profile"]["languages"] == {}
    assert base["profile"]["languages"] == {"English": "C1"}  # the base is not changed


def test_deep_merge_empty_list_replaces_the_default():
    out = deep_merge({"search": {"kinds": ["pfe", "job"]}}, {"search": {"kinds": []}})
    assert out["search"]["kinds"] == []


def test_deep_merge_non_empty_dict_still_merges_key_by_key():
    out = deep_merge({"a": {"x": 1, "y": 2}}, {"a": {"y": 3}})
    assert out == {"a": {"x": 1, "y": 3}}


def test_deep_merge_none_or_missing_override_keeps_the_base():
    assert deep_merge({"a": {"x": 1}}, None) == {"a": {"x": 1}}
    assert deep_merge({"a": {"x": 1}}, {}) == {"a": {"x": 1}}


def test_load_keeps_user_empty_values_for_nested_keys(tmp_path):
    cfg = load(path=str(tmp_path), data={
        "profile": {"languages": {}},
        "search": {"locations": [], "keywords": {"include": [], "exclude": []}},
        "sources": {"un_careers": {"keywords": []}, "ats": {"boards": []}},
    })
    assert cfg["profile"]["languages"] == {}
    assert cfg["search"]["locations"] == []
    assert cfg["search"]["keywords"] == {"include": [], "exclude": []}
    assert cfg["sources"]["un_careers"]["keywords"] == []
    assert cfg["sources"]["ats"]["boards"] == []
    assert cfg["sources"]["un_careers"]["categories"] == ["INT"]  # the rest of the source defaults still apply


def test_load_refills_a_section_the_user_emptied(tmp_path):
    cfg = load(path=str(tmp_path), data={"profile": {}, "drafting": {}, "gmail": None})
    assert cfg["profile"]["name"] == ""
    assert cfg["profile"]["cv_path"].endswith("private/cv.pdf")
    assert cfg["drafting"]["method"] == DEFAULTS["drafting"]["method"]
    assert cfg["drafting"]["auto"] is False
    assert cfg["gmail"]["enabled"] is False


def test_example_config_loads_and_lists_every_registered_source():
    cfg = load(path=str(EXAMPLE))
    registry = all_sources()
    assert set(cfg["sources"]) == set(registry)
    for name, cls in registry.items():
        assert cfg["sources"][name]["enabled"] == cls.enabled_by_default
    assert cfg["profile"]["name"] == "Jane Doe"
    assert cfg["profile"]["email"] == "jane@example.com"
    assert cfg["profile"]["graduation"] == "2028-06"
    assert cfg["search"]["min_score"] == 40 and cfg["search"]["max_years_experience"] == 1
    assert set(cfg["search"]["kinds"]) == {"pfe", "internship", "graduate", "job", "masters", "phd", "scholarship"}
    assert {"Tunisia", "France", "Germany", "United Arab Emirates", "Qatar", "Bahrain", "Saudi Arabia",
            "Remote"} <= set(cfg["search"]["locations"])
    assert cfg["drafting"]["method"] == "template" and cfg["drafting"]["language"] == "en"
    assert cfg["drafting"]["auto"] is False
    assert cfg["gmail"]["enabled"] is False
    assert cfg["schedule"]["time"] == "08:00"


def test_example_config_prefills_the_verified_boards_and_no_others():
    cfg = load(path=str(EXAMPLE))
    boards = {(b["ats"], b["slug"]) for b in cfg["sources"]["ats"]["boards"]}
    assert boards == {
        ("greenhouse", "careem"), ("greenhouse", "tamara"), ("greenhouse", "cloudflare"), ("greenhouse", "figma"),
        ("ashby", "ziina"), ("ashby", "thndr"), ("ashby", "linear"),
        ("workable", "foodics"), ("workable", "salla"), ("workable", "lucidya"),
    }


def test_example_config_has_no_user_ids_and_no_smartrecruiters():
    cfg = load(path=str(EXAMPLE))
    assert cfg["sources"]["aiesec"]["opportunity_ids"] == []
    assert all(b["ats"] != "smartrecruiters" for b in cfg["sources"]["ats"]["boards"])


def test_goal_and_employment_defaults():
    assert DEFAULTS["search"]["goal"] == ""  # no goal until the user picks one
    assert DEFAULTS["search"]["employment"] == []  # empty list: any working time
    assert load(data={})["search"]["employment"] == []


def test_example_config_goal_employment_and_gpa_keys():
    cfg = load(path=str(EXAMPLE))
    assert cfg["search"]["goal"] == ""
    assert cfg["search"]["employment"] == []
    assert cfg["profile"]["gpa"] == "" and cfg["profile"]["gpa_scale"] == ""


def test_example_config_documents_goal_and_employment_as_commented_keys():
    lines = EXAMPLE.read_text(encoding="utf-8").splitlines()
    goal = lines.index('  # goal: "internship"')
    assert "  # employment: []" in lines
    alt = lines.index("  # employment:")
    assert lines[alt + 1] == '  #   - "full-time"'
    # uncommenting these lines gives valid settings: the goal, and the full-time-only alternative
    snippet = [lines[goal], lines[alt], lines[alt + 1]]
    uncommented = [line.replace("# ", "", 1) for line in snippet]
    assert yaml.safe_load("search:\n" + "\n".join(uncommented)) == {
        "search": {"goal": "internship", "employment": ["full-time"]}}


def test_example_config_says_passport_and_cin_are_not_stored_in_config():
    text = EXAMPLE.read_text(encoding="utf-8")
    assert "Passport and national ID (CIN) numbers are never stored in config.yaml" in text
    assert "private/identity.yaml" in text


def test_init_copies_the_repo_example_byte_for_byte(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["-c", str(tmp_path / "config.yaml"), "init"]) == 0
    assert (tmp_path / "config.yaml").read_bytes() == EXAMPLE.read_bytes()
    for sub in ("private", "data", "output"):
        assert (tmp_path / sub).is_dir()
    assert "Next steps" in capsys.readouterr().out
