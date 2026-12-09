"""Internal records used between discovery, normalization and merging.

The wire format (``Row``) is intentionally kept separate: source payloads are
normalized into these records first, then de-duplicated and merged, and only the
emitter produces the compact positional ``Row`` tuples.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Identifiers:
    doi: str | None = None
    arxiv_id: str | None = None
    openalex_id: str | None = None
    s2_id: str | None = None
    dblp_key: str | None = None
    openreview_id: str | None = None

    def keys(self) -> list[str]:
        """Strong identity keys, in canonical precedence order."""
        out: list[str] = []
        if self.doi:
            out.append(f"doi:{self.doi}")
        if self.arxiv_id:
            out.append(f"arxiv:{self.arxiv_id}")
        if self.openalex_id:
            out.append(f"openalex:{self.openalex_id}")
        if self.s2_id:
            out.append(f"s2:{self.s2_id}")
        if self.dblp_key:
            out.append(f"dblp:{self.dblp_key}")
        if self.openreview_id:
            out.append(f"openreview:{self.openreview_id}")
        return out

    def to_dict(self) -> dict[str, str | None]:
        return {
            "doi": self.doi,
            "arxiv_id": self.arxiv_id,
            "openalex_id": self.openalex_id,
            "s2_id": self.s2_id,
            "dblp_key": self.dblp_key,
            "openreview_id": self.openreview_id,
        }


@dataclass
class SourceRecord:
    """One record as returned by a source adapter, before normalization."""

    source: str
    source_id: str
    title: str
    authors: list[str] = field(default_factory=list)
    date: str | None = None
    venue: str | None = None
    links: dict[str, str] = field(default_factory=dict)
    code: str = ""
    abstract: str = ""
    citations: int = 0
    type: str | None = None
    first: str | None = None
    retrieved_at: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class NormalizedRecord:
    """A source record after text/date/venue/identifier normalization."""

    source: str
    source_id: str
    title: str
    title_key: str
    authors: list[str]
    authors_key: list[str]
    date: str
    date_precision: str
    venue: str
    venue_family: str
    links: dict[str, str]
    code: str
    abstract: str
    citations: int
    type: str | None
    first: str | None
    identifiers: Identifiers
    raw: dict[str, Any] = field(default_factory=dict)

    def identity_keys(self) -> list[str]:
        keys = self.identifiers.keys()
        keys.append(f"title:{self.title_key}|{self.date[:4]}")
        return keys

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "source_id": self.source_id,
            "title": self.title,
            "date": self.date,
            "venue": self.venue,
            "authors": self.authors,
            "links": self.links,
            "code": self.code,
            "identifiers": self.identifiers.to_dict(),
        }
