"""Wire-format models for the dataset consumed by ajeetkbhardwaj/papers.

The normative definition lives in plan/02-data-contract.md. A <topic>.json file
is ``{"key": <key>, "papers": [Row, ...]}`` where each Row is a 7-9 element
positional JSON array.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

CONTRACT_VERSION = 1

# Canonical link labels, in emission priority order (see plan/02 §5).
LABEL_PRIORITY: list[str] = [
    "Crossref",
    "arXiv",
    "OpenAlex",
    "Semantic Scholar",
    "DBLP",
    "OpenReview",
    "Publisher",
    "HuggingFace",
    "NeurIPS",
    "ICML",
    "ACL",
    "EMNLP",
    "NAACL",
    "MLSys",
    "USENIX-Security",
    "OSDI",
    "NSDI",
    "ATC",
]

# Superset of labels observed in the shipped dataset (incl. aliases).
LINK_LABELS = frozenset(LABEL_PRIORITY) | {"SemanticScholar"}

DATE_RE = re.compile(r"^\d{4}(?:-\d{2}(?:-\d{2})?)?$")
FULL_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SEEN_RE = FULL_DATE_RE
HTML_RE = re.compile(r"<[a-zA-Z/][^>]*>")
URL_RE = re.compile(r"^https?://")

TOPIC_META_FIELDS: tuple[str, ...] = (
    "key",
    "title",
    "about",
    "count",
    "with_code",
    "new_30d",
    "repo",
    "updated",
)

Authors = str | list[str]


class ContractError(ValueError):
    """Raised when a record cannot be represented under the data contract."""


@dataclass
class Row:
    """One emitted paper row (7-9 positional elements)."""

    title: str
    authors: Authors
    date: str
    venue: str
    links: dict[str, str]
    code: str
    seen: str
    also: list[tuple[str, str]] | None = None
    first: str | None = None

    @classmethod
    def from_sequence(cls, seq: Sequence[Any]) -> Row:
        if not isinstance(seq, (list, tuple)):
            raise ContractError(f"row must be a list, got {type(seq).__name__}")
        if len(seq) not in (7, 8, 9):
            raise ContractError(f"row length must be 7, 8 or 9, got {len(seq)}")

        title, authors, date, venue, links, code, seen = seq[:7]

        also_raw = seq[7] if len(seq) >= 8 else None
        first_raw = seq[8] if len(seq) >= 9 else None

        also: list[tuple[str, str]] | None = None
        if also_raw:
            if not isinstance(also_raw, (list, tuple)):
                raise ContractError("row[7] (also) must be a list of [label, url] pairs")
            pairs: list[tuple[str, str]] = []
            for pair in also_raw:
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    raise ContractError("row[7] (also) entries must be [label, url]")
                pairs.append((str(pair[0]), str(pair[1])))
            also = pairs

        if not isinstance(links, dict):
            raise ContractError("row[4] (links) must be an object")

        return cls(
            title=str(title),
            authors=authors,  # type: ignore[arg-type]
            date=str(date),
            venue=str(venue),
            links={str(k): str(v) for k, v in links.items()},
            code=str(code) if code is not None else "",
            seen=str(seen),
            also=also,
            first=str(first_raw) if first_raw else None,
        )

    def to_sequence(self) -> list[Any]:
        out: list[Any] = [
            self.title,
            self.authors,
            self.date,
            self.venue,
            dict(self.links),
            self.code,
            self.seen,
        ]
        if self.also or self.first:
            out.append([[label, url] for label, url in (self.also or [])])
            if self.first:
                out.append(self.first)
        return out


@dataclass
class TopicMeta:
    key: str
    title: str
    about: str
    count: int
    with_code: int
    new_30d: int
    repo: str
    updated: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TopicMeta:
        return cls(
            key=str(data.get("key", "")),
            title=str(data.get("title", "")),
            about=str(data.get("about", "")),
            count=int(data.get("count", 0) or 0),
            with_code=int(data.get("with_code", 0) or 0),
            new_30d=int(data.get("new_30d", 0) or 0),
            repo=str(data.get("repo", "")),
            updated=str(data.get("updated", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in TOPIC_META_FIELDS}


@dataclass
class TopicFile:
    key: str
    papers: list[Row] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TopicFile:
        key = str(data.get("key", ""))
        papers_raw = data.get("papers", [])
        if not isinstance(papers_raw, list):
            raise ContractError("'papers' must be an array")
        return cls(key=key, papers=[Row.from_sequence(row) for row in papers_raw])

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "papers": [row.to_sequence() for row in self.papers]}
