"""Shared data model. Every source yields Opportunity objects; nothing else crosses module borders."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

KINDS = ("internship", "pfe", "job", "graduate", "masters", "phd", "scholarship", "volunteer", "other")


@dataclass
class Opportunity:
    source: str                    # registry name of the source, e.g. "greenhouse"
    source_id: str                 # id unique inside that source
    title: str
    org: str                       # company, agency or university as published
    url: str                       # official page to read the offer and apply
    kind: str = "other"            # one of KINDS
    location: str = ""             # free text as published
    country: str = ""              # English country name, "" if unknown
    remote: bool | None = None
    description: str = ""          # plain text, trimmed to about 6000 characters
    posted: str | None = None      # YYYY-MM-DD
    deadline: str | None = None    # YYYY-MM-DD
    apply_email: str | None = None # only if printed on the official page
    tags: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)

    @property
    def uid(self) -> str:
        return f"{self.source}:{self.source_id}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["uid"] = self.uid
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Opportunity":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})
