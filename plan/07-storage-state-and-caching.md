# 07 — Storage, State & Caching

The crawler is **stateful**: it must remember what it has seen, resume interrupted runs, de-duplicate across runs, and preserve provenance. This document defines the store.

---

## 1. Storage choices

| Need | Choice | Why |
|---|---|---|
| Canonical + operational state | **SQLite** (WAL mode) | zero-ops, single file, transactional, fast enough for ≤ 1M papers; easy CI persistence |
| Analytics/large joins (optional) | DuckDB reading the SQLite/Parquet exports | fast OLAP on run reports |
| Raw HTTP payloads | On-disk content-addressed files (`data/cache/`) | avoids DB bloat; simple backup; optional S3/R2 for CI |
| Published artifacts | Git (consumer repo) + optional object storage snapshot | reviewable, versioned, revertible |
| Scale-out (if ever needed) | Postgres | same schema via SQLAlchemy; not required for v1 |

SQLite is chosen because 78k–500k rows with a few relational tables is comfortably within its limits, and a single file travels well in CI.

---

## 2. Physical layout

```
paper-crawler/
├── data/                         # gitignored
│   ├── crawler.db                # SQLite (WAL: crawler.db-wal, crawler.db-shm)
│   ├── cache/
│   │   └── <source>/<sha256>.json.gz
│   ├── quarantine/<topic>-<date>.jsonl
│   ├── review/<topic>-<date>.csv
│   ├── reports/run-<run_id>.json
│   ├── snapshots/<run_id>/       # emitted Row files prior to publish
│   └── models/<run_id>/          # classifier artifacts + card.md
└── config/ ...
```

---

## 3. SQLite schema (DDL)

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA synchronous = NORMAL;

CREATE TABLE schema_migrations (
  version     INTEGER PRIMARY KEY,
  applied_at  TEXT NOT NULL
);

CREATE TABLE crawl_runs (
  run_id        TEXT PRIMARY KEY,            -- ULID
  started_at    TEXT NOT NULL,
  finished_at   TEXT,
  mode          TEXT NOT NULL,               -- incremental|full|backfill|enrich
  git_sha       TEXT,
  config_hash   TEXT,
  status        TEXT NOT NULL,               -- running|ok|partial|failed
  report_path   TEXT
);

CREATE TABLE sources (
  source        TEXT PRIMARY KEY,            -- openalex|crossref|arxiv|s2|dblp|openreview|proceedings|github|hf
  enabled       INTEGER NOT NULL DEFAULT 1,
  last_run_at   TEXT,
  meta          TEXT                         -- json
);

-- raw source hits (one row per fetch), immutable for audit
CREATE TABLE source_records (
  id            INTEGER PRIMARY KEY,
  run_id        TEXT NOT NULL REFERENCES crawl_runs(run_id),
  source        TEXT NOT NULL REFERENCES sources(source),
  source_id     TEXT NOT NULL,
  record_hash   TEXT NOT NULL,
  payload_ref   TEXT NOT NULL,               -- cache path
  retrieved_at  TEXT NOT NULL,
  UNIQUE (source, source_id, record_hash)
);
CREATE INDEX idx_source_records_sid ON source_records(source, source_id);

-- canonical papers (one per real work)
CREATE TABLE papers (
  paper_id        TEXT PRIMARY KEY,          -- doi:... | arxiv:... | openalex:... | s2:... | dblp:... | th:...
  title           TEXT NOT NULL,
  title_key       TEXT NOT NULL,
  authors_display TEXT NOT NULL,             -- json array
  authors_key     TEXT NOT NULL,             -- json array (normalized)
  date            TEXT NOT NULL,             -- wire precision
  date_key        TEXT NOT NULL,             -- YYYY-MM-DD for sorting
  first_date      TEXT,                      -- YYYY[-MM[-DD]] or null
  venue           TEXT NOT NULL,
  venue_family    TEXT,
  venue_id        TEXT,
  type            TEXT,
  kind            TEXT,                      -- published|preprint|other (mirror of frontend)
  code            TEXT NOT NULL DEFAULT '',
  seen            TEXT NOT NULL,
  created_run     TEXT REFERENCES crawl_runs(run_id),
  updated_run     TEXT REFERENCES crawl_runs(run_id),
  updated_at      TEXT NOT NULL,
  quarantined     INTEGER NOT NULL DEFAULT 0,
  quarantine_reason TEXT
);
CREATE INDEX idx_papers_date_key ON papers(date_key DESC);
CREATE INDEX idx_papers_title_key ON papers(title_key);
CREATE INDEX idx_papers_venue ON papers(venue_family);

