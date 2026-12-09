from __future__ import annotations

from paper_crawler.models.records import SourceRecord
from paper_crawler.normalize.records import (
    canonicalize_url,
    clean_title,
    make_title_key,
    normalize_record,
    parse_date,
)


def test_parse_date_precisions() -> None:
    assert parse_date("2026-11-30") == ("2026-11-30", "day")
    assert parse_date("2026-11") == ("2026-11", "month")
    assert parse_date("2026") == ("2026", "year")
    assert parse_date("November 2026") == ("2026-11", "month")
    assert parse_date("not a date") is None


def test_clean_title_and_key() -> None:
    assert clean_title('<b>"Graph RAG: A Survey."</b>') == "Graph RAG: A Survey"
    assert make_title_key("Graph-RAG: A Survey!") == "graph rag a survey"


def test_canonicalize_url_strips_tracking_and_git_suffix() -> None:
    url = canonicalize_url("https://GitHub.com/acme/repo.git?utm_source=x&tab=readme")
    assert url == "https://github.com/acme/repo?tab=readme"


def test_normalize_record_extracts_ids_and_code() -> None:
    record = SourceRecord(
        source="openalex",
        source_id="W123",
        title="<b>Retrieval-Augmented Generation for Code</b>",
        authors=["Ada Lovelace", "Alan Turing"],
        date="2026-11-25",
        venue="arXiv",
        links={
            "Crossref": "https://doi.org/10.1234/ABC.1",
            "arXiv": "https://arxiv.org/abs/2511.00001v2",
            "OpenAlex": "https://openalex.org/W123",
        },
        abstract="Code is at https://github.com/acme/rag-code.",
    )
    normalized = normalize_record(record)
    assert normalized is not None
    assert normalized.title == "Retrieval-Augmented Generation for Code"
    assert normalized.date == "2026-11-25"
    assert normalized.venue == "arXiv"
    assert normalized.code == "https://github.com/acme/rag-code"
    assert normalized.identifiers.doi == "10.1234/abc.1"
    assert normalized.identifiers.arxiv_id == "2511.00001"
    assert normalized.identifiers.openalex_id == "W123"
    assert normalized.identity_keys()[0] == "doi:10.1234/abc.1"
