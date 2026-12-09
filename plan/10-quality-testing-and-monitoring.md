# 10 — Quality, Testing & Monitoring

Quality is enforced at three layers: **before publish** (gates), **continuously** (tests in CI), and **after publish** (monitoring/alerting).

---

## 1. Publish gates (fail-closed)

`paper-crawler validate` runs on the staging snapshot and blocks `publish` if any gate fails.

### 1.1 Structural gates (must all pass)
- JSON parses strictly; UTF-8; no NaN/Infinity.
- All invariants in `02 §6` (row length ∈ {7,8,9}, types, date regex, URL scheme, canonical labels, uniqueness, counts consistency).
- `topics.json` is an array of exactly the configured topics; every key has a file; every file's `key` matches its filename.
- Every row has ≥1 identifier-bearing link **or** is a documented proceedings-only exception.
- No duplicate `(lower(title), date, lower(venue))` within a file.
- `topics.json.updated == max(seen)` per topic; `count == len(papers)`; `with_code` and `new_30d` recompute equal.

### 1.2 Semantic gates (thresholds in `config/settings.yaml`)
| Gate | Threshold | Rationale |
|---|---|---|
| Count delta vs previous publish | ≤ `max_delta_pct` (15%) unless `--force` | catch fetch failures/runaway discovery |
| Count ratio vs previous | ≥ `min_count_ratio` (0.85) | prevent accidental truncation |
| Quarantine ratio | ≤ 2% | contract health |
| Rows with canonical id (doi/arxiv/openalex) | ≥ 98% | identity coverage |
| Empty-title rows | 0 | hard fail |
| Future-dated rows (`date > run+1d`) | 0 | data sanity (except venue-announced years—allowlist) |
| Code URL liveness (sampled 200) | ≥ 95% HTTP 200/301 | dead-link control |
| Per-topic precision@100 (golden set) | ≥ 0.90 | relevance (run on model/pipeline changes) |

Gates may be split into `--fast` (structural) and `--full` (adds network/quality checks). CI publishes only after `--full` on scheduled runs; PRs may use `--fast` + a sampled `--full`.

### 1.3 Output
`data/reports/run-<run_id>.json` + a human-readable markdown summary posted to the Actions step summary:

```json
{
  "run_id": "01J...",
  "status": "ok",
  "sources": {"openalex": {"calls": 812, "status": "ok"}, "s2": {"status": "degraded"}},
  "topics": {
    "rag": {"count": 23427, "with_code": 1401, "new_30d": 1554, "added": 120, "removed": 3, "changed": 45}
  },
  "gates": [{"name": "structural", "ok": true}, {"name": "count_delta", "ok": true}],
  "quarantine": {"count": 41, "ratio": 0.0005},
  "timing_ms": {"discover": 620000, "dedup": 41000, "emit": 9000}
}
```

---

## 2. Relevance evaluation

- **Golden set:** ≥ 500 human-labelled rows per topic, frozen, sampled across years/venues. Stored in `tests/fixtures/golden/<topic>.jsonl` with `label: in|out`.
- **Metrics:** precision@k (k=10,50,100), recall proxy via venue-completeness sample, F1, abstain rate.
- **Cadence:** on every classifier change and monthly on a fresh sample; block model promotion if precision@100 < 0.90.
- **Sampling for audit:** random + stratified (per venue family, per year) to avoid only-easy cases.
- **Regression tracking:** store metrics per model version in `models/<run_id>/metrics.json`; plot trends in the report.

---

## 3. Test pyramid

### 3.1 Unit tests (`tests/unit/`)
- Normalizers: titles, authors (all input forms), dates (precision + validity), venues (alias map, suffixes), identifiers (DOI/arXiv/OpenAlex/S2/DBLP extraction from every URL form seen in `02 §11`).
- De-dup: blocking, similarity thresholds, over-merge guard, union-find determinism.
- Merge precedence: table-driven tests for each field.
- Classifier: rule scores, calibration thresholds, multi-label cap.
- Emitter: `CanonicalPaper → Row` for lengths 7/8/9; padding logic; ordering.
- Counts: `count/with_code/new_30d/updated` computation.
- Cache key generation (stable, redacts secrets).

