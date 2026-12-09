from __future__ import annotations

import pytest

from paper_crawler.models.contract import ContractError, Row, TopicFile, TopicMeta


def _row(length: int) -> list:
    base = [
        "A Study of Things",
        "Ada Lovelace, Alan Turing",
        "2026-01-02",
        "arXiv",
        {"arXiv": "https://arxiv.org/abs/2501.00001"},
        "",
        "2026-01-03",
    ]
    if length == 7:
        return base
    if length == 8:
        return base + [[["Crossref", "https://doi.org/10.1000/x"]]]
    return base + [[["Crossref", "https://doi.org/10.1000/x"]], "2025-01-01"]


@pytest.mark.parametrize("length", [7, 8, 9])
def test_row_roundtrip(length: int) -> None:
    seq = _row(length)
    assert Row.from_sequence(seq).to_sequence() == seq


@pytest.mark.parametrize("length", [6, 10])
def test_row_rejects_bad_length(length: int) -> None:
    with pytest.raises(ContractError):
        Row.from_sequence(["x"] * length)


def test_row_rejects_bad_links() -> None:
    seq = _row(7)
    seq[4] = ["not", "a", "dict"]
    with pytest.raises(ContractError):
        Row.from_sequence(seq)


def test_topic_file_roundtrip() -> None:
    payload = {"key": "demo", "papers": [_row(7), _row(9)]}
    assert TopicFile.from_dict(payload).to_dict() == payload


def test_topic_meta_field_order() -> None:
    meta = TopicMeta(
        key="demo",
        title="Demo",
        about="about",
        count=1,
        with_code=1,
        new_30d=1,
        repo="owner/repo",
        updated="2026-11-30",
    )
    assert list(meta.to_dict().keys()) == [
        "key",
        "title",
        "about",
        "count",
        "with_code",
        "new_30d",
        "repo",
        "updated",
    ]
