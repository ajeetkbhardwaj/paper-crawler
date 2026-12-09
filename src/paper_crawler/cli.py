"""Command-line interface (see plan/12 §5)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from . import __version__
from .config import load_settings, load_topic_configs
from .crawl import crawl_dataset
from .legacy.importer import emit_from_legacy
from .models.contract import CONTRACT_VERSION
from .publish.local import publish_dataset
from .validate.invariants import validate_dataset

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Discover, normalize, classify, enrich and publish research-paper datasets.",
)


@app.command()
def version() -> None:
    """Print the crawler and contract versions."""
    typer.echo(f"paper-crawler {__version__} (contract v{CONTRACT_VERSION})")


@app.command()
def emit(
    from_legacy: Annotated[
        Path, typer.Option("--from-legacy", help="Directory with topics.json + <topic>.json")
    ],
    out: Annotated[Path, typer.Option("--out", help="Output directory")],
    sort: Annotated[
        bool,
        typer.Option(
            "--sort",
            help="Emit in canonical date-desc order instead of preserving order",
        ),
    ] = False,
) -> None:
    """Re-emit an existing dataset through the contract (M0 bootstrap)."""
    report = emit_from_legacy(from_legacy, out, sort=sort)
    typer.echo(json.dumps(report, indent=2))


@app.command()
def validate(
    data_dir: Annotated[Path, typer.Option("--dir", help="Dataset directory to validate")],
    strict_labels: Annotated[
        bool,
        typer.Option("--strict-labels/--no-strict-labels", help="Reject unknown link labels"),
    ] = True,
    strict_limits: Annotated[
        bool,
        typer.Option(
            "--strict-limits/--no-strict-limits",
            help="Enforce title/venue length and HTML limits",
        ),
    ] = True,
) -> None:
    """Validate a dataset directory against the contract invariants."""
    errors = validate_dataset(data_dir, strict_labels=strict_labels, strict_limits=strict_limits)
    if errors:
        for error in errors:
            typer.echo(error, err=True)
        raise typer.Exit(code=2)
    typer.echo("OK")


@app.command()
def crawl(
    data_dir: Annotated[
        Path,
        typer.Option("--data-dir", help="Dataset directory to update in place"),
    ] = Path("data/dataset"),
    settings_path: Annotated[
        Path | None,
        typer.Option("--settings", help="Path to settings.yaml (default: config/settings.yaml)"),
    ] = None,
    since: Annotated[
        str | None,
        typer.Option("--since", help="Inclusive start date (YYYY-MM-DD); default lookback"),
    ] = None,
    until: Annotated[
        str | None,
        typer.Option("--until", help="Inclusive end date (YYYY-MM-DD); default today"),
    ] = None,
    sources: Annotated[
        str,
        typer.Option("--sources", help="Comma-separated sources: openalex,arxiv"),
    ] = "openalex",
    max_per_topic: Annotated[
        int | None,
        typer.Option("--max-per-topic", help="Candidate cap per source per topic"),
    ] = None,
    topics: Annotated[
        str | None,
        typer.Option("--topics", help="Comma-separated topic keys (default: all)"),
    ] = None,
    seed_from: Annotated[
        Path | None,
        typer.Option(
            "--seed-from",
            help="Seed an empty data dir from a consumer public/data directory",
        ),
    ] = None,
    no_cache: Annotated[bool, typer.Option("--no-cache", help="Bypass the HTTP cache")] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Discover/merge but do not write the dataset"),
    ] = False,
) -> None:
    """Discover new papers and update the dataset in place."""
    source_names = [name.strip() for name in sources.split(",") if name.strip()]
    topic_keys = [key.strip() for key in topics.split(",") if key.strip()] if topics else None
    report = crawl_dataset(
        data_dir,
        settings_path=settings_path,
        since=since,
        until=until,
        sources=source_names,
        max_per_topic=max_per_topic,
        topic_keys=topic_keys,
        seed_from=seed_from,
        no_cache=no_cache,
        dry_run=dry_run,
    )
    typer.echo(json.dumps(report, indent=2, ensure_ascii=False))


@app.command()
def publish(
    src: Annotated[
        Path,
        typer.Option("--src", help="Emitted dataset directory"),
    ] = Path("data/dataset"),
    repo_path: Annotated[
        Path | None,
        typer.Option(
            "--repo-path", help="Local consumer checkout (default: settings publish.repo_path)"
        ),
    ] = None,
    data_path: Annotated[
        str | None,
        typer.Option("--data-path", help="Path inside the consumer repo (default: public/data)"),
    ] = None,
    branch: Annotated[
        str | None,
        typer.Option("--branch", help="Remote branch to push to (default: main)"),
    ] = None,
    settings_path: Annotated[
        Path | None,
        typer.Option("--settings", help="Path to settings.yaml (default: config/settings.yaml)"),
    ] = None,
    message: Annotated[
        str | None,
        typer.Option("--message", help="Git commit message"),
    ] = None,
    commit: Annotated[
        bool,
        typer.Option("--commit/--no-commit", help="Create a git commit when files changed"),
    ] = True,
    push: Annotated[bool, typer.Option("--push", help="Push the commit to origin")] = False,
    strict: Annotated[
        bool,
        typer.Option("--strict", help="Enforce title/venue numeric limits before publishing"),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Copy nothing and only report intended actions"),
    ] = False,
) -> None:
    """Validate and publish a dataset to the consumer repository."""
    settings = load_settings(settings_path)
    publish_cfg = settings.get("publish") or {}
    resolved_repo = repo_path or Path(str(publish_cfg.get("repo_path") or "../papers"))
    resolved_data_path = data_path or str(publish_cfg.get("data_path") or "public/data")
    resolved_branch = branch or str(publish_cfg.get("branch") or "main")

    errors = validate_dataset(src, strict_limits=strict)
    if errors:
        for error in errors:
            typer.echo(error, err=True)
        raise typer.Exit(code=2)
    if dry_run:
        typer.echo(
            json.dumps(
                {
                    "src": str(src),
                    "repo": str(resolved_repo),
                    "data_path": resolved_data_path,
                    "branch": resolved_branch,
                    "dry_run": True,
                },
                indent=2,
            )
        )
        return

    report = publish_dataset(
        src,
        repo_path=resolved_repo,
        data_path=resolved_data_path,
        branch=resolved_branch,
        commit=commit,
        push=push,
        message=message,
        settings=settings,
    )
    typer.echo(json.dumps(report, indent=2, ensure_ascii=False))


@app.command("config-show")
def config_show(
    settings_path: Annotated[
        Path | None,
        typer.Option("--settings", help="Path to settings.yaml (default: config/settings.yaml)"),
    ] = None,
) -> None:
    """Print the resolved settings and topic metadata."""
    settings = load_settings(settings_path)
    topics = load_topic_configs()
    payload = {
        "settings": settings,
        "topics": [
            {"key": t.key, "title": t.title, "repo": t.repo, "color": t.color} for t in topics
        ],
    }
    typer.echo(json.dumps(payload, indent=2, ensure_ascii=False))
