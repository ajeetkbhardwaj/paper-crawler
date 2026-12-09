from __future__ import annotations

from paper_crawler.classify.rules import classify_record
from paper_crawler.config import TopicConfig
from paper_crawler.models.contract import Row
from paper_crawler.models.records import NormalizedRecord, SourceRecord
from paper_crawler.normalize.records import normalize_record
from paper_crawler.resolve.merge import merge_records, row_identity_keys


def _topic() -> TopicConfig:
    return TopicConfig(
        key="rag",
        title="RAG",
        about="x",
        repo="x/y",
        include=["retrieval-augmented", "RAG"],
        exclude=["recommender system"],
        venue_priors={"strong": ["ACL"], "medium": ["NeurIPS"]},
        classifier={"accept_threshold": 0.60},
    )


def _normalized(
    title: str = "Retrieval-Augmented Generation for Code",
    *,
    venue: str = "ACL",
    date: str = "2026-11-25",
    doi: str = "10.1234/abc",
    abstract: str = "Code: https://github.com/acme/rag",
) -> NormalizedRecord:
    record = SourceRecord(
        source="openalex",
        source_id="W123",
        title=title,
        authors=["Ada Lovelace"],
        date=date,
        venue=venue,
        links={"Crossref": f"https://doi.org/{doi}"},
        abstract=abstract,
    )
    normalized = normalize_record(record)
    assert normalized is not None
    return normalized


def test_classifier_accepts_phrase_and_venue_prior() -> None:
    hits = classify_record(_normalized(), [_topic()])  # type: ignore[arg-type]
    assert len(hits) == 1
    assert hits[0].topic == "rag"
    assert hits[0].score >= 0.60
    assert "retrieval-augmented" in hits[0].matches


def test_classifier_excludes_recommender_system() -> None:
    record = _normalized("Recommender System with Retrieval-Augmented Generation")
    assert classify_record(record, [_topic()]) == []  # type: ignore[arg-type]


def test_merge_updates_existing_row() -> None:
    existing = Row(
        title="Retrieval-Augmented Generation for Code",
        authors="A",
        date="2026-11-20",
        venue="arXiv",
        links={"Crossref": "https://doi.org/10.1234/abc"},
        code="",
        seen="2026-11-20",
    )
    result = merge_records([existing], [_normalized()], "2026-11-30")  # type: ignore[list-item]
    assert result.added == 0
    assert result.updated == 1
    assert result.unchanged == 0
    row = result.rows[0]
    assert row.code == "https://github.com/acme/rag"
    assert row.venue == "ACL"
    assert row.seen == "2026-11-30"
    assert "OpenAlex" not in row.links


def test_merge_adds_new_row() -> None:
    result = merge_records([], [_normalized()], "2026-11-30")  # type: ignore[list-item]
    assert result.added == 1
    assert result.rows[0].seen == "2026-11-30"
    assert "Crossref" in result.rows[0].links


def test_row_identity_keys_include_doi_and_title() -> None:
    row = Row(
        title="Retrieval-Augmented Generation for Code",
        authors="A",
        date="2026-11-20",
        venue="ACL",
        links={"Crossref": "https://doi.org/10.1234/abc"},
        code="",
        seen="2026-11-20",
    )
    keys = row_identity_keys(row)
    assert keys[0] == "doi:10.1234/abc"
    assert keys[1] == "title:retrieval augmented generation for code|2026"
