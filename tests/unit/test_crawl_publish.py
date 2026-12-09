from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from paper_crawler.config import TopicConfig
from paper_crawler.crawl import crawl_dataset, load_dataset
from paper_crawler.models.records import SourceRecord
from paper_crawler.publish.local import publish_dataset


class _FakeSource:
    def __init__(self, records: list[SourceRecord]) -> None:
        self.records = records

    def discover(
        self,
        topic: TopicConfig,
        since: date,
        until: date,
        max_results: int,
    ) -> list[SourceRecord]:
        return self.records


def test_crawl_dataset_offline(tmp_path: Path, monkeypatch) -> None:
    record = SourceRecord(
        source="openalex",
        source_id="W123",
        title="Retrieval-Augmented Generation for Code",
        authors=["Ada Lovelace"],
        date="2026-11-25",
        venue="ACL",
        links={"Crossref": "https://doi.org/10.1234/abc"},
        abstract="Code: https://github.com/acme/rag",
    )
    monkeypatch.setattr(
        "paper_crawler.crawl._source",
        lambda name, client, settings: _FakeSource([record]),
    )
    data_dir = tmp_path / "data"
    report = crawl_dataset(
        data_dir,
        sources=["openalex"],
        max_per_topic=10,
        topic_keys=["rag"],
    )
    assert report["candidates"] == 1
    assert report["normalized"] == 1
    assert report["topics"]["rag"]["added"] == 1

    metas, rows = load_dataset(data_dir)
    assert len(metas) == 6
    rag = next(meta for meta in metas if meta.key == "rag")
    assert rag.count == 1
    assert rag.with_code == 1
    assert rows["rag"][0].code == "https://github.com/acme/rag"


def test_crawl_dry_run_with_seed_does_not_write(
    tmp_path: Path, legacy_dir: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        "paper_crawler.crawl._source",
        lambda name, client, settings: _FakeSource([]),
    )
    data_dir = tmp_path / "data"
    report = crawl_dataset(
        data_dir,
        sources=["openalex"],
        topic_keys=["rag"],
        seed_from=legacy_dir,
        dry_run=True,
    )
    assert report["topics"]["rag"]["incoming"] == 0
    assert not data_dir.exists()


def test_publish_copy_only(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "topics.json").write_text(json.dumps([{"key": "rag"}]), encoding="utf-8")
    (src / "rag.json").write_text(json.dumps({"key": "rag", "papers": []}), encoding="utf-8")
    repo = tmp_path / "repo"
    report = publish_dataset(src, repo_path=repo, commit=False)
    assert report["copied"] == ["topics.json", "rag.json"]
    assert (repo / "public/data/topics.json").exists()
    assert (repo / "public/data/rag.json").exists()


def test_publish_dry_run_does_not_copy(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "topics.json").write_text(json.dumps([{"key": "rag"}]), encoding="utf-8")
    (src / "rag.json").write_text(json.dumps({"key": "rag", "papers": []}), encoding="utf-8")
    repo = tmp_path / "repo"
    report = publish_dataset(src, repo_path=repo, dry_run=True)
    assert report["would_commit"] is True
    assert not repo.exists()
