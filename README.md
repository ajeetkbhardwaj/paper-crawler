# paper-crawler

Discover, normalize, de-duplicate, classify, enrich and publish the research-paper
datasets consumed by the static frontend at **`ajeetkbhardwaj/papers`**
(`https://ajeetkbhardwaj.github.io/papers/`).

The full design lives in [`plan/`](plan/). The current MVP implements the full
incremental loop: **OpenAlex/arXiv discovery → normalization → rule classifier →
merge/dedup → emit/validate → publish to the consumer checkout**.

## Requirements

- Python 3.10+ (the `aisystem` conda env is used locally)
- Node.js (only for the optional consumer-script contract test)
- A `CONSUMER_TOKEN` fine-grained PAT with `contents:write` on
  `ajeetkbhardwaj/papers` for the scheduled workflow

## Quick start

```bash
# show CLI
./run.sh --help

# crawl the last 7 days into a new local dataset, seeded from the live consumer data
./run.sh crawl \
  --data-dir data/dataset \
  --seed-from ../papers/public/data \
  --sources openalex \
  --max-per-topic 100

# validate it
./run.sh validate --dir data/dataset

# copy + commit + push to the consumer checkout
./run.sh publish --src data/dataset --repo-path ../papers --push

# reproduce the existing dataset from legacy files (M0 round-trip)
./run.sh emit --from-legacy ../papers/public/data --out /tmp/paper-data
./run.sh validate --dir /tmp/paper-data --no-strict-limits

# tests
conda run -n aisystem python -m pytest
```

Set a real contact address in `config/settings.yaml` (`http.mailto`) before
running a large crawl; OpenAlex and arXiv use it for polite-pool behaviour.

`run.sh` sets `PYTHONPATH=src` and runs `python -m paper_crawler` inside the
`aisystem` conda environment (falling back to `python3`).

## What the crawl does

1. Queries OpenAlex (`search` + publication-date window) and optionally arXiv
   for each configured topic.
2. Normalizes titles, authors, dates, venues, URLs, DOIs, arXiv/OpenAlex IDs and
   GitHub code links.
3. Scores candidates against each topic's include/exclude keywords and venue
   priors; accepts up to two topics per paper.
4. Merges by strong identifiers (DOI, arXiv, OpenAlex, S2, DBLP, OpenReview) and
   a normalized-title/year fallback; updates `seen` only when a row changes.
5. Emits the compact 7–9 element wire rows and recomputes `topics.json` counts.
6. Optionally copies and commits `public/data/` in the consumer repository.

## Status

- [X] M0: contract models, emit-from-legacy, validation, config, tests
- [X] M1 core: HTTP cache/retries/rate limits + OpenAlex/arXiv adapters
- [X] M2 core: normalization, identifier extraction, merge/dedup, rule classifier
- [ ] M3: full enrichment (citations, stars, abstracts across all sources, BibTeX)
- [X] M4 local: emit, validate, copy/commit/push publish path
- [X] M5 core: `.github/workflows/crawl.yml` daily incremental schedule
- [ ] M6: full backfill / golden-set quality evaluation
- [ ] M7: hardening, runbook, state backups

Known MVP limits: no SQLite run ledger yet (JSON dataset is the state), no
Crossref/S2/DBLP/OpenReview adapters, no PR-based publish strategy, no star
refresh, and the classifier is deterministic rules rather than a trained model.
The legacy dataset still has 21 known strict-limit outliers; use
`--no-strict-limits` for legacy round-trips.

## Data contract

The emitted `<topic>.json` is a compact `Row` tuple (7–9 elements). The normative
definition is [`plan/02-data-contract.md`](plan/02-data-contract.md). Do not change
the wire format without a coordinated frontend change.

## Automation

`.github/workflows/crawl.yml` runs daily at 06:00 UTC (and on manual dispatch):

1. checks out this repository and the consumer repository,
2. seeds the local dataset from the consumer `public/data`,
3. crawls the lookback window with OpenAlex (arXiv is optional),
4. validates, commits and pushes only changed files under `public/data`.

Add `CONSUMER_TOKEN` as a repository secret before enabling the schedule.

## Layout

```
config/            settings + per-topic YAML
src/paper_crawler/  package (http, sources, normalize, classify, resolve, emit, validate, publish)
tests/             unit + contract tests, fixtures
plan/              the full implementation plan
```
