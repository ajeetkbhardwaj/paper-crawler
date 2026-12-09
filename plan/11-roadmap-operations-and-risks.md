# 11 — Roadmap, Operations & Risks

---

## 1. Milestones

Each milestone has explicit acceptance criteria and is independently shippable.

### M0 — Bootstrap & contract (1–2 days)
Deliverables:
- Repo scaffold (`12`), `pyproject.toml`, `uv.lock`, `run.sh`, config loader, CLI skeleton.
- Contract models (`Row`, `TopicFile`, `Topics`) + serializer + validation (`02`).
- Copy a stratified legacy sample into `tests/fixtures/legacy/`.
- Node-based contract check that runs the consumer's `build-index/feed/seo` against fixtures.
Acceptance:
- `paper-crawler emit --from-legacy public/data` reproduces semantically equivalent files for the sample: parsed rows and counts are identical; the only byte differences are link-key ordering (normalized to canonical priority) and `topics.json` whitespace.
- All unit + contract tests pass; CI green.
- `Topology` risk: none (no network).

### M1 — OpenAlex discovery & normalization (3–4 days)
Deliverables:
- Async HTTP client with rate limits, retries, caching (`03`, `07`).
- OpenAlex source (works search + filters + cursor + `select`).
- Normalizers + identifier extraction (`05 §3`).
- SQLite store + migrations + run ledger.
Acceptance:
- Incremental OpenAlex crawl for one topic produces ≥ 1,000 normalized records; re-run resumes from cursor.
- Normalization unit tests pass on real samples.
- Cache hit rate > 50% on re-run.

### M2 — Multi-source + de-dup + classification (4–6 days)
Deliverables:
- Crossref, arXiv, S2, DBLP, OpenReview, proceedings adapters.
- Union-find de-dup + merge precedence + `also`/`first` assembly.
- Bootstrap classifier trained on legacy data; evaluation report; abstain queue.
Acceptance:
- On a 10k candidate sample, duplicate clusters sampled audit shows < 1% error.
- Per-topic precision@100 ≥ 0.90 on the golden set (or documented gap + plan).
- Id coverage ≥ 98%.

### M3 — Enrichment (3–4 days)
Deliverables:
- Citations (OpenAlex batch), abstracts (inverted-index reconstruction), code matching + stars (GitHub), related (S2/OpenAlex), BibTeX.
Acceptance:
- `with_code` per topic within ±5% of legacy baselines (780/1401/25/448/371/1118).
- Star refresh completes within the 5k/h budget.
- Sidecar emission works for a sample.

### M4 — Emit, validate, publish (3–4 days)
Deliverables:
- Emitter with counts + deterministic ordering.
- Validation gates (`10`).
- Publish to `ajeetkbhardwaj/papers` via branch+PR; release metadata; atomic multi-file commit.
- Fix stale references in the consumer (coordinated PR) (`08 §8`).
Acceptance:
- End-to-end run opens a PR whose diff only touches `public/data/`; consumer CI builds; Pages deploys.
- Invalid snapshot is blocked with a clear report.
- Rollback via revert restores the prior site.

### M5 — Automation & CI/CD (2 days)
Deliverables:
- Workflows: ci, crawl, enrich, publish, backfill, validate-data, state-backup (`09`).
- Secrets configured; state restore/save scripts; alerting to Issues.
Acceptance:
- Daily schedule runs unattended for 7 consecutive days; ≥ 6 green.
- A failing source yields `partial` + alert but publishes valid data.

### M6 — Quality & full backfill (3–5 days)
Deliverables:
- Full rebuild from scratch across all six topics (OpenAlex + DBLP dump + proceedings).
- Golden-set evaluation, dead-link sampling, duplicate audit.
- Dashboards/report polish.
Acceptance:
- Full dataset reproduces the current magnitude (≈78k rows; ±15% unless taxonomy intentionally changed).
- All gates green; precision@100 ≥ 0.90/topic.
- Reproducibility test (`--fixed-date`) passes.

### M7 — Hardening & handover (2–3 days)
Deliverables:
- Runbook, on-call notes, token rotation docs.
- Performance pass (wall-clock, memory), cost review.
- Optional: README generation for owned mirrors; sidecar frontend proposal.
Acceptance:
- A new maintainer can run a backfill + publish using only `11` and `12`.
- Documented RTO/RPO met in a restore drill.

Estimated total: ~3 weeks of focused work (single engineer), parallelizable across sources/classifier/enrichment.

---

## 2. Dependency graph

```
M0 ──▶ M1 ──▶ M2 ──▶ M3 ──▶ M4 ──▶ M5 ──▶ M6 ──▶ M7
                 └──────────────▶ M4 (emit/validate can start after M2)
```

M3 (enrichment) can run in parallel with part of M2 once normalization is stable.

---

## 3. Runbook — common commands

```bash
# setup
uv sync --frozen

# daily incremental (all topics)
uv run paper-crawler crawl --mode incremental --topics all

# one topic, dry run (fetch + emit, no publish)
uv run paper-crawler crawl --mode incremental --topics rag --dry-run

# backfill a date range
uv run paper-crawler crawl --mode backfill --topics federated --since 2023-01-01 --until 2026-11-30

# full rebuild
uv run paper-crawler crawl --mode full --topics all

# enrich
uv run paper-crawler enrich --tasks citations,abstracts,code,stars

# emit + validate locally
uv run paper-crawler emit --run-id <id>
uv run paper-crawler validate --snapshot <id> --full

# publish (opens PR)
uv run paper-crawler publish --run-id <id> --strategy pr

# re-drive a publish from an existing snapshot
uv run paper-crawler publish --from-snapshot <run_id>

# reproducibility check
uv run paper-crawler reproduce --run-id <id> --fixed-date 2026-11-30

# state
uv run paper-crawler db backup --to backups/crawler-$(date +%F).db
uv run paper-crawler db integrity
uv run paper-crawler cache gc --older-than 90d

# classifier
uv run paper-crawler train-classifier --train-until 2024 --val-year 2025 --test-year 2026
uv run paper-crawler evaluate --model models/<run_id>
```

