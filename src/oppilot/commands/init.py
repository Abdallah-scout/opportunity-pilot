"""`oppilot init`: write config.yaml from the example config and create the private/, data/ and output/ folders."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import oppilot
from ..config import PACKAGE_DATA

NAME = "init"
HELP = "Create config.yaml from config.example.yaml and the private/, data/ and output/ folders."
NEEDS_CONFIG = False


def example_path() -> Path | None:
    """config.example.yaml at the repo root (source checkout), else the copy packaged under oppilot/data."""
    candidates = [Path(oppilot.__file__).resolve().parents[2] / "config.example.yaml",
                  PACKAGE_DATA / "config.example.yaml"]
    return next((p for p in candidates if p.is_file()), None)


def add_arguments(p) -> None:
    p.add_argument("--force", action="store_true", help="overwrite an existing config.yaml")


def run(args, cfg) -> int:
    target = Path(args.config or "config.yaml").expanduser().absolute()
    root = target.parent
    if target.exists() and not args.force:
        print(f"{target} already exists, keeping it (use --force to overwrite).")
    else:
        example = example_path()
        if example is None:
            print("error: config.example.yaml not found in the repo root or in the package data folder.",
                  file=sys.stderr)
            return 1
        shutil.copyfile(example, target)
        print(f"wrote {target}")
    for sub in ("private", "data", "output"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    print("\nNext steps:")
    print(f"  1. Edit {target} and fill in the profile section (name, school, languages, cv_path).")
    print(f"  2. Put your CV at {root / 'private' / 'cv.pdf'} (or point profile.cv_path at it).")
    print("  3. Run `oppilot doctor` to check the setup.")
    print("  4. Run `oppilot sources` to see the sources, then `oppilot run` to search and write the reports.")
    return 0
