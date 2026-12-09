"""Configuration loading for settings and per-topic definitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def config_dir() -> Path:
    return repo_root() / "config"


@dataclass
class TopicConfig:
    key: str
    title: str
    about: str
    repo: str
    color: str = ""
    include: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    venue_priors: dict[str, list[str]] = field(default_factory=dict)
    discovery: dict[str, Any] = field(default_factory=dict)
    classifier: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TopicConfig:
        keywords = data.get("keywords") or {}
        return cls(
            key=str(data.get("key", "")),
            title=str(data.get("title", "")),
            about=str(data.get("about", "")),
            repo=str(data.get("repo", "")),
            color=str(data.get("color", "")),
            include=[str(x) for x in (keywords.get("include") or [])],
            exclude=[str(x) for x in (keywords.get("exclude") or [])],
            venue_priors=dict(data.get("venue_priors") or {}),
            discovery=dict(data.get("discovery") or {}),
            classifier=dict(data.get("classifier") or {}),
            raw=data,
        )


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data or {}


def load_settings(path: Path | str | None = None) -> dict[str, Any]:
    resolved = Path(path) if path else config_dir() / "settings.yaml"
    return _read_yaml(resolved)


def load_topic_configs(
    topics_dir: Path | str | None = None,
) -> list[TopicConfig]:
    directory = Path(topics_dir) if topics_dir else config_dir() / "topics"
    if not directory.exists():
        return []
    configs: list[TopicConfig] = []
    for path in sorted(directory.glob("*.yaml")):
        configs.append(TopicConfig.from_dict(_read_yaml(path)))
    return configs


def load_venues(path: Path | str | None = None) -> dict[str, Any]:
    resolved = Path(path) if path else config_dir() / "venues.yaml"
    return _read_yaml(resolved)


def load_exclusions(path: Path | str | None = None) -> dict[str, Any]:
    resolved = Path(path) if path else config_dir() / "exclusions.yaml"
    return _read_yaml(resolved)
