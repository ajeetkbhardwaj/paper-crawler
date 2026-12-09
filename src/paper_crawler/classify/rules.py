"""Explainable rule/keyword topic classifier (plan/04 Stage A)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..config import TopicConfig
from ..models.records import NormalizedRecord


@dataclass
class TopicScore:
    topic: str
    score: float
    matches: list[str]


def _keyword_hit(text: str, keyword: str) -> tuple[bool, float, bool]:
    """Return (hit, weight, is_phrase)."""
    keyword = keyword.strip().lower()
    if not keyword:
        return False, 0.0, False
    if " " in keyword or "-" in keyword:
        if keyword in text:
            return True, 3.0, True
        tokens = [token for token in re.findall(r"[a-z0-9]+", keyword) if len(token) >= 3]
        if len(tokens) >= 2 and all(
            re.search(rf"\b{re.escape(token)}\b", text) for token in tokens
        ):
            return True, 1.5, False
        return False, 0.0, False
    if re.search(rf"\b{re.escape(keyword)}\b", text):
        return True, 1.0, False
    return False, 0.0, False


def score_record(record: NormalizedRecord, topic: TopicConfig) -> TopicScore:
    text = " ".join([record.title, record.abstract, record.venue]).lower()
    for excluded in topic.exclude:
        hit, _, _ = _keyword_hit(text, excluded)
        if hit:
            return TopicScore(topic.key, 0.0, [])

    raw = 0.0
    phrase_hits = 0
    matches: list[str] = []
    for keyword in topic.include:
        hit, weight, is_phrase = _keyword_hit(text, keyword)
        if not hit:
            continue
        raw += weight
        matches.append(keyword)
        if is_phrase:
            phrase_hits += 1

    score = min(1.0, raw / 5.0)
    if phrase_hits == 0 and raw < 2.0:
        score = min(score, 0.5)

    family = record.venue_family.lower()
    priors = {key.lower(): value for key, value in (topic.venue_priors or {}).items()}
    strong = {str(v).lower() for v in (priors.get("strong") or [])}
    medium = {str(v).lower() for v in (priors.get("medium") or [])}
    if family and family in strong:
        score += 0.08
    elif family and family in medium:
        score += 0.04

    return TopicScore(topic.key, min(1.0, score), matches)


def classify_record(
    record: NormalizedRecord,
    topics: list[TopicConfig],
    *,
    max_topics: int = 2,
) -> list[TopicScore]:
    assigned: list[TopicScore] = []
    for topic in topics:
        threshold = float(topic.classifier.get("accept_threshold", 0.60))
        result = score_record(record, topic)
        if result.score >= threshold:
            assigned.append(result)
    assigned.sort(key=lambda item: item.score, reverse=True)
    return assigned[:max_topics]
