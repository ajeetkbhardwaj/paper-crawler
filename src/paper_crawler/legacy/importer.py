"""Round-trip the existing legacy dataset through the contract emitter.

This is the M0 bootstrap: it proves the emitter reproduces the wire format from
the shipped files (``topics.json`` + ``<topic>.json``) before any networking is
added.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..emit.contract import sort_rows, to_row, topic_counts
from ..models.contract import ContractError, Row, TopicMeta


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ContractError(f"missing file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ContractError(f"invalid JSON in {path}: {exc}") from exc


def load_legacy_topic(path: Path) -> tuple[str, list[Row]]:
    payload = _read_json(path)
    if not isinstance(payload, dict):
        raise ContractError(f"{path}: expected an object")
    key = str(payload.get("key", path.stem))
    papers_raw = payload.get("papers")
    if not isinstance(papers_raw, list):
        raise ContractError(f"{path}: 'papers' must be an array")

    rows: list[Row] = []
    for index, seq in enumerate(papers_raw):
        try:
            rows.append(Row.from_sequence(seq))
        except ContractError as exc:
            raise ContractError(f"{path} row[{index}]: {exc}") from exc
    return key, rows


def _dump(path: Path, payload: Any) -> None:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")


def emit_from_legacy(
    src_dir: Path | str,
    out_dir: Path | str,
    sort: bool = False,
) -> dict[str, Any]:
    """Load legacy files, re-emit them through the contract, and recompute counts.

    With ``sort=False`` (default) the original row order is preserved so the
    per-topic ``papers`` arrays round-trip exactly; counts in ``topics.json`` are
    always recomputed from the emitted rows.
    """
    src = Path(src_dir)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    topics_raw = _read_json(src / "topics.json")
    if not isinstance(topics_raw, list):
        raise ContractError(f"{src / 'topics.json'}: topics.json must be an array")

    metas: list[TopicMeta] = []
    for item in topics_raw:
        if not isinstance(item, dict):
            raise ContractError("topics.json entries must be objects")
        metas.append(TopicMeta.from_dict(item))

    report: dict[str, Any] = {"topics": {}, "total": 0}
    out_topics: list[dict[str, Any]] = []

    for meta in metas:
        topic_path = src / f"{meta.key}.json"
        key, rows = load_legacy_topic(topic_path)
        if key != meta.key:
            raise ContractError(
                f"{topic_path}: key {key!r} does not match topics.json key {meta.key!r}"
            )

        ordered_rows = sort_rows(rows) if sort else rows
        sequences = [to_row(row) for row in ordered_rows]
        _dump(out / f"{meta.key}.json", {"key": meta.key, "papers": sequences})

        counts = topic_counts(ordered_rows, updated=meta.updated or None)
        emitted = TopicMeta(
            key=meta.key,
            title=meta.title,
            about=meta.about,
            count=counts["count"],
            with_code=counts["with_code"],
            new_30d=counts["new_30d"],
            repo=meta.repo,
            updated=counts["updated"],
        )
        out_topics.append(emitted.to_dict())
        report["topics"][meta.key] = counts
        report["total"] += counts["count"]

    _dump(out / "topics.json", out_topics)
    report["out_dir"] = str(out)
    return report
