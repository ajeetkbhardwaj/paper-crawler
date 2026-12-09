# 09 — Automation & CI/CD

All scheduled work runs in GitHub Actions in the `ajeetkbhardwaj/paper-crawler` repo. Workflows are small, single-purpose, and composable.

---

## 1. Workflow inventory

| Workflow | File | Trigger | Purpose |
|---|---|---|---|
| CI | `.github/workflows/ci.yml` | PR, push to `main` | lint, type-check, unit + contract tests, dry-run crawl (no publish) |
| Crawl (daily) | `.github/workflows/crawl.yml` | `schedule` 03:15 UTC, `workflow_dispatch` | incremental discover → normalize → dedup → classify → emit → validate |
| Enrich (weekly) | `.github/workflows/enrich.yml` | `schedule` Sun 04:30 UTC, dispatch | citations, abstracts, code/stars, related |
| Publish | `.github/workflows/publish.yml` | `workflow_run` after Crawl success, or dispatch | open/update PR to consumer repo + release metadata |
| Backfill (manual) | `.github/workflows/backfill.yml` | `workflow_dispatch` | full/date-range rebuild with explicit inputs |
| Validate data | `.github/workflows/validate-data.yml` | PR touching `data/`, dispatch | contract + invariant gate on a snapshot |
| Model train | `.github/workflows/train-classifier.yml` | `schedule` monthly, dispatch | retrain, evaluate, produce model card; promote on gates |
| State backup | `.github/workflows/state-backup.yml` | `schedule` daily | DB/cache backup to `crawler-state` or object store |

---

## 2. Schedules (UTC)

| Job | Cron | Rationale |
|---|---|---|
| Daily crawl | `15 3 * * *` | after upstream nightly indexing settles; before EU morning |
| Weekly enrich | `30 4 * * 0` | combinable with crawl; Sunday low load |
| Monthly full | `0 5 1 * *` | full refresh + DBLP dump; first of month |
| Monthly train | `0 6 1 * *` | after full refresh |
| State backup | `0 2 * * *` | before crawl |

Use `workflow_dispatch` with typed inputs for every job so operators can run any subset manually.

---

## 3. Daily crawl workflow (skeleton)

```yaml
name: crawl
on:
  schedule: [{ cron: "15 3 * * *" }]
  workflow_dispatch:
    inputs:
      topics:   { description: "comma list or 'all'", default: "all" }
      mode:     { type: choice, options: [incremental, full, backfill], default: incremental }
      since:    { description: "YYYY-MM-DD (backfill only)", required: false }
      dry_run:  { type: boolean, default: false }

permissions:
  contents: read

concurrency:
  group: crawl
  cancel-in-progress: false

jobs:
  crawl:
    runs-on: ubuntu-latest
    timeout-minutes: 90
    env:
      OPENALEX_MAILTO: ${{ secrets.OPENALEX_MAILTO }}
      S2_API_KEY: ${{ secrets.S2_API_KEY }}
      GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
        with: { enable-cache: true }
      - run: uv sync --frozen
      - name: Restore state
        run: ./scripts/ci-restore-state.sh
      - name: Crawl
        run: |
          uv run paper-crawler crawl \
            --mode ${{ inputs.mode || 'incremental' }} \
            --topics "${{ inputs.topics || 'all' }}" \
            ${{ inputs.since && format('--since {0}', inputs.since) || '' }} \
            ${{ inputs.dry_run && '--dry-run' || '' }}
      - name: Validate
        run: uv run paper-crawler validate --snapshot-latest
      - name: Save state
        if: always()
        run: ./scripts/ci-save-state.sh
      - name: Upload report + snapshot
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: crawl-${{ github.run_id }}
          path: |
            data/reports/
            data/snapshots/
          retention-days: 14
```

Notes:
- `dry_run` still fetches (to measure) but never publishes; useful for PRs.
- `--topics` allows per-topic shards; a matrix variant is described in §6.

---

## 4. Publish workflow (skeleton)

```yaml
name: publish
on:
  workflow_run:
    workflows: [crawl]
    types: [completed]
  workflow_dispatch:
    inputs:
      run_id: { description: "crawl run id (blank = latest)", required: false }

permissions:
  contents: read
  pull-requests: write

concurrency:
  group: publish
  cancel-in-progress: false

jobs:
  publish:
    if: github.event.workflow_run.conclusion == 'success' || github.event_name == 'workflow_dispatch'
    runs-on: ubuntu-latest
    env:
      CONSUMER_TOKEN: ${{ secrets.CONSUMER_TOKEN }}   # PAT/App: contents+pull_requests on consumer repo
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - run: uv sync --frozen
      - run: ./scripts/ci-restore-state.sh
      - name: Publish (PR)
        run: uv run paper-crawler publish --strategy pr
      - name: Release metadata
        run: uv run paper-crawler release --latest
```

