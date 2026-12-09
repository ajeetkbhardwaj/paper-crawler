from __future__ import annotations

import copy
import json
from pathlib import Path

from paper_crawler.validate.invariants import validate_dataset, validate_row


def _load(legacy_dir: Path, name: str):
    return json.loads((legacy_dir / name).read_text(encoding="utf-8"))


def test_fixture_dataset_is_valid(legacy_dir: Path) -> None:
    assert validate_dataset(legacy_dir) == []


def test_empty_title_is_reported() -> None:
    row = ["", "A", "2026-01-01", "arXiv", {}, "", "2026-01-02"]
    errors = validate_row(row)
    assert any("title" in e for e in errors)


def test_bad_date_is_reported() -> None:
    row = ["T", "A", "2026-13-40", "arXiv", {}, "", "2026-01-02"]
    assert any("date" in e for e in validate_row(row))


def test_unknown_label_strict_vs_lenient() -> None:
    row = ["T", "A", "2026-01-01", "arXiv", {"Mystery": "https://x"}, "", "2026-01-02"]
    assert any("unknown link label" in e for e in validate_row(row, strict_labels=True))
    assert validate_row(row, strict_labels=False) == []


def test_partial_first_date_is_valid() -> None:
    row = ["T", "A", "2025-01-01", "arXiv", {}, "", "2026-01-02", [], "2024-06"]
    assert validate_row(row) == []


def test_strict_limits_toggle() -> None:
    row = ["T" * 1001, "A", "2026-01-01", "V" * 301, {}, "", "2026-01-02"]
    assert validate_row(row, strict_limits=True)
    assert validate_row(row, strict_limits=False) == []


def test_first_after_date_is_reported() -> None:
    row = [
        "T",
        "A",
        "2025-01-01",
        "arXiv",
        {},
        "",
        "2026-01-02",
        [],
        "2025-06-01",
    ]
    assert any("first" in e for e in validate_row(row))


def test_duplicate_rows_are_reported(legacy_dir: Path, tmp_path: Path) -> None:
    topics = _load(legacy_dir, "topics.json")
    key = topics[0]["key"]
    papers = _load(legacy_dir, f"{key}.json")["papers"]
    doubled = copy.deepcopy(papers) + [copy.deepcopy(papers[0])]

    dataset = tmp_path / "data"
    dataset.mkdir()
    (dataset / "topics.json").write_text(json.dumps(topics), encoding="utf-8")
    for meta in topics:
        payload = _load(legacy_dir, f"{meta['key']}.json")
        if meta["key"] == key:
            payload = {"key": key, "papers": doubled}
        (dataset / f"{meta['key']}.json").write_text(json.dumps(payload), encoding="utf-8")

    errors = validate_dataset(dataset)
    assert any("duplicate row" in e for e in errors)


def test_count_mismatch_is_reported(legacy_dir: Path, tmp_path: Path) -> None:
    topics = _load(legacy_dir, "topics.json")
    topics[0]["count"] = topics[0]["count"] + 1

    dataset = tmp_path / "data"
    dataset.mkdir()
    (dataset / "topics.json").write_text(json.dumps(topics), encoding="utf-8")
    for meta in topics:
        payload = _load(legacy_dir, f"{meta['key']}.json")
        (dataset / f"{meta['key']}.json").write_text(json.dumps(payload), encoding="utf-8")

    errors = validate_dataset(dataset)
    assert any("count" in e for e in errors)