Legacy compatibility: `./run.sh --push` maps to `crawl --mode incremental --topics all` followed by `publish --strategy pr`.

---

## 4. Incident playbooks

### 4.1 Run failed / partial
1. Open the run report artifact; identify failing sources/stages.
2. If network/API: re-run `crawl` for affected topics; lookback covers gaps.
3. If validation: inspect `data/quarantine/` and the failing gate; fix config/normalizer; re-run `emit`.
4. Do not force-publish unless the failure is understood.

### 4.2 Count spike/drop
1. Check per-source call counts and error rates.
2. Spike: new discovery query too broad / duplicate sources not merged → narrow `openalex.search`, check de-dup.
3. Drop: source failing or filter too strict → check `min_count_ratio`, restore last-good file, re-run.
4. Use `--force` only after confirming the change is intended; annotate the PR.

### 4.3 Bad publish (wrong data live)
1. Revert the publish PR/commit in consumer repo → Pages redeploys previous data.
2. Fix the pipeline; re-run from the last good snapshot/DB backup.
3. Post-incident: add a regression test/gate.

### 4.4 API key expired / quota exceeded
1. Rotate the secret (S2/consumer token). See §5.
2. Re-run the affected job; degraded mode continues for optional sources.

### 4.5 State lost
1. Restore `crawler.db` from backup/state branch; verify `PRAGMA integrity_check`.
2. Re-run `emit` + `publish` from the restored DB. If no backup: schedule a `full` rebuild (hours).

---

## 5. Token rotation

| Secret | How |
|---|---|
| `CONSUMER_TOKEN` (PAT/App) | create new fine-grained PAT (contents+pull_requests on `ajeetkbhardwaj/papers`), update repo secret, revoke old after a successful publish |
| `S2_API_KEY` | request/renew in S2 dashboard, update secret |
| `GITHUB_TOKEN` | managed by Actions; no rotation needed (no cross-repo use) |
| `SLACK_WEBHOOK` / `HF_TOKEN` | replace in provider, update secret |

Rotation cadence: 90 days or on personnel change. Record rotations in a `SECURITY.md` log.

---

## 6. Risk register

| ID | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | Upstream API changes/breaks | Medium | High | versioned adapters, contract tests, live weekly suite, alerts |
| R2 | Rate-limit bans | Medium | High | per-host caps, polite pool, backoff, quotas, caching |
| R3 | Duplicate merges wrong (over/under) | Medium | Medium | confidence thresholds, review queue, sampled audit, merge audit log |
| R4 | Classification drift | Medium | Medium | monthly retrain, golden set gates, abstain band, keyword expansion |
| R5 | Consumer contract drift | Low | High | contract tests run consumer scripts; versioned contract |
| R6 | Bad data published | Low (gated) | High | fail-closed gates, PR review, reversible commit |
| R7 | CI state loss / ephemeral runner | Medium | Medium | state branch/object store + daily backup + full-rebuild path |
| R8 | Cost/quota blowup | Low | Medium | quotas, budgets, preflight checks, alerts |
| R9 | Legal/ToS violation | Low | High | see §7; no Scholar scraping; respect robots; metadata-only |
| R10 | Secret leakage | Low | High | mask, redact cache, least privilege, rotation |
| R11 | Dataset growth beyond SQLite comfort | Low | Medium | DuckDB/Postgres path documented; detect via DB size alert |
| R12 | Single-maintainer bus factor | Medium | Medium | runbook, tests, docs, reproducible commands |

---

## 7. Licensing & compliance

| Source | Terms (verify at implementation) | We store |
|---|---|---|
| OpenAlex | CC0 for data; attribution appreciated | metadata + reconstructed abstracts (CC0-claimed; still attribute) |
| Crossref | metadata reuse permitted; see terms | DOI metadata, BibTeX (cite sources) |
| arXiv | API terms; metadata reuse; PDFs not redistributed | metadata, abstract (link to abs) |
| Semantic Scholar | API terms; attribution required; non-commercial caveats | counts, TLDR (attributed), ids |
| DBLP | free for research; attribution | bibliography metadata |
| OpenReview | venue content per venue license | titles/authors/links/review URLs |
| GitHub | API ToS; no bulk scraping abuse | repo URLs, stars (public) |
| Hugging Face | API terms | links |
| Proceedings sites | check each `robots.txt`/ToS | titles/authors/venue/links |

Rules:
- We store **metadata and links**, not copyrighted full text or PDFs.
- Always link to the canonical publisher/preprint page.
- Attribute sources in the UI (README/sidecar `citation_source`).
- Respect `robots.txt`; throttle; identify with a real contact (`mailto`).
- Provide a takedown path: an `exclusions.yaml` of DOIs/URLs the crawler MUST drop, checked in `emit`.

---

## 8. Open decisions (resolve before M2)

1. Publish strategy: PR+auto-merge (recommended) vs direct-to-main.
2. Enrichment sidecar now vs defer (recommended defer).
3. Multi-topic membership cap (recommended 2).
4. Own-mirror README generation: off by default.
5. State persistence backend: state branch vs S3/R2 (pick based on DB size).
6. S2 API key availability (determines whether S2 is primary or degraded).
7. Minimum venue/recency filters per topic (esp. `federated` volume).
