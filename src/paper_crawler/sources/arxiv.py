"""arXiv Atom API adapter (preprints and earliest version dates)."""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from typing import Any

from ..config import TopicConfig
from ..http.client import HttpClient, HttpError
from ..models.records import SourceRecord

logger = logging.getLogger(__name__)

BASE_URL = "https://export.arxiv.org/api/query"
NS = {
    "a": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}
_VERSION_RE = re.compile(r"v\d+$")


def _versionless(arxiv_id: str) -> str:
    return _VERSION_RE.sub("", arxiv_id.strip())


def build_search_query(topic: TopicConfig) -> str:
    discovery = (topic.discovery or {}).get("arxiv") or {}
    queries = [str(q).strip() for q in (discovery.get("queries") or []) if str(q).strip()]
    if not queries:
        queries = [f'abs:"{keyword}"' for keyword in topic.include[:6]]
    if not queries:
        queries = [f'abs:"{topic.title}"']

    clauses = [query if ":" in query else f'abs:"{query}"' for query in queries]
    search = "(" + " OR ".join(clauses) + ")"
    categories = [str(c).strip() for c in (discovery.get("categories") or []) if str(c).strip()]
    if categories:
        category_clause = " OR ".join(f"cat:{category}" for category in categories)
        search += f" AND ({category_clause})"
    return search


def _text(entry: ET.Element, path: str) -> str:
    value = entry.findtext(path, default="", namespaces=NS)
    return " ".join(str(value or "").split())


class ArxivSource:
    name = "arxiv"

    def __init__(self, client: HttpClient, *, cache_ttl: int = 604800) -> None:
        self.client = client
        self.cache_ttl = cache_ttl

    def discover(
        self,
        topic: TopicConfig,
        since: date,
        until: date,
        max_results: int,
    ) -> list[SourceRecord]:
        if max_results <= 0:
            return []
        params: dict[str, Any] = {
            "search_query": build_search_query(topic),
            "start": 0,
            "max_results": min(max_results, 2000),
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
        try:
            text = self.client.get_text(BASE_URL, params=params, cache_ttl=self.cache_ttl)
        except HttpError as exc:
            logger.warning("arXiv query failed for %s: %s", topic.key, exc)
            return []
        return self.parse_feed(text, since=since, until=until)

    def parse_feed(
        self,
        xml_text: str,
        *,
        since: date | None = None,
        until: date | None = None,
    ) -> list[SourceRecord]:
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            logger.warning("arXiv returned invalid XML: %s", exc)
            return []

        records: list[SourceRecord] = []
        for entry in root.findall("a:entry", NS):
            id_url = _text(entry, "a:id")
            arxiv_id = _versionless(id_url.rsplit("/abs/", 1)[-1])
            title = _text(entry, "a:title")
            if not arxiv_id or not title:
                continue

            published = _text(entry, "a:published")
            published_date = published[:10] if published else ""
            if not published_date:
                continue
            try:
                parsed = date.fromisoformat(published_date)
            except ValueError:
                continue
            if since and parsed < since:
                continue
            if until and parsed > until:
                continue

            authors = [
                _text(author, "a:name")
                for author in entry.findall("a:author", NS)
                if _text(author, "a:name")
            ]
            summary = _text(entry, "a:summary")
            journal_ref = _text(entry, "arxiv:journal_ref")
            doi = _text(entry, "arxiv:doi")

            links: dict[str, str] = {"arXiv": f"https://arxiv.org/abs/{arxiv_id}"}
            if doi:
                links["Crossref"] = (
                    doi if doi.lower().startswith("http") else f"https://doi.org/{doi}"
                )

            records.append(
                SourceRecord(
                    source=self.name,
                    source_id=arxiv_id,
                    title=title,
                    authors=authors,
                    date=published_date,
                    venue=journal_ref or "arXiv",
                    links=links,
                    abstract=summary,
                    type="preprint",
                    retrieved_at=datetime.now(timezone.utc).isoformat(),
                    raw={"arxiv_id": arxiv_id, "doi": doi},
                )
            )
        return records
