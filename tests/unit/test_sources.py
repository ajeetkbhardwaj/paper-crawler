from __future__ import annotations

from datetime import date
from typing import Any

from paper_crawler.config import TopicConfig
from paper_crawler.sources.arxiv import ArxivSource, build_search_query
from paper_crawler.sources.openalex import OpenAlexSource, reconstruct_abstract


class _FakeClient:
    mailto = ""


def test_reconstruct_abstract() -> None:
    inverted = {"Retrieval": [0], "augmented": [1], "generation": [2]}
    assert reconstruct_abstract(inverted) == "Retrieval augmented generation"
    assert reconstruct_abstract(None) == ""


def test_openalex_parse_work() -> None:
    source = OpenAlexSource(_FakeClient())  # type: ignore[arg-type]
    work: dict[str, Any] = {
        "id": "https://openalex.org/W123",
        "doi": "https://doi.org/10.1234/abc",
        "title": "Retrieval-Augmented Generation",
        "publication_date": "2026-11-20",
        "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
        "primary_location": {
            "landing_page_url": "https://publisher.example/paper",
            "source": {"display_name": "ACL"},
        },
        "locations": [
            {
                "landing_page_url": "https://arxiv.org/abs/2511.00001",
                "pdf_url": "https://arxiv.org/pdf/2511.00001",
            },
            {"landing_page_url": "https://github.com/acme/rag"},
        ],
        "type": "article",
        "cited_by_count": 12,
        "abstract_inverted_index": {"Graph": [0], "RAG": [1]},
    }
    record = source.parse_work(work)
    assert record is not None
    assert record.source_id == "W123"
    assert record.title == "Retrieval-Augmented Generation"
    assert record.authors == ["Ada Lovelace"]
    assert record.venue == "ACL"
    assert record.links["Crossref"] == "https://doi.org/10.1234/abc"
    assert record.links["OpenAlex"] == "https://openalex.org/W123"
    assert record.links["arXiv"] == "https://arxiv.org/abs/2511.00001"
    assert record.code == "https://github.com/acme/rag"
    assert record.abstract == "Graph RAG"


def test_build_arxiv_query() -> None:
    topic = TopicConfig(
        key="rag",
        title="RAG",
        about="x",
        repo="x/y",
        include=["retrieval-augmented generation"],
        discovery={
            "arxiv": {
                "categories": ["cs.CL", "cs.IR"],
                "queries": ['abs:"GraphRAG"'],
            }
        },
    )
    query = build_search_query(topic)
    assert 'abs:"GraphRAG"' in query
    assert "cat:cs.CL" in query
    assert "cat:cs.IR" in query


def test_arxiv_parse_feed() -> None:
    xml = """<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom"
          xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry>
        <id>http://arxiv.org/abs/2511.00001v2</id>
        <title>Graph RAG for Code</title>
        <published>2026-11-20T10:00:00Z</published>
        <summary>We present a system.</summary>
        <author><name>Ada Lovelace</name></author>
        <arxiv:doi>10.1234/abc</arxiv:doi>
        <arxiv:journal_ref>ACL 2026</arxiv:journal_ref>
      </entry>
    </feed>
    """
    source = ArxivSource(_FakeClient())  # type: ignore[arg-type]
    records = source.parse_feed(xml, since=date(2026, 11, 19), until=date(2026, 11, 21))
    assert len(records) == 1
    record = records[0]
    assert record.source_id == "2511.00001"
    assert record.date == "2026-11-20"
    assert record.venue == "ACL 2026"
    assert record.links["arXiv"] == "https://arxiv.org/abs/2511.00001"
    assert record.links["Crossref"] == "https://doi.org/10.1234/abc"
    assert source.parse_feed(xml, since=date(2026, 11, 21)) == []
