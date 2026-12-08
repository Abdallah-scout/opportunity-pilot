"""Auto-imports every module in this package so each @register'ed source is available."""
import importlib
import pkgutil

from .base import REGISTRY, Source, register  # noqa: F401


def all_sources() -> dict:
    for m in pkgutil.iter_modules(__path__):
        if m.name != "base" and not m.name.startswith("_"):
            importlib.import_module(f"{__name__}.{m.name}")
    return dict(sorted(REGISTRY.items()))
