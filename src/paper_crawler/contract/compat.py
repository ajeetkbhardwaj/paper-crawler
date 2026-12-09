"""Python mirror of ajeetkbhardwaj/papers lib/data.ts.

Used by contract tests and later by classification/enrichment so that identity
and venue semantics match the consumer exactly.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

REPOSITORY = re.compile(
    r"^(zenodo|figshare|research square|ssrn|ssrn electronic journal|osf preprints|hal|doaj|"
    r"biorxiv|medrxiv|techrxiv|preprints\.org|authorea|engrxiv|psyarxiv|qeios|deleted journal)$"
    r"|universit|repository|thesis|dissertation"
)

_DECISION_SUFFIX = re.compile(r"\s*\((submission|withdrawn|desk rejected)\)$", re.IGNORECASE)
_YEAR_SUFFIX = re.compile(r"\s+(19|20)\d{2}(-(Spring|Fall))?$", re.IGNORECASE)


def kind_of(venue: str) -> str:
    v = (venue or "").lower()
    if not v or REPOSITORY.search(v):
        return "other"
    if v == "arxiv" or _DECISION_SUFFIX.search(v):
        return "preprint"
    return "published"


def venue_family(venue: str) -> str:
    v = _DECISION_SUFFIX.sub("", venue or "")
    v = _YEAR_SUFFIX.sub("", v)
    return v.strip()


def year_of(date_str: str) -> str:
    return (date_str or "")[:4]


def _pairs(links: Any) -> Iterable[tuple[str, str]]:
    if isinstance(links, dict):
        return ((str(k), str(v)) for k, v in links.items())
    if isinstance(links, (list, tuple)):
        out = []
        for item in links:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                out.append((str(item[0]), str(item[1])))
        return out
    return []


def extract_ids(links: Any) -> dict[str, str]:
    """Mirror of lib/data.ts extractIds; 'links' may be a dict or [label, url] list."""
    ids: dict[str, str] = {}
    for source, url in _pairs(links):
        lower = source.lower()

        if lower in ("doi", "crossref"):
            # Extract the DOI itself (10.xxxx/suffix) wherever it appears in the URL.
            m = re.search(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+", url)
            if m:
                ids["doi"] = m.group(0).rstrip(".,;")

        elif lower == "arxiv":
            m = re.search(r"arxiv\.org/(?:abs|pdf)/([^/?#]+)", url, re.IGNORECASE) or re.search(
                r"arxiv[.:](\d{4}\.\d{4,5})", url, re.IGNORECASE
            )
            if m:
                ids["arxiv_id"] = re.sub(r"v\d+$", "", m.group(1))

        elif lower == "openalex":
            m = re.search(r"openalex\.org/W(\d+)", url, re.IGNORECASE) or re.search(
                r"W(\d{8,})", url
            )
            if m:
                ids["openalex_id"] = "W" + m.group(1)

        elif lower in ("semantic scholar", "semanticscholar"):
            m = re.search(r"semanticscholar\.org/paper/[^/]+/([a-f0-9]{40,})", url, re.IGNORECASE)
            if m:
                ids["s2_id"] = m.group(1)

        elif lower == "dblp":
            # Keep the full key (conf/nips/Foo26), stripping the .html suffix.
            m = re.search(r"dblp\.org/(?:rec|pid)/([^?#]+)", url, re.IGNORECASE)
            if m:
                value = m.group(1).rstrip("/")
                if value.endswith(".html"):
                    value = value[:-5]
                ids["dblp_key"] = value

    return ids


def generate_paper_id(
    title: str,
    date: str,
    venue: str,
    ids: dict[str, str] | None = None,
) -> str:
    ids = ids or {}
    if ids.get("doi"):
        return f"doi:{ids['doi']}"
    if ids.get("arxiv_id"):
        return f"arxiv:{ids['arxiv_id']}"
    if ids.get("openalex_id"):
        return f"openalex:{ids['openalex_id']}"
    return f"{title}|{date}|{venue}"[:100]
