"""OpenAlex discovery adapter (no API key required)."""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

from ..config import TopicConfig
from ..http.client import HttpClient, HttpError
from ..models.records import SourceRecord

logger = logging.getLogger(__name__)

BASE_URL = "https://api.openalex.org"
SELECT_FIELDS = (
    "id,doi,ids,display_name,title,authorships,publication_date,publication_year,"
    "primary_location,locations,type,cited_by_count,abstract_inverted_index,open_access"
)


def reconstruct_abstract(inverted: dict[str, list[int]] | None) -> str:
    if not inverted:
        return ""
    positioned: list[tuple[int, str]] = []
    for word, positions in inverted.items():
        for position in positions or []:
            positioned.append((int(position), str(word)))
    positioned.sort(key=lambda item: item[0])
    return " ".join(word for _, word in positioned)


def _doi_url(value: Any) -> str:
    doi = str(value or "").strip()
    if not doi:
        return ""
    if doi.lower().startswith("http"):
        return doi
    return f"https://doi.org/{doi}"


def _work_id(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return text.rstrip("/").rsplit("/", 1)[-1]


def _arxiv_url(locations: list[dict[str, Any]]) -> str:
    for location in locations:
        for key in ("landing_page_url", "pdf_url"):
            url = str(location.get(key) or "")
            if "arxiv.org" in url.lower():
                return url
    return ""


class OpenAlexSource:
    name = "openalex"

    def __init__(self, client: HttpClient, *, cache_ttl: int = 86400) -> None:
        self.client = client
        self.cache_ttl = cache_ttl

    def discover(
        self,
        topic: TopicConfig,
        since: date,
        until: date,
        max_results: int,
    ) -> list[SourceRecord]:
        discovery = (topic.discovery or {}).get("openalex") or {}
        queries = [str(q) for q in (discovery.get("search") or []) if str(q).strip()]
        if not queries:
            queries = [topic.title]
        if max_results <= 0:
            return []

        per_query = max(1, max_results // max(1, len(queries)))
        records: list[SourceRecord] = []
        seen: set[str] = set()

        for query in queries:
            if len(records) >= max_results:
                break
            remaining_for_query = min(per_query, max_results - len(records))
            fetched = 0
            cursor = "*"
            while fetched < remaining_for_query:
                page_size = min(200, remaining_for_query - fetched)
                params: dict[str, Any] = {
                    "search": query,
                    "filter": (
                        f"from_publication_date:{since.isoformat()},"
                        f"to_publication_date:{until.isoformat()}"
                    ),
                    "per-page": page_size,
                    "cursor": cursor,
                    "select": SELECT_FIELDS,
                }
                if self.client.mailto:
                    params["mailto"] = self.client.mailto
                try:
                    payload = self.client.get_json(
                        f"{BASE_URL}/works", params=params, cache_ttl=self.cache_ttl
                    )
                except HttpError as exc:
                    logger.warning("OpenAlex query failed for %r: %s", query, exc)
                    break

                results = payload.get("results") or []
                if not results:
                    break
                for work in results:
                    record = self.parse_work(work)
                    if record is None or record.source_id in seen:
                        continue
                    seen.add(record.source_id)
                    records.append(record)
                    fetched += 1
                    if len(records) >= max_results:
                        break

                next_cursor = (payload.get("meta") or {}).get("next_cursor")
                if not next_cursor or len(records) >= max_results:
                    break
                cursor = str(next_cursor)

        return records

    def parse_work(self, work: dict[str, Any]) -> SourceRecord | None:
        work_id = _work_id(work.get("id"))
        title = str(work.get("title") or work.get("display_name") or "").strip()
        if not work_id or not title:
            return None

        publication_date = work.get("publication_date") or work.get("publication_year")
        if not publication_date:
            return None

        authors: list[str] = []
        for authorship in work.get("authorships") or []:
            author = (authorship or {}).get("author") or {}
            name = str(
                author.get("display_name") or authorship.get("raw_author_name") or ""
            ).strip()
            if name:
                authors.append(name)

        primary = work.get("primary_location") or {}
        source = primary.get("source") or {}
        venue = str(source.get("display_name") or "").strip()

        links: dict[str, str] = {"OpenAlex": f"https://openalex.org/{work_id}"}
        doi_url = _doi_url(work.get("doi"))
        if doi_url:
            links["Crossref"] = doi_url

        locations = [loc for loc in (work.get("locations") or []) if isinstance(loc, dict)]
        arxiv_url = _arxiv_url(locations)
        if arxiv_url:
            links["arXiv"] = arxiv_url

        landing = str(primary.get("landing_page_url") or "").strip()
        if landing and not any(landing == url for url in links.values()):
            links["Publisher"] = landing

        code = ""
        for location in locations:
            for key in ("landing_page_url", "pdf_url"):
                url = str(location.get(key) or "")
                if "github.com" in url.lower():
                    code = url
                    break
            if code:
                break

        abstract = reconstruct_abstract(work.get("abstract_inverted_index"))
        return SourceRecord(
            source=self.name,
            source_id=work_id,
            title=title,
            authors=authors,
            date=str(publication_date),
            venue=venue,
            links=links,
            code=code,
            abstract=abstract,
            citations=int(work.get("cited_by_count") or 0),
            type=str(work.get("type") or "") or None,
            retrieved_at=datetime.now(timezone.utc).isoformat(),
            raw={"openalex_id": work_id, "doi": str(work.get("doi") or "")},
        )