### 3.2 Contract tests (`tests/contract/`)
These are the most important. They encode the consumer's expectations:
- Load each emitted fixture with a **JS reference implementation** mirroring `lib/data.ts`: destructure 9 positions, run `extractIds`, `kindOf`, `venueFamily`, `generatePaperId`, `date.slice(0,4)`.
- Assert the reference implementation produces expected ids/kinds/years for known legacy rows.
- Run the consumer's actual `scripts/build-index.mjs`, `build-feed.mjs`, `build-seo.mjs` against a small fixture dir (Node available in CI) and assert they succeed and emit expected shapes.
- Snapshot test: emit the 6 topics from a fixed DB snapshot with `--fixed-date` and compare byte-for-byte to committed golden files (regenerate intentionally).

### 3.3 Integration tests (`tests/integration/`)
- Mock HTTP with `respx`/`vcrpy` cassettes recorded from real responses (sanitized). No live calls in default CI.
- End-to-end: discover (cassettes) → normalize → dedup → classify → emit → validate on a 500-row fixture; assert report.
- Optional **live** suite (`pytest -m live`) gated by `RUN_LIVE=1`, used weekly/manually to detect API drift; failures open an issue, not a silent break.

### 3.4 Property-based tests (`hypothesis`)
- Date parser round-trips and never fabricates precision.
- Normalizer idempotence: `normalize(normalize(x)) == normalize(x)` for titles/authors/venues.
- Emitter never produces invalid row lengths.

### 3.5 Fixtures
- `tests/fixtures/legacy/` — a stratified sample (e.g., 50 rows/topic) copied from the shipped data, used as compatibility oracles.
- `tests/fixtures/http/` — VCR cassettes per source.
- `tests/fixtures/golden/` — classification labels.
- `tests/fixtures/snapshots/` — expected emitted files for the fixed DB.

### 3.6 CI matrix
- Python 3.11 and 3.12; Ubuntu (primary), macOS (smoke).
- Steps: `ruff check`, `ruff format --check`, `mypy`, `pytest -m "not live"`, Node reference contract tests.
- Coverage gate: ≥ 85% on `normalize/`, `resolve/`, `emit/`, `validate/`.

---

## 4. Monitoring (post-publish)

### 4.1 Metrics collected per run
- Per-source: calls, errors, 429s, bytes, latency p50/p95.
- Per-topic: count, with_code, new_30d, added/removed/changed, quarantine, abstain.
- Pipeline: stage durations, peak RSS, DB size, cache size.
- Quality: id coverage, dead-link sample, duplicate rate.

### 4.2 Dashboards
Minimal v1: a generated markdown report + a JSON metrics file. Optional: push to a tiny static dashboard (GitHub Pages in the crawler repo) or a hosted metrics service. Do not add heavy infra for v1.

### 4.3 Alerts (GitHub Issue + optional Slack)
| Condition | Severity |
|---|---|
| Run failed or `partial` below coverage | high |
| `count` delta > 15% (blocked publish) | high |
| Structural validation failure | high |
| > 1 source failed | medium |
| Quarantine ratio > 2% | medium |
| `new_30d` == 0 for a topic expected to be active | medium |
| Dead-link rate > 5% (sampled) | medium |
| Quota ≥ 80% consumed | low |
| Cache/DB growth > 20%/week | low |

Alerts are idempotent (one open issue per condition; auto-close when resolved).

---

## 5. Rollback & recovery

1. **Bad data published:** revert the publish commit/PR in the consumer repo (Pages redeploys previous data). Then `paper-crawler publish --from-snapshot <previous_run_id>` if a clean re-drive is needed.
2. **Bad code/pipeline:** redeploy the previous crawler release tag; the store schema is backward-compatible within a minor version.
3. **State corruption:** restore `crawler.db` from the latest backup (`07 §7`), run integrity check, re-run `emit`/`publish` from the restored store.
4. **API outage:** no action; the run marks the source failed and keeps last-good files; next run catches up via watermark/lookback.

All recovery actions are documented in `11 §4`.

---

## 6. Definition of "green"

A run is green only if: all structural gates pass, semantic gates pass (or explicitly overridden with `--force` + note), the snapshot is byte-different from `main` (else no-op), and the PR is opened/updated with a complete release record. Anything else is amber/red and must not be forgotten.