-- identifier aliases -> canonical paper (many-to-one)
CREATE TABLE paper_ids (
  id_type   TEXT NOT NULL,                   -- doi|arxiv|openalex|s2|dblp|openreview
  id_value  TEXT NOT NULL,
  paper_id  TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
  confidence REAL NOT NULL DEFAULT 1.0,
  PRIMARY KEY (id_type, id_value)
);
CREATE INDEX idx_paper_ids_paper ON paper_ids(paper_id);

-- links (one per label per paper)
CREATE TABLE paper_links (
  paper_id    TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
  label       TEXT NOT NULL,                 -- canonical label from 02 §5
  url         TEXT NOT NULL,
  priority    INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (paper_id, label)
);

-- 'also' pairs
CREATE TABLE paper_also (
  paper_id    TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
  label       TEXT NOT NULL,
  url         TEXT NOT NULL,
  PRIMARY KEY (paper_id, label, url)
);

-- topic membership
CREATE TABLE paper_topics (
  paper_id    TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
  topic       TEXT NOT NULL,
  score       REAL NOT NULL,
  method      TEXT NOT NULL,                 -- model|rule|prior|human
  assigned_at TEXT NOT NULL,
  PRIMARY KEY (paper_id, topic)
);
CREATE INDEX idx_paper_topics_topic ON paper_topics(topic);

-- merge/provenance audit
CREATE TABLE merge_decisions (
  run_id    TEXT NOT NULL,
  paper_id  TEXT NOT NULL,
  field     TEXT NOT NULL,
  sources   TEXT,                            -- json
  chosen    TEXT,
  rule      TEXT,
  created_at TEXT NOT NULL
);

-- enrichment
CREATE TABLE paper_enrichment (
  paper_id          TEXT PRIMARY KEY REFERENCES papers(paper_id) ON DELETE CASCADE,
  abstract          TEXT,
  abstract_source   TEXT,
  abstract_updated  TEXT,
  citations         INTEGER,
  citation_source   TEXT,
  citation_updated  TEXT,
  tldr              TEXT,
  tldr_source       TEXT,
  review_url        TEXT,
  version           TEXT,
  discussion        TEXT,
  updated_run       TEXT
);

CREATE TABLE citation_history (
  paper_id    TEXT NOT NULL,
  source      TEXT NOT NULL,
  count       INTEGER NOT NULL,
  observed_on TEXT NOT NULL,
  PRIMARY KEY (paper_id, source, observed_on)
);

CREATE TABLE code_candidates (
  paper_id    TEXT NOT NULL,
  url         TEXT NOT NULL,
  origin      TEXT NOT NULL,                 -- explicit|pwc|hf|search
  stars       INTEGER,
  archived    INTEGER,
  pushed_at   TEXT,
  confidence  REAL,
  chosen      INTEGER NOT NULL DEFAULT 0,
  checked_at  TEXT,
  PRIMARY KEY (paper_id, url)
);

CREATE TABLE related_edges (
  paper_id      TEXT NOT NULL,
  related_id    TEXT NOT NULL,
  relation      TEXT NOT NULL,               -- reference|citation|related
  source        TEXT NOT NULL,
  rank          INTEGER,
  updated_at    TEXT NOT NULL,
  PRIMARY KEY (paper_id, related_id, relation)
);

CREATE TABLE paper_bibtex (
  paper_id    TEXT PRIMARY KEY,
  bibtex      TEXT NOT NULL,
  source      TEXT NOT NULL,                 -- crossref|generated
  updated_at  TEXT NOT NULL
);

CREATE TABLE paper_embeddings (
  paper_id    TEXT PRIMARY KEY,
  model       TEXT NOT NULL,
  vector      BLOB NOT NULL,                 -- float32 little-endian
  updated_at  TEXT NOT NULL
);

-- watermarks and checkpoints
CREATE TABLE watermarks (
  source      TEXT NOT NULL,
  scope       TEXT NOT NULL,                 -- topic key or '*'
  cursor      TEXT,
  since_date  TEXT,
  updated_at  TEXT NOT NULL,
  PRIMARY KEY (source, scope)
);

CREATE TABLE checkpoints (
  run_id      TEXT NOT NULL,
  stage       TEXT NOT NULL,
  source      TEXT,
  scope       TEXT,
  state       TEXT NOT NULL,                 -- json
  updated_at  TEXT NOT NULL,
  PRIMARY KEY (run_id, stage, source, scope)
);

