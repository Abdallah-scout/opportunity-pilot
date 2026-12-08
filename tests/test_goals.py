"""Tests for goals.py: the goal-to-kinds mapping, apply_goal and the employment check. No network, no files."""
from __future__ import annotations

import pytest

from oppilot import config as config_mod
from oppilot.goals import EMPLOYMENT, GOAL_LABELS, GOALS, apply_goal, clean_employment, goal_kinds
from oppilot.models import KINDS


def test_goal_mapping_is_the_agreed_one():
    assert GOALS == {
        "pfe": ["pfe", "internship"],
        "internship": ["internship"],
        "masters": ["masters", "scholarship", "phd"],
        "job": ["job", "graduate"],
    }


def test_every_goal_kind_is_a_known_kind_and_every_goal_has_a_label():
    for kinds in GOALS.values():
        assert set(kinds) <= set(KINDS)
    assert set(GOAL_LABELS) == set(GOALS)


@pytest.mark.parametrize("goal", list(GOALS))
def test_apply_goal_sets_kinds_for_each_goal(goal):
    cfg = {"search": {"goal": goal, "kinds": ["other"]}}
    assert apply_goal(cfg) is cfg
    assert cfg["search"]["kinds"] == GOALS[goal]


def test_apply_goal_without_a_goal_keeps_kinds():
    cfg = {"search": {"kinds": ["pfe", "job"]}}
    apply_goal(cfg)
    assert cfg["search"]["kinds"] == ["pfe", "job"]


def test_apply_goal_with_an_unknown_goal_keeps_kinds():
    cfg = {"search": {"goal": "astronaut", "kinds": ["pfe"]}}
    apply_goal(cfg)
    assert cfg["search"]["kinds"] == ["pfe"]


def test_apply_goal_tolerates_a_missing_or_odd_search_section():
    assert apply_goal({}) == {}
    assert apply_goal({"search": None}) == {"search": None}
    cfg = {"search": {"goal": ["pfe"]}}  # a list is not a goal
    apply_goal(cfg)
    assert cfg == {"search": {"goal": ["pfe"]}}


def test_apply_goal_copies_the_list_so_the_mapping_is_never_changed():
    cfg = {"search": {"goal": "job"}}
    apply_goal(cfg)
    cfg["search"]["kinds"].append("pfe")
    assert GOALS["job"] == ["job", "graduate"]


def test_goal_kinds_returns_a_copy_or_none():
    kinds = goal_kinds("masters")
    assert kinds == ["masters", "scholarship", "phd"]
    kinds.append("job")
    assert GOALS["masters"] == ["masters", "scholarship", "phd"]
    assert goal_kinds("nope") is None
    assert goal_kinds(None) is None
    assert goal_kinds(["pfe"]) is None


def test_goal_survives_a_config_load_from_a_dict():
    cfg = config_mod.load(path=".", data={"search": {"goal": "masters"}})
    apply_goal(cfg)
    assert cfg["search"]["kinds"] == ["masters", "scholarship", "phd"]


def test_employment_choices_are_the_two_known_values():
    assert EMPLOYMENT == ("full-time", "part-time")


def test_clean_employment_orders_and_dedupes():
    assert clean_employment(["part-time", "full-time", "Full-Time"]) == ["full-time", "part-time"]
    assert clean_employment(["part-time"]) == ["part-time"]
    assert clean_employment([]) == []
    assert clean_employment(None) == []


@pytest.mark.parametrize("bad", [["weekend"], "full-time", 5, [None]])
def test_clean_employment_refuses_unknown_or_malformed_values(bad):
    with pytest.raises(ValueError):
        clean_employment(bad)
