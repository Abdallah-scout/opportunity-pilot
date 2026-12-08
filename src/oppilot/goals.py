"""Career goals: one plain choice (PFE, internship, master's, job) decides which offer kinds are searched.

GOALS maps each goal to the kinds it searches. apply_goal(cfg) copies that list into search.kinds when
search.goal is set, so code that reads search.kinds keeps working unchanged. search.employment
(full-time, part-time) is only validated and saved here; scoring reads it.
"""
from __future__ import annotations

GOALS: dict[str, list[str]] = {
    "pfe": ["pfe", "internship"],
    "internship": ["internship"],
    "masters": ["masters", "scholarship", "phd"],
    "job": ["job", "graduate"],
}

GOAL_LABELS: dict[str, str] = {
    "pfe": "End-of-studies project (PFE)",
    "internship": "Internship",
    "masters": "Master's or PhD",
    "job": "Job",
}

EMPLOYMENT = ("full-time", "part-time")


def goal_kinds(goal: object) -> list[str] | None:
    """The offer kinds for a goal, as a new list. None when the goal is missing or unknown."""
    if isinstance(goal, str) and goal in GOALS:
        return list(GOALS[goal])
    return None


def apply_goal(cfg: dict) -> dict:
    """Set cfg["search"]["kinds"] from cfg["search"]["goal"] when the goal is known. Changes cfg in place and returns it.

    A missing or unknown goal leaves search.kinds as it is.
    """
    search = cfg.get("search")
    if not isinstance(search, dict):
        return cfg
    kinds = goal_kinds(search.get("goal"))
    if kinds is not None:
        search["kinds"] = kinds
    return cfg


def clean_employment(values: object) -> list[str]:
    """Return the employment choices in their fixed order, without duplicates.

    Raises ValueError for anything that is not a list of known values.
    """
    if values is None:
        return []
    if not isinstance(values, (list, tuple)):
        raise ValueError("employment must be a list")
    wanted: set[str] = set()
    for value in values:
        text = str(value or "").strip().lower()
        if text not in EMPLOYMENT:
            raise ValueError(f"unknown employment choice {value!r}; use full-time or part-time")
        wanted.add(text)
    return [choice for choice in EMPLOYMENT if choice in wanted]
