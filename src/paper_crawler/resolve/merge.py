"""De-duplicate and merge normalized records into existing topic rows."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..contract.compat import extract_ids
from ..emit.contract import date_key, sort_rows
from ..models.contract import HTML_RE, Row
from ..models.records import NormalizedRecord
from ..normalize.records import make_title_key

_ID_KEY_MAP = {
    "doi": "doi",
    "arxiv_id": "arxiv",
    "openalex_id": "openalex",
    "s2_id": "s2",
    "dblp_key": "dblp",
    "openreview_id": "openreview",
}


@dataclass
class MergeResult:
    rows: list[Row]
    added: int
    updated: int
    unchanged: int


def row_identity_keys(row: Row) -> list[str]:
    keys: list[str] = []
    for name, value in extract_ids(row.links).items():
        prefix = _ID_KEY_MAP.get(name)
        if prefix and value:
            keys.append(f"{prefix}:{value.lower() if prefix == 'doi' else value}")
    title_key = make_title_key(row.title)
    if title_key:
        keys.append(f"title:{title_key}|{row.date[:4]}")
    return keys


def record_identity_keys(record: NormalizedRecord) -> list[str]:
    return record.identity_keys()


def _join_authors(value: str | list[str]) -> str:
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value or "")


def row_from_record(record: NormalizedRecord, run_date: str) -> Row:
    return Row(
        title=record.title,
        authors=", ".join(record.authors),
        date=record.date,
        venue=record.venue,
        links=dict(record.links),
        code=record.code,
        seen=run_date,
        also=None,
        first=record.first,
    )


def _merge_links(existing: Row, incoming: Row) -> bool:
    changed = False
    for label, url in incoming.links.items():
        current = existing.links.get(label)
        if not current:
            existing.links[label] = url
            changed = True
        elif label == "Crossref" and "doi.org" not in current and "doi.org" in url:
            existing.links[label] = url
            changed = True
    return changed


def _merge_code(existing: Row, incoming: Row) -> bool:
    if not existing.code and incoming.code:
        existing.code = incoming.code
        return True
    if (
        existing.code
        and incoming.code
        and "github.com" in incoming.code.lower()
        and "github.com" not in existing.code.lower()
    ):
        existing.code = incoming.code
        return True
    return False


def merge_row(existing: Row, incoming: Row, run_date: str) -> bool:
    changed = False

    if not existing.title or (
        HTML_RE.search(existing.title) and not HTML_RE.search(incoming.title)
    ):
        if existing.title != incoming.title:
            existing.title = incoming.title
            changed = True

    existing_authors = _join_authors(existing.authors)
    incoming_authors = _join_authors(incoming.authors)
    if len(incoming_authors) > len(existing_authors) and incoming_authors != existing_authors:
        existing.authors = incoming.authors
        changed = True

    # Prefer a published venue/date over a preprint, and a more precise date.
    if existing.venue == "arXiv" and incoming.venue not in ("", "arXiv"):
        if incoming.venue != existing.venue:
            existing.venue = incoming.venue
            changed = True
        if incoming.date != existing.date:
            existing.date = incoming.date
            changed = True
    elif not existing.date and incoming.date:
        existing.date = incoming.date
        changed = True
    elif (
        len(incoming.date) > len(existing.date)
        and incoming.date[:4] == existing.date[:4]
        and existing.venue == incoming.venue
        and incoming.date != existing.date
    ):
        existing.date = incoming.date
        changed = True

    if _merge_links(existing, incoming):
        changed = True
    if _merge_code(existing, incoming):
        changed = True

    if incoming.first and (
        not existing.first or date_key(incoming.first) < date_key(existing.first)
    ):
        if existing.first != incoming.first:
            existing.first = incoming.first
            changed = True

    if incoming.also:
        current = {(label, url) for label, url in (existing.also or [])}
        merged = list(existing.also or [])
        for label, url in incoming.also:
            if (label, url) not in current:
                merged.append((label, url))
                current.add((label, url))
                changed = True
        existing.also = merged or None

    if changed:
        existing.seen = run_date
    return changed


def merge_records(
    existing_rows: list[Row],
    new_records: list[NormalizedRecord],
    run_date: str,
) -> MergeResult:
    rows = list(existing_rows)
    index: dict[str, int] = {}
    for position, row in enumerate(rows):
        for key in row_identity_keys(row):
            index.setdefault(key, position)

    added = updated = unchanged = 0
    for record in new_records:
        keys = record_identity_keys(record)
        match = next((index[key] for key in keys if key in index), None)
        incoming = row_from_record(record, run_date)

        if match is None:
            rows.append(incoming)
            position = len(rows) - 1
            for key in keys:
                index.setdefault(key, position)
            added += 1
            continue

        existing = rows[match]
        if merge_row(existing, incoming, run_date):
            updated += 1
        else:
            unchanged += 1
        for key in keys:
            index.setdefault(key, match)

    return MergeResult(rows=sort_rows(rows), added=added, updated=updated, unchanged=unchanged)


def rows_equal(left: Row, right: Row) -> bool:
    return left.to_sequence() == right.to_sequence()


def summarize_rows(rows: list[Row]) -> list[dict[str, Any]]:
    return [
        {
            "title": row.title,
            "date": row.date,
            "venue": row.venue,
            "code": row.code,
        }
        for row in rows
    ]
