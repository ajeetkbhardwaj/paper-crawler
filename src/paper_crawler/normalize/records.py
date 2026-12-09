"""Normalization of source records into the internal canonical-ish shape."""

from __future__ import annotations

import html
import re
import unicodedata
from datetime import date, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..contract.compat import extract_ids, venue_family
from ..emit.contract import date_key
from ..models.records import Identifiers, NormalizedRecord, SourceRecord

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_GITHUB_RE = re.compile(
    r"https?://(?:www\.)?github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?",
    re.IGNORECASE,
)
_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "fbclid",
    "gclid",
}


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = _TAG_RE.sub(" ", text)
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\ufeff", "").replace("\u200b", "")
    return _WS_RE.sub(" ", text).strip()


def clean_title(value: Any) -> str:
    title = clean_text(value)
    if not title:
        return ""
    # Strip balanced outer quotes/brackets commonly found in publisher metadata.
    pairs = [('"', '"'), ("“", "”"), ("[", "]"), ("《", "》")]
    for left, right in pairs:
        if len(title) >= 2 and title.startswith(left) and title.endswith(right):
            title = title[1:-1].strip()
    title = title.rstrip(".")
    return title


def make_title_key(title: str) -> str:
    lowered = unicodedata.normalize("NFKD", title.lower())
    lowered = "".join(ch for ch in lowered if not unicodedata.combining(ch))
    lowered = re.sub(r"[^a-z0-9]+", " ", lowered)
    return _WS_RE.sub(" ", lowered).strip()


def make_author_key(author: str) -> str:
    lowered = unicodedata.normalize("NFKD", author.lower())
    lowered = "".join(ch for ch in lowered if not unicodedata.combining(ch))
    lowered = re.sub(r"[^a-z0-9]+", " ", lowered)
    return _WS_RE.sub(" ", lowered).strip()


def normalize_author(value: Any) -> str:
    if isinstance(value, dict):
        given = str(value.get("given") or value.get("given_name") or "").strip()
        family = str(value.get("family") or value.get("family_name") or "").strip()
        if given or family:
            value = f"{given} {family}".strip()
        else:
            value = str(value.get("display_name") or value.get("name") or "")
    text = clean_text(value)
    text = re.sub(r"\s+(?:Jr\.?|Sr\.?|II|III|IV)$", "", text, flags=re.IGNORECASE)
    return text.strip(" ,;")


def normalize_authors(values: Any) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = re.split(r"\s*(?:;|\band\b)\s*", values)
    if not isinstance(values, (list, tuple)):
        values = [values]
    out: list[str] = []
    seen: set[str] = set()
    for item in values:
        name = normalize_author(item)
        if not name:
            continue
        key = make_author_key(name)
        if key and key not in seen:
            seen.add(key)
            out.append(name)
    return out


