# 12 — Appendix: Repo Scaffold, Config & CLI

---

## 1. Full repository tree

```
paper-crawler/
├── README.md
├── LICENSE                              # MIT
├── SECURITY.md                          # token rotation log, disclosure
├── CONTRIBUTING.md
├── plan/                                # this documentation set
├── pyproject.toml
├── uv.lock
├── run.sh                               # `#!/usr/bin/env bash` → `uv run paper-crawler "$@"`
├── .pre-commit-config.yaml
├── .gitignore                           # data/, .venv/, __pycache__/, *.db
├── .github/
│   ├── workflows/
│   │   ├── ci.yml
│   │   ├── crawl.yml
│   │   ├── enrich.yml
│   │   ├── publish.yml
│   │   ├── backfill.yml
│   │   ├── validate-data.yml
│   │   ├── train-classifier.yml
│   │   └── state-backup.yml
│   └── ISSUE_TEMPLATE/
├── scripts/
│   ├── ci-restore-state.sh
│   ├── ci-save-state.sh
│   └── record-live-cassettes.sh
├── config/
│   ├── settings.yaml
│   ├── venues.yaml
│   ├── exclusions.yaml
│   └── topics/
│       ├── llm_serving.yaml
│       ├── rag.yaml
│       ├── agent_cdn.yaml
│       ├── backdoor_attack.yaml
│       ├── unlearning.yaml
│       └── federated.yaml
├── src/paper_crawler/
│   ├── __init__.py
│   ├── __main__.py                      # python -m paper_crawler
│   ├── cli.py                           # typer app
│   ├── config.py                        # pydantic settings + topic loader
│   ├── logging.py                       # structured JSON logs
│   ├── models/
│   │   ├── __init__.py
│   │   ├── source.py                    # SourceRecord, Identifiers, NormalizedRecord
│   │   ├── canonical.py                 # CanonicalPaper
│   │   └── contract.py                  # Row, TopicFile, TopicMeta, validators
│   ├── http/
│   │   ├── __init__.py
│   │   ├── client.py                    # async client, limits, retries
│   │   ├── cache.py                     # content-addressed + conditional
│   │   └── ratelimit.py                 # per-host semaphores, token bucket
│   ├── sources/
│   │   ├── base.py                      # Source protocol + registry
│   │   ├── openalex.py
│   │   ├── crossref.py
│   │   ├── arxiv.py
│   │   ├── s2.py
│   │   ├── dblp.py
│   │   ├── openreview.py
│   │   ├── github.py
│   │   ├── huggingface.py
│   │   └── proceedings/
│   │       ├── neurips.py
│   │       ├── icml.py
│   │       ├── acl.py
│   │       ├── mlsys.py
│   │       └── usenix.py
│   ├── normalize/
│   │   ├── titles.py
│   │   ├── authors.py
│   │   ├── dates.py
│   │   ├── venues.py
│   │   └── identifiers.py
│   ├── resolve/
│   │   ├── identity.py                  # canonical id + confidence
│   │   ├── blocking.py
│   │   ├── dedup.py                     # union-find
│   │   └── merge.py                     # precedence + also/first
│   ├── classify/
│   │   ├── rules.py
│   │   ├── model.py                     # load/predict/calibrate
│   │   ├── train.py
│   │   ├── review.py
│   │   └── evaluate.py
│   ├── enrich/
│   │   ├── citations.py
│   │   ├── abstracts.py
│   │   ├── code.py
│   │   ├── related.py
│   │   └── bibtex.py
│   ├── store/
│   │   ├── db.py
│   │   ├── migrations/
│   │   │   └── 0001_init.sql
│   │   ├── repositories.py              # typed queries
│   │   └── state.py
│   ├── emit/
│   │   ├── contract.py                  # CanonicalPaper → Row
│   │   ├── topics.py                    # topics.json + counts
│   │   ├── readme.py
│   │   └── derived.py                   # optional index/feed/seo preview
│   ├── publish/
│   │   ├── github.py                    # API client (branch/commit/PR)
│   │   └── atomic.py                    # multi-file single commit
│   ├── validate/
│   │   ├── schema.py
│   │   ├── invariants.py
│   │   └── gates.py
│   └── pipeline.py                      # orchestration, run ledger
├── tests/
│   ├── conftest.py
│   ├── unit/
│   ├── contract/
│   │   ├── test_frontend_reference.py   # mirrors lib/data.ts
│   │   └── test_consumer_scripts.py     # runs build-*.mjs via subprocess
│   ├── integration/
│   ├── property/
│   ├── live/                            # pytest -m live
│   └── fixtures/
│       ├── legacy/<topic>.json
│       ├── http/                         # cassettes
│       ├── golden/<topic>.jsonl
│       └── snapshots/
└── data/                                 # gitignored runtime state
```

---

## 2. Module responsibilities (concise)

| Module | Responsibility |
|---|---|
| `config.py` | load `settings.yaml`, per-topic YAML, `venues.yaml`, `exclusions.yaml`; compute `config_hash` |
| `http/*` | one place for rate limits, retries, caching, redaction, UA |
| `sources/*` | translate a topic config into source queries; yield `SourceRecord`; checkpoint cursors |
| `normalize/*` | text/author/date/venue/id normalization (`05 §3`) |
| `resolve/*` | canonical id, blocking, union-find, merge precedence, `also`/`first` |
| `classify/*` | rules + model + prior ensemble, abstain, multi-label cap, review queue |
| `enrich/*` | citations/abstracts/code/related/bibtex (`06`) |
| `store/*` | SQLite access, migrations, typed repositories, watermarks, run ledger |
| `emit/*` | `CanonicalPaper → Row`, counts, deterministic serialization, optional README/derived |
| `publish/*` | consumer-repo branch/commit/PR, atomic multi-file update, release metadata |
| `validate/*` | structural + semantic gates |
| `pipeline.py` | stage orchestration, checkpoints, run reports |

---

## 3. `pyproject.toml` (starting point)

```toml
[project]
name = "paper-crawler"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
  "httpx>=0.27",
  "tenacity>=8.3",
  "pydantic>=2.7",
  "pydantic-settings>=2.2",
  "pyyaml>=6.0",
  "typer>=0.12",
  "polars>=0.20",
  "rapidfuzz>=3.9",
  "scikit-learn>=1.4",
  "numpy>=1.26",
  "orjson>=3.10",
]

[project.optional-dependencies]
ml = ["sentence-transformers>=2.7"]      # embeddings backend
dev = ["pytest>=8", "pytest-cov", "respx", "vcrpy", "hypothesis", "ruff", "mypy", "pre-commit"]

[project.scripts]
paper-crawler = "paper_crawler.cli:app"

[tool.ruff]
line-length = 100

[tool.mypy]
strict = true
ignore_missing_imports = true

[tool.pytest.ini_options]
markers = ["live: hits real APIs; requires RUN_LIVE=1"]
addopts = "-q"
```

Install: `uv sync --frozen` (CI) / `uv sync` (dev).

---

## 4. Config schema & example

### 4.1 `config/settings.yaml`

```yaml
run:
  date_source: utc                 # 'seen' date
  lookback_days: 7
  fixed_date: null                # set for reproducible tests

http:
  user_agent: "paper-crawler/0.1 (+https://github.com/ajeetkbhardwaj/paper-crawler; mailto:{mailto})"
  mailto: "you@example.com"
  timeout_s: 30
  max_retries: 3

cache:
  dir: data/cache
  backend: local                  # local | s3 | r2
  max_gb: 5
  ttl:
    openalex: 1d
    crossref: 7d
    arxiv: 7d
    s2: 12h
    dblp: 7d
    openreview: 1h
    github: 12h
    proceedings: 3650d

quotas:                            # per run
  openalex: 2000
  crossref: 1000
  arxiv: 300
  s2: 5000
  dblp: 200
  openreview: 2000
  github: 1000

publish:
  repo: ajeetkbhardwaj/papers
  branch: main
  data_path: public/data
  strategy: pr
  auto_merge: true
  commit_author: { name: paper-crawler, email: bot@users.noreply.github.com }
  pr_labels: [automated, data]
  guards:
    max_delta_pct: 15
    min_count_ratio: 0.85
    max_quarantine_ratio: 0.02
    max_new_per_day: 5000
  readmes: []                      # optional: [{repo, path, topic}]

classifier:
  model: models/latest
  accept_threshold: 0.60
  reject_threshold: 0.40
  max_topics_per_paper: 2

emit:
  include_enriched: false
  emit_readme: false

exclusions: config/exclusions.yaml
venues: config/venues.yaml
```

### 4.2 `config/topics/federated.yaml`

```yaml
key: federated
title: Federated Learning
about: "Training models across many clients without sharing raw data: optimization, heterogeneity, privacy, robustness and systems."
repo: mtuann/federated-learning-updated-papers   # legacy browse link only
color: "#0F9F8F"
taxonomy_version: "2026-11"

discovery:
  openalex:
    topics: [T10156]                             # resolve live via /topics?search=
    search:
      - "federated learning"
      - "federated optimization"
      - "FedAvg"
      - "cross-device federated"
      - "personalized federated learning"
      - "secure aggregation federated"
    from_year: 2015
  arxiv:
    categories: [cs.LG, cs.DC, cs.CR]
    queries:
      - 'abs:"federated learning"'
      - 'abs:"federated optimization"'
  openreview:
    venues: ["ICLR.cc/*", "NeurIPS.cc/*"]        # year-expanded at runtime

keywords:
  include:
    - "federated learning"
    - "federated optimization"
    - "cross-device"
    - "cross-silo"
    - "FedAvg"
    - "secure aggregation"
    - "personalized federated"
  exclude:
    - "federated database"
    - "federated query"
    - "federated identity"

venue_priors:
  strong: [IEEE TMC, IEEE IoT Journal, IEEE TNNLS, IEEE TPDS, MLSys]
  medium: [NeurIPS, ICML, ICLR, INFOCOM, ICDCS]

classifier:
  accept_threshold: 0.60
```

Repeat the same shape for each of the six topics using the seeds in `04 §1`.

### 4.3 `config/venues.yaml` (excerpt)

```yaml
aliases:
  "Advances in Neural Information Processing Systems": "NeurIPS"
  "Proc. NeurIPS": "NeurIPS"
  "International Conference on Machine Learning": "ICML"
  "Proceedings of the National Academy of Sciences": "PNAS"
  "IEEE Transactions on Mobile Computing": "IEEE TMC"
families:                 # normalizes "<name> <year>" and "(submission)" suffixes at emit
  strip_year: true
  strip_decisions: ["(submission)", "(withdrawn)", "(desk rejected)"]
```

### 4.4 `config/exclusions.yaml`

```yaml
dois:
  - "10.0000/example-to-remove"
urls:
  - "https://example.com/withdrawn-paper"
titles:
  - "Exact title to always exclude"
```

---

## 5. CLI surface

```
paper-crawler
├── crawl        --mode incremental|full|backfill --topics all|a,b --since D --until D --dry-run
├── enrich       --tasks citations,abstracts,code,stars,related,bibtex --topics ...
├── emit         --run-id ID [--emit-derived] [--emit-enriched] [--from-legacy DIR]
├── validate     --snapshot ID|--snapshot-latest [--fast|--full]
├── publish      --run-id ID|--from-snapshot ID --strategy pr|direct [--force]
├── release      --latest|--run-id ID
├── reproduce    --run-id ID --fixed-date YYYY-MM-DD
├── train-classifier --train-until Y --val-year Y --test-year Y
├── evaluate     --model PATH
├── quota        --check
├── db           backup|restore|integrity|migrate
├── cache        gc|stats
└── config       show|hash
```

Every command supports `--log-format json|pretty`, `--dry-run` where meaningful, and a stable exit code contract (`0` ok, `2` validation failed, `3` partial, `1` error).

---

## 6. Sequence diagrams

### 6.1 Daily incremental

```mermaid
sequenceDiagram
  participant CI as GitHub Actions
  participant CLI as paper-crawler
  participant SRC as APIs
  participant DB as SQLite
  participant PUB as Consumer repo

  CI->>CLI: crawl --mode incremental
  CLI->>DB: load watermarks
  CLI->>SRC: discover (OpenAlex/arXiv/OpenReview delta)
  SRC-->>CLI: SourceRecord pages
  CLI->>DB: upsert normalized + source_records
  CLI->>CLI: resolve ids, dedup, merge
  CLI->>CLI: classify
  CLI->>CLI: emit snapshot
  CLI->>CLI: validate (gates)
  CLI->>DB: save watermarks, run report, snapshot
  CI->>CLI: publish --strategy pr
  CLI->>PUB: branch + commit + PR
  PUB-->>CI: Pages rebuild
```

### 6.2 Backfill

```mermaid
sequenceDiagram
  participant Op as Operator
  participant CLI as paper-crawler
  participant SRC as APIs
  participant DB as SQLite

  Op->>CLI: crawl --mode backfill --since 2023-01-01 --until 2026-11-30
  loop each source
    CLI->>SRC: paginate full range (cursor checkpoint)
    SRC-->>CLI: records
    CLI->>DB: checkpoint every N pages
  end
  CLI->>DB: dedup + classify + emit + validate
  CLI-->>Op: report + snapshot id
```

---

## 7. Emitter reference implementation

```python
# src/paper_crawler/emit/contract.py
from datetime import date, timedelta

LABEL_PRIORITY = [
    "Crossref", "arXiv", "OpenAlex", "Semantic Scholar", "DBLP",
    "OpenReview", "Publisher", "HuggingFace",
    "NeurIPS", "ICML", "ACL", "EMNLP", "NAACL", "MLSys",
    "USENIX-Security", "OSDI", "NSDI", "ATC",
]

def ordered_links(links: dict[str, str]) -> dict[str, str]:
    return {k: links[k] for k in LABEL_PRIORITY if k in links} | {
        k: v for k, v in links.items() if k not in LABEL_PRIORITY
    }

def to_row(p) -> list:
    row = [p.title, p.authors_string, p.date, p.venue or "",
           ordered_links(p.links), p.code or "", p.seen]
    if p.also:
        row.append([[lbl, url] for lbl, url in sorted(p.also)])
    elif p.first:
        row.append([])
    if p.first:
        if len(row) == 7:
            row.append([])
        row.append(p.first)
    assert len(row) in (7, 8, 9)
    return row

def topic_counts(rows: list[list], updated: str) -> dict:
    cutoff = (date.fromisoformat(updated) - timedelta(days=30)).isoformat()
    return {
        "count": len(rows),
        "with_code": sum(1 for r in rows if "github.com" in r[5].lower()),
        "new_30d": sum(1 for r in rows if r[6] >= cutoff),
        "updated": max(r[6] for r in rows),
    }

def sort_rows(rows: list[list]) -> list[list]:
    return sorted(rows, key=lambda r: (
        _neg_date(r[2]), r[0].lower(), 0 if r[5] else 1
    ))
```

`_neg_date` maps a `YYYY[ -MM[ -DD]]` string to a comparable integer by padding missing parts with `0101` (comparison only).

---

## 8. Definition of Done (v1)

- [ ] All six topics emit files satisfying every invariant in `02 §6`.
- [ ] Consumer `npm run build` (prebuild + next build) succeeds against emitted data.
- [ ] Node contract tests (mirroring `lib/data.ts`) and consumer-script tests pass.
- [ ] Duplicate audit < 1% on a random 1,000-row sample per topic.
- [ ] Precision@100 ≥ 0.90 per topic on the frozen golden set.
- [ ] `with_code` within ±5% of legacy baselines.
- [ ] Daily crawl runs unattended for 7 days; ≥ 6 green.
- [ ] Publish opens a PR touching only `public/data/`; Pages deploys; revert restores.
- [ ] Runbook lets a new maintainer backfill + publish from scratch.
- [ ] Stale `mtuann/papers-crawler` references updated in the consumer.
- [ ] Restore drill meets RTO < 15 min / RPO ≤ 1 day.
