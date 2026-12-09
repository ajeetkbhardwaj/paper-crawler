from __future__ import annotations

from paper_crawler.emit.contract import (
    counts_from_sequences,
    ordered_links,
    sort_rows,
    to_row,
    topic_counts,
)
from paper_crawler.models.contract import Row


def _row(title: str, date: str, code: str = "", seen: str = "2026-11-30") -> Row:
    return Row(
        title=title,
        authors="A",
        date=date,
        venue="arXiv",
        links={"arXiv": "https://arxiv.org/abs/2501.00001"},
        code=code,
        seen=seen,
    )


def test_ordered_links_priority() -> None:
    links = {"Zenith": "https://z", "OpenAlex": "https://o", "Crossref": "https://c"}
    assert list(ordered_links(links)) == ["Crossref", "OpenAlex", "Zenith"]


def test_to_row_reorders_links() -> None:
    row = Row(
        title="T",
        authors="A",
        date="2026-01-01",
        venue="arXiv",
        links={"OpenAlex": "https://o", "Crossref": "https://c"},
        code="",
        seen="2026-01-02",
    )
    out = to_row(row)
    assert list(out[4]) == ["Crossref", "OpenAlex"]


def test_to_row_padding() -> None:
    row = Row("T", "A", "2026-01-01", "arXiv", {}, "", "2026-01-02")
    assert len(to_row(row)) == 7

    row_also = Row("T", "A", "2026-01-01", "arXiv", {}, "", "2026-01-02", also=[("X", "https://x")])
    assert len(to_row(row_also)) == 8

    row_both = Row(
        "T",
        "A",
        "2026-01-01",
        "arXiv",
        {},
        "",
        "2026-01-02",
        also=[("X", "https://x")],
        first="2025-01-01",
    )
    assert len(to_row(row_both)) == 9

    row_first = Row("T", "A", "2026-01-01", "arXiv", {}, "", "2026-01-02", first="2025-01-01")
    seq = to_row(row_first)
    assert len(seq) == 9 and seq[7] == []


def test_sort_rows_date_desc_then_title() -> None:
    rows = [
        _row("b", "2026-01-01"),
        _row("a", "2026-01-02"),
        _row("a", "2026-01-01"),
    ]
    assert [r.title for r in sort_rows(rows)] == ["a", "a", "b"]


def test_topic_counts() -> None:
    rows = [
        _row("old", "2026-10-01", code="https://github.com/x/y", seen="2026-10-01"),
        _row("new", "2026-11-25", seen="2026-11-25"),
        _row(
            "aggregator",
            "2026-11-25",
            code="https://www.catalyzex.com/paper/x/code",
            seen="2026-11-25",
        ),
    ]
    counts = topic_counts(rows, updated="2026-11-30")
    assert counts == {"count": 3, "with_code": 1, "new_30d": 2, "updated": "2026-11-30"}


def test_counts_from_sequences_matches() -> None:
    rows = [_row("x", "2026-11-25").to_sequence(), _row("y", "2026-01-01").to_sequence()]
    assert counts_from_sequences(rows, updated="2026-11-30") == topic_counts(
        [_row("x", "2026-11-25"), _row("y", "2026-01-01")], updated="2026-11-30"
    )