CREATE TABLE review_queue (
  id          INTEGER PRIMARY KEY,
  run_id      TEXT,
  paper_id    TEXT,
  topic       TEXT,
  score       REAL,
  payload     TEXT NOT NULL,                 -- json (title/authors/venue/links/top_terms)
  status      TEXT NOT NULL DEFAULT 'pending',-- pending|accepted|rejected|deferred
  decision_by TEXT,
  decided_at  TEXT,
  notes       TEXT
);

-- validation results per run/topic
CREATE TABLE validation_results (
  run_id      TEXT NOT NULL,
  topic       TEXT NOT NULL,
  check       TEXT NOT NULL,
  ok          INTEGER NOT NULL,
  detail      TEXT,
  PRIMARY KEY (run_id, topic, check)
);
```

Migrations live in `src/paper_crawler/store/migrations/NNNN_*.sql`, applied with a tiny in-house runner (or Alembic if preferred). Every migration is additive and backward-compatible within a release.

---

## 4. Raw HTTP cache

### 4.1 Layout
`data/cache/<source>/<sha256(method|url|params|body)>.json.gz` containing `{ "request": {...redacted...}, "status": 200, "headers": {...}, "body": "<raw>", "fetched_at": "..." }`.

### 4.2 Behaviour
- Read-through cache with per-source TTL (`settings.cache.ttl`): immutable proceedings `∞`, OpenAlex works `1 day`, citations `12 h`, GitHub repos `12 h`, OpenReview active venues `1 h`.
- Conditional requests: store and send `ETag`/`If-None-Match` and `Last-Modified`/`If-Modified-Since`; on `304`, refresh `fetched_at`.
- Never cache auth headers or secrets; redact `Authorization`/`x-api-key`.
- Optional remote cache: `CACHE_BACKEND=s3|r2` with `CACHE_BUCKET`, used in CI to survive ephemeral runners.

### 4.3 Garbage collection
- `paper-crawler cache gc --older-than 90d --keep-referenced` removes payloads not referenced by `source_records` and older than TTL.
- Cap cache size (`settings.cache.max_gb`, default 5) with LRU eviction of unreferenced entries.

---

## 5. State in CI

GitHub-hosted runners are ephemeral. Options (choose one, documented in `09`):

1. **State branch (recommended for v1):** commit `data/crawler.db` (and optionally a cache tarball) to a dedicated `crawler-state` branch after each successful run. Size guard: if `crawler.db` > 90 MB, switch to (2). Use `git add -f` and a squash commit; keep history short.
2. **Object storage:** upload `crawler.db` + cache to S3/R2 keyed by date; restore at job start. Cleanest for growth.
3. **Artifacts:** upload/download workflow artifacts (7-day retention). Simple but no cross-run history beyond retention.

The DB is the source of truth; the published JSON is a projection. Losing the DB is recoverable by a `full` rebuild, but expensive — keep backups.

---

## 6. Snapshots, reproducibility & releases

- Before publishing, write the exact emitted files to `data/snapshots/<run_id>/` and a manifest `manifest.json` (file hashes, counts, contract version, crawler git SHA, config hash).
- Every publish creates `data/releases/<run_id>.json` recording the manifest and PR URL.
- `paper-crawler reproduce --run-id <id>` regenerates the snapshot from the DB + cache (offline) and diffs against the manifest to prove reproducibility.
- Config hash (`sha256` of all config files) guards against “same run id, different config”.

---

## 7. Backup & restore

- `paper-crawler db backup --to <path>` = `sqlite3 crawler.db ".backup '<path>'"` (safe with WAL).
- `paper-crawler db restore --from <path>` restores after integrity check (`PRAGMA integrity_check`).
- Weekly backup to object storage (or the state branch) retained for 30 days.
- Test a restore quarterly; document RTO (< 15 min) and RPO (≤ 1 day).

---

## 8. Concurrency & transactions

- Single-writer assumption: only one crawl run at a time (enforced by the CI `concurrency` group and a `data/crawler.lock` file with PID + run_id).
- Stage writes are wrapped in transactions; enrichment/citation updates batch-commit every N rows.
- Readers (emit/validate) run after writers complete or against a consistent snapshot.
- WAL allows concurrent readers during writes; the emitter uses a read transaction for a consistent view.

---

## 9. Data retention

| Data | Retention |
|---|---|
| `source_records` | keep 180 days of raw hashes; older rows compacted to `(source, source_id, last_hash)` |
| HTTP cache | TTL + 90-day GC (see §4.3) |
| `citation_history` | all history (small) |
| `crawl_runs` + reports | 2 years |
| snapshots | last 30 publishes |
| quarantine/review | 1 year |
