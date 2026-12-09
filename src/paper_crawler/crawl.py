"""End-to-end crawl: discover -> normalize -> classify -> merge -> emit."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .classify.rules import classify_record
from .config import (
    TopicConfig,
    load_exclusions,
    load_settings,
    load_topic_configs,
    load_venues,
)
from .emit.contract import to_row, topic_counts
from .http.client import HttpClient
from .legacy.importer import load_legacy_topic
from .models.contract import ContractError, Row, TopicMeta
from .models.records import NormalizedRecord, SourceRecord
from .normalize.records import normalize_record
from .resolve.merge import merge_records
from .sources.arxiv import ArxivSource
from .sources.openalex import OpenAlexSource

logger = logging.getLogger(__name__)


@dataclass
class CrawlReport:
    run_date: str
    since: str
    until: str
    sources: list[str]
    candidates: int = 0
    normalized: int = 0
    skipped: int = 0
    classified: int = 0
    topics: dict[str, dict[str, Any]] | None = None
    out_dir: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "run_date": self.run_date,
            "since": self.since,
            "until": self.until,
            "sources": self.sources,
            "candidates": self.candidates,
            "normalized": self.normalized,
            "skipped": self.skipped,
            "classified": self.classified,
            "topics": self.topics or {},
            "out_dir": self.out_dir,
        }
        return payload


def _parse_date(value: str | date | None, fallback: date) -> date:
    if value is None:
        return fallback
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError(f"invalid date {value!r}; expected YYYY-MM-DD") from exc


def _ttl(settings: dict[str, Any], source: str, default: int) -> int:
    from .http.client import _ttl_seconds

    ttl = (settings.get("cache") or {}).get("ttl") or {}
    return _ttl_seconds(ttl.get(source), default)


def _read_topics(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ContractError(f"missing {path}") from exc
    except json.JSONDecodeError as exc:
        raise ContractError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(payload, list):
        raise ContractError(f"{path}: topics.json must be an array")
    return [item for item in payload if isinstance(item, dict)]


def load_dataset(
    data_dir: Path | str,
) -> tuple[list[TopicMeta], dict[str, list[Row]]]:
    directory = Path(data_dir)
    topics_path = directory / "topics.json"
    if not topics_path.exists():
        return [], {}
    metas = [TopicMeta.from_dict(item) for item in _read_topics(topics_path)]
    rows_by_key: dict[str, list[Row]] = {}
    for meta in metas:
        path = directory / f"{meta.key}.json"
        if path.exists():
            _, rows = load_legacy_topic(path)
            rows_by_key[meta.key] = rows
        else:
            rows_by_key[meta.key] = []
    return metas, rows_by_key


def _dump(path: Path, payload: Any) -> None:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")


def write_dataset(
    out_dir: Path | str,
    metas: list[TopicMeta],
    rows_by_key: dict[str, list[Row]],
) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for meta in metas:
        rows = rows_by_key.get(meta.key, [])
        _dump(
            out / f"{meta.key}.json",
            {"key": meta.key, "papers": [to_row(row) for row in rows]},
        )
    _dump(out / "topics.json", [meta.to_dict() for meta in metas])


def _source(
    name: str,
    client: HttpClient,
    settings: dict[str, Any],
) -> OpenAlexSource | ArxivSource:
    if name == "openalex":
        return OpenAlexSource(client, cache_ttl=_ttl(settings, "openalex", 86400))
    if name == "arxiv":
        return ArxivSource(client, cache_ttl=_ttl(settings, "arxiv", 604800))
    raise ValueError(f"unknown source {name!r}; expected openalex or arxiv")


def _excluded(record: NormalizedRecord, exclusions: dict[str, Any]) -> bool:
    dois = {str(v).lower() for v in (exclusions.get("dois") or [])}
    urls = {str(v).lower() for v in (exclusions.get("urls") or [])}
    titles = {str(v).strip().lower() for v in (exclusions.get("titles") or [])}
    if record.identifiers.doi and record.identifiers.doi.lower() in dois:
        return True
    if record.title_key in titles:
        return True
    return any(url.lower() in urls for url in record.links.values())


def _select_topics(
    topics: list[TopicConfig],
    topic_keys: Sequence[str] | None,
) -> list[TopicConfig]:
    if not topic_keys:
        return topics
    wanted = {str(key) for key in topic_keys}
    selected = [topic for topic in topics if topic.key in wanted]
    unknown = wanted - {topic.key for topic in selected}
    if unknown:
        raise ValueError(f"unknown topics: {', '.join(sorted(unknown))}")
    return selected


def crawl_dataset(
    data_dir: Path | str,
    *,
    settings_path: Path | str | None = None,
    since: str | date | None = None,
    until: str | date | None = None,
    sources: Sequence[str] = ("openalex",),
    max_per_topic: int | None = None,
    topic_keys: Sequence[str] | None = None,
    seed_from: Path | str | None = None,
    no_cache: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    settings = load_settings(settings_path)
    all_topics = load_topic_configs()
    if not all_topics:
        raise ValueError("no topic configs found in config/topics")
    selected_topics = _select_topics(all_topics, topic_keys)
    aliases = (load_venues() or {}).get("aliases") or {}
    exclusions = load_exclusions() or {}

    run_cfg = settings.get("run") or {}
    fixed_date = run_cfg.get("fixed_date")
    today = datetime.now(timezone.utc).date()
    run_date = _parse_date(str(fixed_date) if fixed_date else None, today)
    lookback = int(run_cfg.get("lookback_days") or 7)
    start = _parse_date(since, run_date - timedelta(days=lookback))
    end = _parse_date(until, run_date)
    if start > end:
        raise ValueError(f"since {start} is after until {end}")

    per_topic = int(
        max_per_topic or (settings.get("crawl") or {}).get("max_results_per_topic") or 100
    )
    quota = settings.get("quotas") or {}
    source_names = [str(name) for name in sources]
    if not source_names:
        raise ValueError("at least one source is required")

    report = CrawlReport(
        run_date=run_date.isoformat(),
        since=start.isoformat(),
        until=end.isoformat(),
        sources=source_names,
    )

    candidates: dict[str, SourceRecord] = {}
    with HttpClient(
        settings,
        cache_enabled=not no_cache,
        cache_dir=(settings.get("cache") or {}).get("dir") or "data/cache",
    ) as client:
        for name in source_names:
            adapter = _source(name, client, settings)
            cap = min(per_topic, int(quota.get(name) or per_topic))
            for topic in selected_topics:
                logger.info("discovering %s for %s (max %d)", name, topic.key, cap)
                for record in adapter.discover(topic, start, end, cap):
                    key = f"{record.source}:{record.source_id}"
                    candidates.setdefault(key, record)

    report.candidates = len(candidates)
    normalized: list[NormalizedRecord] = []
    for record in candidates.values():
        item = normalize_record(record, aliases)
        if item is None or _excluded(item, exclusions):
            report.skipped += 1
            continue
        normalized.append(item)
    report.normalized = len(normalized)

    assignments: dict[str, list[NormalizedRecord]] = {topic.key: [] for topic in selected_topics}
    max_topics = int((settings.get("classifier") or {}).get("max_topics_per_paper") or 2)
    for item in normalized:
        hits = classify_record(item, selected_topics, max_topics=max_topics)
        if not hits:
            continue
        report.classified += 1
        for hit in hits:
            assignments[hit.topic].append(item)

    existing_metas, rows_by_key = load_dataset(data_dir)
    if not existing_metas and seed_from:
        logger.info("seeding in memory from consumer data at %s", seed_from)
        existing_metas, rows_by_key = load_dataset(seed_from)
    existing_by_key = {meta.key: meta for meta in existing_metas}
    report.topics = {}
    new_metas: list[TopicMeta] = []

    for topic in all_topics:
        existing_rows = rows_by_key.get(topic.key, [])
        previous = existing_by_key.get(topic.key)

        if topic.key not in assignments:
            rows_by_key[topic.key] = existing_rows
            if previous:
                new_metas.append(previous)
            else:
                counts = topic_counts(existing_rows, updated=run_date.isoformat())
                new_metas.append(
                    TopicMeta(
                        key=topic.key,
                        title=topic.title,
                        about=topic.about,
                        count=counts["count"],
                        with_code=counts["with_code"],
                        new_30d=counts["new_30d"],
                        repo=topic.repo,
                        updated=counts["updated"],
                    )
                )
            continue

        incoming = assignments[topic.key]
        result = merge_records(existing_rows, incoming, run_date.isoformat())
        rows_by_key[topic.key] = result.rows

        changed = bool(result.added or result.updated or previous is None)
        effective_updated = (
            run_date.isoformat()
            if changed
            else (previous.updated if previous and previous.updated else run_date.isoformat())
        )
        counts = topic_counts(result.rows, updated=effective_updated)
        new_metas.append(
            TopicMeta(
                key=topic.key,
                title=topic.title,
                about=topic.about,
                count=counts["count"],
                with_code=counts["with_code"],
                new_30d=counts["new_30d"],
                repo=topic.repo,
                updated=counts["updated"],
            )
        )
        if topic.key in assignments:
            report.topics[topic.key] = {
                "added": result.added,
                "updated": result.updated,
                "unchanged": result.unchanged,
                "incoming": len(incoming),
                "count": counts["count"],
                "with_code": counts["with_code"],
                "new_30d": counts["new_30d"],
            }

    report.out_dir = str(data_dir)
    if not dry_run:
        write_dataset(data_dir, new_metas, rows_by_key)
    return report.to_dict()