def _valid_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_date(value: Any) -> tuple[str, str] | None:
    """Return ``(wire_date, precision)`` or None. Precision: year/month/day."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat(), "day"
    if isinstance(value, date):
        return value.isoformat(), "day"

    text = str(value).strip()
    if not text:
        return None
    text = text.replace("Z", "+00:00")

    # ISO date/datetime with optional timezone.
    try:
        dt = datetime.fromisoformat(text)
        return dt.date().isoformat(), "day"
    except ValueError:
        pass

    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$", text)
    if m:
        parsed = _valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if parsed:
            return parsed.isoformat(), "day"
        return None

    m = re.match(r"^(\d{4})[-/.](\d{1,2})$", text)
    if m:
        parsed = _valid_date(int(m.group(1)), int(m.group(2)), 1)
        if parsed:
            return f"{parsed.year:04d}-{parsed.month:02d}", "month"
        return None

    m = re.match(r"^(\d{4})$", text)
    if m:
        return f"{int(m.group(1)):04d}", "year"

    m = re.match(r"^([A-Za-z]{3,9})[,\s]+(\d{4})$", text)
    if m and m.group(1).lower() in _MONTHS:
        return f"{int(m.group(2)):04d}-{_MONTHS[m.group(1).lower()]:02d}", "month"

    m = re.match(r"^(\d{1,2})[,\s]+([A-Za-z]{3,9})[,\s]+(\d{4})$", text)
    if m and m.group(2).lower() in _MONTHS:
        parsed = _valid_date(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)))
        if parsed:
            return parsed.isoformat(), "day"

    return None


def normalize_venue(value: Any, aliases: dict[str, str] | None = None) -> str:
    venue = clean_text(value)
    if not venue:
        return ""
    aliases = aliases or {}
    lowered = venue.lower()
    for source, target in aliases.items():
        if source.lower() == lowered:
            return str(target)
    if lowered == "arxiv":
        return "arXiv"
    return venue.rstrip(".")


def canonicalize_url(value: Any) -> str:
    url = str(value or "").strip()
    if not url:
        return ""
    if url.startswith("www."):
        url = "https://" + url
    if url.startswith("//"):
        url = "https:" + url
    if not re.match(r"^https?://", url, re.IGNORECASE):
        return ""
    parts = urlsplit(url)
    query = [
        (key, val)
        for key, val in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in _TRACKING_PARAMS
    ]
    path = parts.path
    host = parts.netloc.lower()
    if host in {"github.com", "www.github.com"}:
        host = "github.com"
        path = path.rstrip("/")
        if path.endswith(".git"):
            path = path[:-4]
        path = path.rstrip(".,;")
    return urlunsplit((parts.scheme.lower(), host, path, urlencode(query), ""))


def extract_github_url(text: str) -> str:
    m = _GITHUB_RE.search(text or "")
    if not m:
        return ""
    return canonicalize_url(m.group(0))


def normalize_links(links: dict[str, Any] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw_label, raw_url in (links or {}).items():
        label = str(raw_label).strip()
        if label.lower() == "semanticscholar":
            label = "Semantic Scholar"
        if not label:
            continue
        url = canonicalize_url(raw_url)
        if not url:
            continue
        out.setdefault(label, url)
    return out


def _normalize_doi(value: Any) -> str:
    doi = str(value or "").strip()
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi, flags=re.IGNORECASE)
    doi = doi.rstrip(".,;")
    return doi.lower() if re.match(r"^10\.\d{4,9}/\S+$", doi) else ""


def _normalize_arxiv(value: Any) -> str:
    arxiv_id = str(value or "").strip()
    arxiv_id = re.sub(r"^https?://arxiv\.org/(?:abs|pdf)/", "", arxiv_id, flags=re.IGNORECASE)
    arxiv_id = re.sub(r"v\d+$", "", arxiv_id)
    return arxiv_id if arxiv_id else ""


def extract_identifiers(
    record: SourceRecord,
    links: dict[str, str],
) -> Identifiers:
    ids = extract_ids(links)
    raw = record.raw or {}
    doi = _normalize_doi(raw.get("doi")) or _normalize_doi(ids.get("doi")) or ""
    arxiv_id = _normalize_arxiv(raw.get("arxiv_id")) or ids.get("arxiv_id") or ""
    openalex_id = ids.get("openalex_id") or ""
    if not openalex_id and record.source == "openalex" and record.source_id.startswith("W"):
        openalex_id = record.source_id
    s2_id = ids.get("s2_id") or ""
    dblp_key = ids.get("dblp_key") or ""
    openreview_id = str(raw.get("openreview_id") or ids.get("openreview_id") or "")
    return Identifiers(
        doi=doi or None,
        arxiv_id=arxiv_id or None,
        openalex_id=openalex_id or None,
        s2_id=s2_id or None,
        dblp_key=dblp_key or None,
        openreview_id=openreview_id or None,
    )


def normalize_record(
    record: SourceRecord,
    aliases: dict[str, str] | None = None,
) -> NormalizedRecord | None:
    title = clean_title(record.title)
    title_key = make_title_key(title)
    if not title or not title_key:
        return None

    parsed = parse_date(record.date)
    if parsed is None:
        return None
    date_value, precision = parsed

    authors = normalize_authors(record.authors)
    venue = normalize_venue(record.venue, aliases)
    links = normalize_links(record.links)
    abstract = clean_text(record.abstract)

    code = canonicalize_url(record.code)
    if "github.com" not in code.lower():
        code = extract_github_url(f"{record.abstract} {record.title}")
    if code and "github.com" not in code.lower():
        code = ""

    first: str | None = None
    if record.first:
        parsed_first = parse_date(record.first)
        if parsed_first and date_key(parsed_first[0]) <= date_key(date_value):
            first = parsed_first[0]

    identifiers = extract_identifiers(record, links)
    return NormalizedRecord(
        source=record.source,
        source_id=record.source_id,
        title=title,
        title_key=title_key,
        authors=authors,
        authors_key=[make_author_key(a) for a in authors],
        date=date_value,
        date_precision=precision,
        venue=venue,
        venue_family=venue_family(venue),
        links=links,
        code=code,
        abstract=abstract,
        citations=int(record.citations or 0),
        type=record.type,
        first=first,
        identifiers=identifiers,
        raw=record.raw,
    )
