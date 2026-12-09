"""Common source adapter interface."""

from __future__ import annotations

from datetime import date
from typing import Protocol

from ..config import TopicConfig
from ..models.records import SourceRecord


class PaperSource(Protocol):
    name: str

    def discover(
        self,
        topic: TopicConfig,
        since: date,
        until: date,
        max_results: int,
    ) -> list[SourceRecord]:
        """Return up to ``max_results`` source records for a topic window."""
        ...