- `CONSUMER_TOKEN` must be a **fine-grained PAT** scoped to `ajeetkbhardwaj/papers` with `Contents: read/write` and `Pull requests: write` (or a GitHub App installation token). Do **not** reuse the default `GITHUB_TOKEN` across repos.
- Publish is idempotent: if nothing changed, it exits 0 without a PR.

---

## 5. Secrets & configuration

| Secret / var | Scope | Used by |
|---|---|---|
| `OPENALEX_MAILTO` | repo secret (or var) | OpenAlex polite pool |
| `S2_API_KEY` | repo secret | Semantic Scholar |
| `CONSUMER_TOKEN` | repo secret | publish to consumer repo |
| `GITHUB_TOKEN` | built-in | GitHub code search, star refresh |
| `CACHE_*` / `S3_*` (optional) | repo secrets | remote HTTP/state cache |
| `SLACK_WEBHOOK` (optional) | repo secret | failure alerts |
| `HF_TOKEN` (optional) | repo secret | Hugging Face higher limits |

Rules:
- Never print secrets; mask with `::add-mask::` if passed to scripts.
- Rotate `CONSUMER_TOKEN` and `S2_API_KEY` every 90 days; document in `11`.
- Use GitHub **Environments** with required reviewers for the `publish` job if stricter control is desired.

---

## 6. Scaling the crawl: matrix vs single job

- **v1 (recommended):** one job, sequential sources with internal async concurrency. Simpler state (one SQLite writer), easier budgeting.
- **v2 (when t):** matrix `{topic} × batch` for `discover` only, each writes NDJSON partitions into the artifact store; a single `merge` job loads them into SQLite. Never run two SQLite writers concurrently.

```yaml
strategy:
  fail-fast: false
  matrix:
    topic: [llm_serving, rag, agent_cdn, backdoor_attack, unlearning, federated]
```

Use the matrix only for read-only discovery fetches; keep dedup/emit/publish single-writer.

---

## 7. Caching in CI

```yaml
- uses: astral-sh/setup-uv@v5
  with: { enable-cache: true }              # uv + wheel cache
- uses: actions/cache@v4
  with:
    path: |
      data/cache
      ~/.cache/paper-crawler
    key: http-cache-${{ runner.os }}-${{ hashFiles('config/**') }}-${{ github.run_id }}
    restore-keys: |
      http-cache-${{ runner.os }}-${{ hashFiles('config/**') }}-
      http-cache-${{ runner.os }}-
```

- Cache key includes config hash so a changed query set invalidates stale keys.
- Do not cache `data/crawler.db` via `actions/cache` at scale (size churn); use the state branch/object store instead.

---

## 8. Failure handling

- Each source is wrapped; a failing source does not fail the job. The run status is `partial` if any source failed but coverage stayed ≥ `min_count_ratio`.
- Retries with backoff inside clients; a second failure marks the source failed for the run.
- If `emit`/`validate` fails, the snapshot is quarantined (not published) and the job exits non-zero.
- On any non-success outcome: open/update a GitHub **Issue** (`automated-failure`) and optionally post to Slack with a link to the run and report.
- Never publish from a `failed` run.
- `cancel-in-progress: false` on crawl/publish prevents half-runs; a stale lock older than `timeout` is cleared by `ci-restore-state.sh`.

---

## 9. Cost & quota budgeting

- GitHub Actions minutes: daily crawl ≤ 45 min, weekly enrich ≤ 30 min, monthly full ≤ 120 min ⇒ well within free tier for a public repo.
- API quotas: see `03 §12`. Add a preflight `paper-crawler quota check` that reads today's counters from the DB and warns if a budget is already > 80% consumed.
- Optional: maintain a `usage_daily` table (source, calls, bytes) and include it in the run report for trend monitoring.

---

## 10. Security

- Pin third-party Actions by full commit SHA (not tags) for `publish`.
- Least privilege: crawl job `contents: read`; publish job adds only `pull-requests: write` and uses a scoped token.
- No secrets in logs or cached payloads; redact auth headers in the cache writer.
- Branch protection on the consumer repo: require the frontend build check and the crawler validation check before merge.
- Enable Dependabot for `uv.lock` and Actions versions.
- Use a dedicated bot identity for commits so authorship is auditable.

---

## 11. Local parity

`./run.sh` and `uv run paper-crawler` must behave identically to CI. `scripts/ci-restore-state.sh` / `ci-save-state.sh` are no-ops locally. Documented commands live in `11 §5` and `12`.
