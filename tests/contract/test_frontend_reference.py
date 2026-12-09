from __future__ import annotations

import json
from pathlib import Path

from paper_crawler.contract.compat import (
    extract_ids,
    generate_paper_id,
    kind_of,
    year_of,
)

KINDS = {"published", "preprint", "other"}


def test_emitted_rows_satisfy_frontend_expectations(legacy_dir: Path) -> None:
    topics = json.loads((legacy_dir / "topics.json").read_text(encoding="utf-8"))
    for meta in topics:
        key = meta["key"]
        papers = json.loads((legacy_dir / f"{key}.json").read_text(encoding="utf-8"))["papers"]
        for row in papers:
            title, _authors, date, venue, links, _code, _seen = row[:7]
            ids = extract_ids(links)
            paper_id = generate_paper_id(title, date, venue, ids)
            assert paper_id, f"{key}: empty id for {title!r}"
            assert year_of(date) == date[:4]
            assert kind_of(venue) in KINDS


def test_repository_venue_is_other(legacy_dir: Path) -> None:
    papers = json.loads((legacy_dir / "agent_cdn.json").read_text(encoding="utf-8"))["papers"]
    zenodo = [r for r in papers if r[3] == "Zenodo"]
    assert zenodo, "expected at least one Zenodo row in the agent_cdn fixture"
    assert all(kind_of(r[3]) == "other" for r in zenodo)
