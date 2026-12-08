"""Base class and registry for sources. Add a source by dropping a module in this package (see docs/ADDING_A_SOURCE.md)."""
from __future__ import annotations

from typing import Iterable

from ..models import Opportunity

REGISTRY: dict[str, type["Source"]] = {}


class Source:
    name: str = ""                 # unique lowercase key, also the config key sources.<name>
    title: str = ""                # human label, e.g. "UN Careers"
    homepage: str = ""             # official site
    domains: tuple[str, ...] = ()  # official domains this source may contact
    kinds: tuple[str, ...] = ()    # kinds it usually yields
    default_config: dict = {}      # defaults merged under sources.<name>
    enabled_by_default: bool = True

    def fetch(self, http, cfg: dict) -> Iterable[Opportunity]:
        """Yield Opportunity objects. `http` is an oppilot.http.Http limited to self.domains,
        `cfg` is the merged sources.<name> section. Must not raise for a single bad item."""
        raise NotImplementedError


def register(cls: type[Source]) -> type[Source]:
    if not cls.name or cls.name in REGISTRY:
        raise ValueError(f"source name missing or duplicated: {cls.name!r}")
    REGISTRY[cls.name] = cls
    return cls
