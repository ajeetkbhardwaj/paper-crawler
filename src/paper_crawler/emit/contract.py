"""CanonicalPaper/Row -> wire emission helpers (plan/08 §2-3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from ..models.contract import LABEL_PRIORITY, Row


def ordered_links(links: dict[str, str]) -> dict[str, str]:
    """Order link labels by canonical priority, then any extras in input order."""
    ordered: dict[str, str] = {}
    for label in LABEL_PRIORITY:
        if label in links:
            ordered[label] = links[label]
    for label, url in links.items():
        if label not in ordered:
            ordered[label] = url
    return ordered


def to_row(row: Row) -> list[Any]:
    seq = row.to_sequence()
    seq[4] = ordered_links(seq[4])
    return seq


def date_key(value: str) -> str:
    """Zero-pad a YYYY[ -MM[ -DD]] string to a comparable full date (comparison only)."""
    parts = (value or "").split("-")
    year = parts[0] if parts and parts[0] else "0000"
    month = parts[1] if len(parts) > 1 and parts[1] else "01"
    day = parts[2] if len(parts) > 2 and parts[2] else "01"
    return f"{year.zfill(4)}-{month.zfill(2)}-{day.zfill(2)}"


def _ordinal(value: str) -> int:
    try:
        year, month, day = (int(p) for p in date_key(value).split("-"))
        return date(year, month, day).toordinal()
    except (ValueError, TypeError):
        return 0


def sort_rows(rows: Sequence[Row]) -> list[Row]:
    """Date descending, then title ascending, then rows with code first."""
    return sorted(
        rows,
        key=lambda r: (-_ordinal(r.date), r.title.lower(), 0 if r.code else 1),
    )


def topic_counts(rows: Sequence[Row], updated: str | None = None) -> dict[str, Any]:
    seen_values = [r.seen for r in rows if r.seen]
    resolved_updated = updated or (max(seen_values) if seen_values else date.today().isoformat())
    cutoff = (date.fromisoformat(resolved_updated) - timedelta(days=30)).isoformat()
    return {
        "count": len(rows),
        "with_code": sum(1 for r in rows if "github.com" in r.code.lower()),
        "new_30d": sum(1 for r in rows if r.seen and r.seen >= cutoff),
        "updated": resolved_updated,
    }


def counts_from_sequences(
    papers: Sequence[Sequence[Any]], updated: str | None = None
) -> dict[str, Any]:
    """Counts computed directly from raw Row arrays (used by validation)."""
    seen_values: list[str] = []
    with_code = 0
    new_30d = 0
    cutoff = ""
    for seq in papers:
        if not isinstance(seq, (list, tuple)) or len(seq) < 7:
            continue
        code = seq[5]
        if isinstance(code, str) and "github.com" in code.lower():
            with_code += 1
        if isinstance(seq[6], str) and seq[6]:
            seen_values.append(seq[6])

    resolved_updated = updated or (max(seen_values) if seen_values else "")
    if resolved_updated:
        cutoff = (date.fromisoformat(resolved_updated) - timedelta(days=30)).isoformat()

    for seq in papers:
        if not isinstance(seq, (list, tuple)) or len(seq) < 7:
            continue
        if cutoff and isinstance(seq[6], str) and seq[6] >= cutoff:
            new_30d += 1

    return {
        "count": len(papers),
        "with_code": with_code,
        "new_30d": new_30d,
        "updated": resolved_updated,
    }
