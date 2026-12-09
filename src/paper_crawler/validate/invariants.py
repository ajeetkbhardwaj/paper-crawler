"""Contract invariants (plan/02 §6) and publish gates (plan/10 §1)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

from ..emit.contract import counts_from_sequences, date_key
from ..models.contract import (
    FULL_DATE_RE,
    HTML_RE,
    LINK_LABELS,
    URL_RE,
)

_YEAR_MONTH_DAY = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")


def valid_date_precision(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    m = _YEAR_MONTH_DAY.match(value)
    if not m:
        return False
    year = int(m.group(1))
    month = int(m.group(2) or 1)
    day = int(m.group(3) or 1)
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def valid_full_date(value: Any) -> bool:
    if not isinstance(value, str) or not FULL_DATE_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _ordinal(value: str) -> int:
    try:
        return date.fromisoformat(date_key(value)).toordinal()
    except ValueError:
        return 0


def validate_row(
    seq: Any,
    idx: int = 0,
    strict_labels: bool = True,
    strict_limits: bool = True,
) -> list[str]:
    errors: list[str] = []
    loc = f"row[{idx}]"

    if not isinstance(seq, (list, tuple)):
        return [f"{loc}: not a list (got {type(seq).__name__})"]
    if len(seq) not in (7, 8, 9):
        return [f"{loc}: length must be 7, 8 or 9 (got {len(seq)})"]

    title = seq[0]
    if not isinstance(title, str) or not title.strip():
        errors.append(f"{loc}: title must be a non-empty string")
    elif strict_limits and HTML_RE.search(title):
        errors.append(f"{loc}: title must not contain HTML tags")
    elif strict_limits and len(title) > 1000:
        errors.append(f"{loc}: title too long ({len(title)} > 1000)")

    authors = seq[1]
    if isinstance(authors, list):
        if not all(isinstance(a, str) for a in authors):
            errors.append(f"{loc}: author list must contain only strings")
        elif len(", ".join(authors)) > 5000:
            errors.append(f"{loc}: authors too long")
    elif not isinstance(authors, str):
        errors.append(f"{loc}: authors must be a string or list of strings")
    elif len(authors) > 5000:
        errors.append(f"{loc}: authors too long")

    if not valid_date_precision(seq[2]):
        errors.append(f"{loc}: invalid date {seq[2]!r} (want YYYY[ -MM[ -DD]])")

    venue = seq[3]
    if not isinstance(venue, str):
        errors.append(f"{loc}: venue must be a string")
    elif strict_limits and len(venue) > 300:
        errors.append(f"{loc}: venue too long ({len(venue)} > 300)")
    elif strict_limits and HTML_RE.search(venue):
        errors.append(f"{loc}: venue must not contain HTML tags")

    links = seq[4]
    if not isinstance(links, dict):
        errors.append(f"{loc}: links must be an object")
    else:
        for label, url in links.items():
            if not isinstance(label, str) or not label:
                errors.append(f"{loc}: link label must be a non-empty string")
                continue
            if strict_labels and label not in LINK_LABELS:
                errors.append(f"{loc}: unknown link label {label!r}")
            if not isinstance(url, str) or not URL_RE.match(url):
                errors.append(f"{loc}: link {label!r} must be an http(s) URL")

    code = seq[5]
    if not isinstance(code, str):
        errors.append(f"{loc}: code must be a string")
    elif code and not URL_RE.match(code):
        errors.append(f"{loc}: code must be empty or an http(s) URL")

    if not valid_full_date(seq[6]):
        errors.append(f"{loc}: seen must be a full YYYY-MM-DD date")

    also: Sequence[Any] | None = seq[7] if len(seq) >= 8 else None
    if also is not None:
        if not isinstance(also, (list, tuple)):
            errors.append(f"{loc}: also must be a list of [label, url] pairs")
        else:
            for j, pair in enumerate(also):
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    errors.append(f"{loc}: also[{j}] must be [label, url]")
                elif not all(isinstance(x, str) for x in pair):
                    errors.append(f"{loc}: also[{j}] entries must be strings")
                elif not URL_RE.match(pair[1]):
                    errors.append(f"{loc}: also[{j}] url must be http(s)")

    first = seq[8] if len(seq) >= 9 else None
    if first is not None:
        if not valid_date_precision(first):
            errors.append(f"{loc}: first must be a valid YYYY[ -MM[ -DD]] date")
        elif valid_date_precision(seq[2]) and _ordinal(first) > _ordinal(seq[2]):
            errors.append(f"{loc}: first ({first}) is after date ({seq[2]})")

    return errors


def validate_topic_file(
    key: str,
    obj: Any,
    strict_labels: bool = True,
    meta: dict[str, Any] | None = None,
    check_counts: bool = True,
    strict_limits: bool = True,
) -> list[str]:
    errors: list[str] = []

    if not isinstance(obj, dict):
        return [f"{key}.json: top-level value must be an object"]
    if obj.get("key") != key:
        errors.append(f"{key}.json: 'key' must equal {key!r} (got {obj.get('key')!r})")

    papers = obj.get("papers")
    if not isinstance(papers, list):
        return errors + [f"{key}.json: 'papers' must be an array"]

    for i, row in enumerate(papers):
        errors.extend(
            validate_row(row, i, strict_labels=strict_labels, strict_limits=strict_limits)
        )

    seen: set = set()
    for i, row in enumerate(papers):
        if isinstance(row, (list, tuple)) and len(row) >= 4 and isinstance(row[0], str):
            dup_key = (row[0].strip().lower(), str(row[2]), str(row[3]).strip().lower())
            if dup_key in seen:
                errors.append(f"{key}.json: duplicate row[{i}] {dup_key}")
            seen.add(dup_key)

    if meta is not None and check_counts:
        computed = counts_from_sequences(papers, updated=meta.get("updated"))
        for name in ("count", "with_code", "new_30d", "updated"):
            if meta.get(name) != computed[name]:
                errors.append(
                    f"{key}.json: topics.json {name}={meta.get(name)!r} "
                    f"!= computed {computed[name]!r}"
                )

    return errors


def _validate_meta(meta: Any, index: int) -> list[str]:
    errors: list[str] = []
    if not isinstance(meta, dict):
        return [f"topics.json[{index}]: must be an object"]
    for field in ("key", "title", "about", "repo"):
        if not isinstance(meta.get(field), str) or not meta.get(field):
            errors.append(f"topics.json[{index}]: '{field}' must be a non-empty string")
    for field in ("count", "with_code", "new_30d"):
        if not isinstance(meta.get(field), int) or meta.get(field, -1) < 0:
            errors.append(f"topics.json[{index}]: '{field}' must be a non-negative integer")
    if not valid_full_date(meta.get("updated")):
        errors.append(f"topics.json[{index}]: 'updated' must be a full YYYY-MM-DD date")
    return errors


def validate_dataset(
    data_dir: Path | str,
    strict_labels: bool = True,
    strict_limits: bool = True,
) -> list[str]:
    data_dir = Path(data_dir)
    topics_path = data_dir / "topics.json"
    if not topics_path.exists():
        return [f"missing {topics_path}"]

    try:
        topics = json.loads(topics_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - surface parse errors verbatim
        return [f"topics.json: parse error: {exc}"]

    if not isinstance(topics, list):
        return ["topics.json: must be an array"]

    errors: list[str] = []
    keys: list[str] = []
    for i, meta in enumerate(topics):
        errors.extend(_validate_meta(meta, i))
        if isinstance(meta, dict):
            keys.append(str(meta.get("key", "")))

    if len(set(keys)) != len(keys):
        errors.append("topics.json: duplicate topic keys")

    for meta in topics:
        if not isinstance(meta, dict):
            continue
        key = str(meta.get("key", ""))
        if not key:
            continue
        path = data_dir / f"{key}.json"
        if not path.exists():
            errors.append(f"missing {path.name}")
            continue
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{key}.json: parse error: {exc}")
            continue
        errors.extend(
            validate_topic_file(
                key,
                obj,
                strict_labels=strict_labels,
                meta=meta,
                strict_limits=strict_limits,
            )
        )

    return errors
