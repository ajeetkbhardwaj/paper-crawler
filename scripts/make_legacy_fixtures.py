#!/usr/bin/env python3
"""Build small, representative legacy fixtures from the shipped dataset.

Usage:
    python scripts/make_legacy_fixtures.py \
        --src /Users/ajeetkumar/Desktop/GitHub/papers/public/data \
        --out tests/fixtures/legacy
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from paper_crawler.emit.contract import counts_from_sequences  # noqa: E402

TOPICS = [
    "llm_serving",
    "rag",
    "agent_cdn",
    "backdoor_attack",
    "unlearning",
    "federated",
]
META_ORDER = ["key", "title", "about", "count", "with_code", "new_30d", "repo", "updated"]


def select_rows(papers: list, limit: int = 12) -> list:
    chosen: list = []
    seen: set = set()

    def add(row) -> None:
        if not isinstance(row, list) or len(row) < 7:
            return
        key = (row[0], row[2], row[3])
        if key in seen:
            return
        seen.add(key)
        chosen.append(row)

    for row in papers[:6]:
        add(row)
    for want in (8, 9):
        for row in papers:
            if len(row) == want:
                add(row)
                break
    for row in papers[6:]:
        if len(chosen) >= limit:
            break
        add(row)
    return chosen[:limit]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--src",
        default="/Users/ajeetkumar/Desktop/GitHub/papers/public/data",
        help="Directory containing the legacy topics.json + <topic>.json files",
    )
    parser.add_argument("--out", default="tests/fixtures/legacy")
    args = parser.parse_args()

    src = Path(args.src)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    original = json.loads((src / "topics.json").read_text(encoding="utf-8"))
    by_key = {item["key"]: item for item in original}

    metas = []
    for key in TOPICS:
        data = json.loads((src / f"{key}.json").read_text(encoding="utf-8"))
        papers = select_rows(data.get("papers", []))
        (out / f"{key}.json").write_text(
            json.dumps({"key": key, "papers": papers}, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

        updated = max((row[6] for row in papers if len(row) > 6 and row[6]), default="")
        counts = counts_from_sequences(papers, updated=updated or None)
        source = by_key.get(key, {})
        meta = {
            "key": key,
            "title": source.get("title", key),
            "about": source.get("about", ""),
            "count": counts["count"],
            "with_code": counts["with_code"],
            "new_30d": counts["new_30d"],
            "repo": source.get("repo", ""),
            "updated": counts["updated"],
        }
        metas.append({name: meta[name] for name in META_ORDER})

    (out / "topics.json").write_text(json.dumps(metas, ensure_ascii=False), encoding="utf-8")
    total = sum(m["count"] for m in metas)
    print(f"wrote {len(metas)} topics ({total} rows) to {out}")


if __name__ == "__main__":
    main()
