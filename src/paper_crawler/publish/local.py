"""Publish emitted files to the consumer repository (local copy + optional git)."""

from __future__ import annotations

import shutil
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

from ..models.contract import ContractError


class PublishError(RuntimeError):
    pass


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise PublishError(f"git {' '.join(args)} failed in {repo}: {detail}")
    return result.stdout.strip()


def _files_differ(src: Path, dest: Path) -> bool:
    return not dest.exists() or src.read_bytes() != dest.read_bytes()


def publish_dataset(
    src_dir: Path | str,
    *,
    repo_path: Path | str,
    data_path: str = "public/data",
    branch: str = "main",
    commit: bool = True,
    push: bool = False,
    dry_run: bool = False,
    message: str | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    src = Path(src_dir)
    topics_path = src / "topics.json"
    if not topics_path.exists():
        raise ContractError(f"missing {topics_path}; run `crawl` first")

    import json

    try:
        topics = json.loads(topics_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ContractError(f"invalid {topics_path}: {exc}") from exc
    if not isinstance(topics, list):
        raise ContractError(f"{topics_path}: expected an array")

    repo = Path(repo_path).expanduser().resolve()
    dest = repo / data_path
    names = ["topics.json"]
    for item in topics:
        if isinstance(item, dict) and item.get("key"):
            names.append(f"{item['key']}.json")

    copied: list[str] = []
    for name in names:
        source_file = src / name
        if not source_file.exists():
            raise ContractError(f"missing {source_file}")
        target = dest / name
        if _files_differ(source_file, target):
            copied.append(name)
            if not dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_file, target)

    publish_cfg = (settings or {}).get("publish") or {}
    author = publish_cfg.get("commit_author") or {}
    author_name = str(author.get("name") or "paper-crawler")
    author_email = str(author.get("email") or "bot@users.noreply.github.com")
    commit_message = message or f"data: crawl {date.today().isoformat()}"

    report: dict[str, Any] = {
        "src": str(src),
        "repo": str(repo),
        "data_path": data_path,
        "branch": branch,
        "copied": copied,
        "changed": bool(copied),
        "committed": False,
        "pushed": False,
        "dry_run": dry_run,
    }

    if not copied or not commit:
        return report
    if dry_run:
        report["would_commit"] = True
        return report

    if not (repo / ".git").exists():
        raise PublishError(f"{repo} is not a git repository; pass --no-commit to copy only")

    _git(repo, "add", "--", data_path)
    status = _git(repo, "status", "--porcelain", "--", data_path)
    if not status:
        return report

    _git(
        repo,
        "-c",
        f"user.name={author_name}",
        "-c",
        f"user.email={author_email}",
        "commit",
        "-m",
        commit_message,
    )
    report["committed"] = True
    report["commit"] = _git(repo, "rev-parse", "HEAD")

    if push:
        _git(repo, "push", "origin", f"HEAD:{branch}")
        report["pushed"] = True

    return report
