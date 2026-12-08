"""Load config.yaml, merge defaults (including each source's default_config) and resolve paths."""
from __future__ import annotations

import copy
import os
from pathlib import Path

import yaml

PACKAGE_DATA = Path(__file__).parent / "data"

DEFAULTS: dict = {
    "profile": {
        "name": "", "email": "", "phone": "", "school": "", "degree": "", "graduation": "",
        "nationality": "", "languages": {}, "skills": [], "summary": "", "cv_path": "private/cv.pdf",
        "github": "", "linkedin": "", "availability": "",
    },
    "search": {
        "kinds": ["internship", "pfe", "graduate", "job"],
        "goal": "",            # pfe | internship | masters | job: extra points for that kind (scoring.py)
        "employment": [],                # [] = any working time; or "full-time" and/or "part-time"
        "keywords": {"include": [], "exclude": ["senior", "lead", "principal", "staff", "head of", "director", "manager"]},
        "locations": [],
        "max_years_experience": 1,
        "min_score": 40,
    },
    "sources": {},
    "paths": {"data": "data", "output": "output", "private": "private"},
    "http": {"delay": 1.0, "timeout": 25},
    "drafting": {
        "method": "template",            # template | ollama
        "language": "en",                # en | fr
        "template": "",                  # empty = built-in template for the language
        "ollama_url": "http://localhost:11434",
        "ollama_model": "llama3.1:8b",
        "no_dashes": True,
        "max_words": 220,
        "auto": False,                   # draft automatically after each scheduled run
        "min_score": 70,
        "top": 10,
    },
    "gmail": {"enabled": False, "credentials_file": "private/credentials.json", "token_file": "private/token.json"},
    "schedule": {"time": "08:00"},
}


class ConfigError(Exception):
    pass


def deep_merge(base: dict, over: dict) -> dict:
    """Merge `over` into a copy of `base`. Non-empty dicts merge key by key; any other value (including an
    empty dict or list) replaces the default, so `languages: {}` or `keywords: []` in the user's file really empties it."""
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and v and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def find_config(path: str | None = None) -> Path:
    for cand in (path, os.environ.get("OPPILOT_CONFIG"), "config.yaml"):
        if cand and Path(cand).expanduser().is_file():
            return Path(cand).expanduser().resolve()
    raise ConfigError("config.yaml not found. Run `oppilot init` first, or pass --config PATH.")


def load(path: str | None = None, data: dict | None = None) -> dict:
    """Load a config file (or an in-memory dict for tests) and return the merged, path-resolved config."""
    if data is None:
        cfg_file = find_config(path)
        try:
            data = yaml.safe_load(cfg_file.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as e:
            raise ConfigError(f"{cfg_file}: {e}") from e
        root = cfg_file.parent
    else:
        root = Path(path).resolve() if path else Path.cwd()
    cfg = deep_merge(DEFAULTS, data)
    # A section the user emptied ({} or nothing at all) must keep the keys the code reads, so refill them.
    for section, default in DEFAULTS.items():
        if isinstance(default, dict) and not isinstance(cfg.get(section), dict):
            cfg[section] = copy.deepcopy(default)
        elif isinstance(default, dict):
            for key, value in default.items():
                cfg[section].setdefault(key, copy.deepcopy(value))
    from .sources import all_sources
    for name, cls in all_sources().items():
        src_defaults = {"enabled": cls.enabled_by_default, **copy.deepcopy(cls.default_config)}
        cfg["sources"][name] = deep_merge(src_defaults, cfg["sources"].get(name) or {})
    cfg["_root"] = str(root)

    def res(p: str) -> str:
        return str((root / Path(p).expanduser()).resolve()) if p else ""

    for k in cfg["paths"]:
        cfg["paths"][k] = res(cfg["paths"][k])
    cfg["profile"]["cv_path"] = res(cfg["profile"]["cv_path"])
    cfg["drafting"]["template"] = res(cfg["drafting"]["template"])
    for k in ("credentials_file", "token_file"):
        cfg["gmail"][k] = res(cfg["gmail"][k])
    return cfg
