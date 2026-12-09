# 08 — Outputs & Publishing

This document turns the canonical store into the contract files and ships them to the consumer repo safely.

---

## 1. Emission (store → wire)

Command: `paper-crawler emit --run-id <id> [--topics a,b] [--emit-derived] [--emit-enriched]`

Steps per topic:
1. Select canonical papers with `paper_topics.topic = <key>` and `quarantined = 0`.
2. Sort by `date_key DESC, lower(title) ASC, has_code DESC` (deterministic).
3. Build each `Row` from the contract mapping (§2).
4. Assemble wrapper `{ "key": <key>, "papers": [...] }`.
5. Write to `data/snapshots/<run_id>/<key>.json` (staging), not directly to the repo.
6. Compute `topics.json` counts from the emitted rows.

After all topics:
7. Write `topics.json`.
8. Run the validation gate (`10`) against the staging dir.
9. Only on success proceed to publish (`§6`).

### 1.1 Serialization details
- `json.dump(..., ensure_ascii=False, separators=(",", ":"))` ⇒ compact, UTF-8.
- Deterministic key order for `topics.json` objects: `key,title,about,count,with_code,new_30d,repo,updated` (matches current files).
- Arrays: `also` deterministic by `(label, url)`; `links` object keys ordered by the canonical label priority (`03 §1`).
- No `NaN`/`Infinity`; convert any non-finite to `null`/omit.
- One trailing newline is allowed but not required; keep consistent (recommend none, matching current files).

---

## 2. CanonicalPaper → Row mapping

```python
def to_row(p: CanonicalPaper) -> list:
    row = [
        clean_title(p.title),                       # 0
        p.authors_string,                           # 1 (string, comma-joined)
        p.date,                                     # 2 (YYYY[ -MM[ -DD]])
        p.venue or "",                              # 3
        ordered_links(p.links),                     # 4 {label: url}
        p.code or "",                               # 5
        p.seen,                                     # 6 YYYY-MM-DD
    ]
    if p.also:                                      # 7 optional
        row.append([[label, url] for label, url in p.also])
    elif p.first:                                   # must not skip position 7 if adding 8
        row.append([])
    if p.first:                                     # 8 optional
        if len(row) == 7: row.append([])            # pad if missing 7
        row.append(p.first)
    return row
```

Rule: never emit a 9-element row with an empty `also` unless `first` exists; current data does exactly this (616 rows of length 8 = `also` only; 5,824 of length 9).

---

## 3. Counts

Recompute from the **emitted** rows (post-filter), never from the DB total:

```python
count     = len(rows)
with_code = sum(1 for r in rows if "github.com" in r[5].lower())  # GitHub repos only
new_30d   = sum(1 for r in rows if r[6] >= (updated_date - timedelta(days=30)).isoformat())
updated   = max(r[6] for r in rows)   # max seen
```

`updated` MUST equal the max `seen`. If a run emits no rows (should never happen for a real topic), keep the previous `topics.json` entry and fail the gate.

---

## 4. Topic README generation (optional mode)

The `mtuann/*` topic repos contain a README with a "Newest 200 papers with code" table. Reproduce it when `--emit-readme` is enabled. Observe the exact structure:

```markdown
# RAG Papers

Retrieval-augmented generation: retrievers and indexes for LLMs, RAG pipelines, GraphRAG, agentic and multimodal RAG, evaluation, robustness and security.

**1,401 papers with code** out of 23,427 indexed · updated **November 28, 2026** · **[Browse and search all papers →](https://mtuann.github.io/papers/?topic=rag)**

**More lists:** [LLM Serving](…) · [Agent CDN](…) · [Backdoor Learning](…) · [Machine Unlearning](…) · [Federated Learning](…)

## Newest 200 papers with code

| Date | Paper | Venue | Code |
|---|---|---|---|
| 2026-11-26 | [Title](doi-url)<br><sub>Author A, Author B</sub> | Venue | [![stars](https://img.shields.io/github/stars/owner/repo?style=flat&label=%E2%98%85)](https://github.com/owner/repo) |
```

Generation rules:
- Sort by `date` desc; filter to `code != ""`; take 200.
- Title link: prefer a canonical DOI/arXiv/proceedings URL; else OpenAlex; else the first `links` value.
- Authors: first 3 then `et al.` (matches observed `Author A, Author B, Author C et al.`).
- Venue: wire `venue` as-is.
- Code cell: shields.io stars badge pointing at the repo; omit cell content if malformed.
- Header counts: `with_code` / `count` / `updated` formatted as `Month D, YYYY`.
- Footer cross-links must reference the configured topic repos.
- Escape `|` and newlines inside table cells; strip HTML from titles.

Publishing target for READMEs is **configurable**; default **off** (we do not own `mtuann/*`). Enable per-repo via `settings.publish.readmes: [{repo, path, topic}]`.

---

## 5. Derived artifacts (frontend-owned)

The consumer's `prebuild` already generates:
- `public/data/index.json`, `<topic>-index.json`, `<topic>-<year>.json` (`scripts/build-index.mjs`; year shards only for `federated`, `rag`).
- `public/feed.xml`, `feed-<topic>.xml`, `feed-<topic>.atom.xml` (`scripts/build-feed.mjs`; 50/topic, 100 overall, `BASE_URL=https://ajeetkbhardwaj.github.io/papers`).
- `public/sitemap.xml`, `public/robots.txt` (`scripts/build-seo.mjs`; hardcoded topic list).

The crawler MUST NOT publish these in default mode. `--emit-derived` exists only for local preview and writes to a separate `data/snapshots/<run_id>/derived/` directory, never to `public/`.

---

## 6. Publishing to `ajeetkbhardwaj/papers`

### 6.1 Target config

```yaml
# config/settings.yaml (excerpt)
publish:
  repo: ajeetkbhardwaj/papers
  branch: main
  data_path: public/data
  strategy: pr              # pr | direct
  auto_merge: true          # merge PR when required checks pass
  commit_author:
    name: paper-crawler
    email: bot@users.noreply.github.com
  pr_labels: [automated, data]
  pr_title: "data: crawl <YYYY-MM-DD> (<n> papers)"
```

### 6.2 Recommended flow: branch + PR + auto-merge

1. Clone/fetch `ajeetkbhardwaj/papers` into a temp dir (shallow).
2. Create branch `data/crawl-<run_id>` from `main`.
3. Replace exactly these files under `public/data/`: `topics.json` and the six `<topic>.json` (and sidecars if enabled). Do not touch anything else.
4. Commit with a message including counts and run id; push.
5. Open a PR (GitHub REST or `gh pr create`) with:
   - body: run id, crawler SHA, contract version, per-topic deltas (added/removed/changed), validation summary, links to the run report;
   - labels from config.
6. Required status checks (frontend CI: `npm ci && npm run build` + its own guards) must pass.
7. Auto-merge (squash) when green; delete the branch.
8. On merge, the consumer's Pages workflow rebuilds and deploys `/papers`.

Using `peter-evans/create-pull-request` in CI is acceptable; the crawler's `publish/github.py` implements the same via API so it also works outside Actions.

### 6.3 Direct mode (only if explicitly allowed)

If `strategy: direct`, commit straight to `main` **only after** the validation gate passes and the diff is within `max_delta` thresholds (§7). Use the GitHub Contents API to update multiple files atomically in one commit (one tree/commit), never file-by-file.

### 6.4 Atomicity
- Stage all six files + `topics.json` in `data/snapshots/<run_id>/`.
- Validate the whole snapshot before any write.
- Publish as a single commit (all files together) so the site never sees a half-updated dataset.
- If any file fails validation, abort the entire publish; leave `main` untouched.

### 6.5 Idempotency
- If the computed snapshot is byte-identical to `main`, skip the PR (no empty commits).
- If only `seen` changed within the same day, config `seen.refresh_policy` decides whether to publish (default: no-op to avoid churn).

### 6.6 Cache & rebuild
- GitHub Pages serves with `Cache-Control: max-age=600` (observed). The frontend loader uses `fetch(..., { cache: 'no-cache' })`, so new data is picked up on reload after the Pages build.
- The publish PR body includes the Pages workflow URL so the operator can confirm deployment.

---

## 7. Publish safety thresholds

Configurable in `settings.publish.guards`:

```yaml
max_delta_pct: 15        # |new-old|/old per topic; above => block (or require --allow-shrink/--force)
min_count_ratio: 0.85    # emitted count must be >= ratio * previous count
max_quarantine_ratio: 0.02
max_new_per_day: 5000    # guard against runaway discovery
require_validation: true
```

`--force` (manual, logged) bypasses guards but still requires structural validation. Use only for legitimate taxonomy changes or a scheduled rebuild.

---

## 8. Stale references to fix in the consumer repo

The consumer currently points at a non-existent `mtuann/papers-crawler`. Fix in the coordinated frontend PR that adopts this crawler:

| File | Line | Current | Change to |
|---|---|---|---|
| `README.md` | ~44 | `generated by external crawler \`../run.sh --push\`` | reference `ajeetkbhardwaj/paper-crawler` and the documented commands |
| `scripts/build-seo.mjs` | ~44 | `# Crawler: https://github.com/mtuann/papers-crawler` | `# Crawler: https://github.com/ajeetkbhardwaj/paper-crawler` |
| `.github/workflows/deploy.yml` | comment | mentions `mtuann/papers-crawler` | update/remove |

Also update the README "Data Pipeline" section to describe the real process and the exact `Row` contract (link to `02`).

> Only edit these when doing the frontend adoption PR; the crawler repo itself does not modify the frontend at runtime.

---

## 9. Release metadata

For every publish write `data/releases/<run_id>.json`:

```json
{
  "run_id": "01J...",
  "published_at": "2026-11-30T03:12:00Z",
  "consumer_repo": "ajeetkbhardwaj/papers",
  "consumer_commit": "<sha>",
  "pr_url": "https://github.com/ajeetkbhardwaj/papers/pull/123",
  "contract_version": 1,
  "crawler_sha": "<sha>",
  "config_hash": "<sha256>",
  "topics": {
    "rag": {"count": 23427, "added": 120, "removed": 3, "changed": 45}
  },
  "validation": {"ok": true, "checks": 14}
}
```

---

## 10. Deployment topology (decided)

The system is **batch → commit JSON**, not an API:

- The crawler runs on GitHub Actions (recommended) and commits `public/data/*.json` to the consumer repo.
- The consumer's Pages workflow runs `npm run build`; `prebuild` reads the six JSON files from disk, then the static site is served from `/papers/`.
- The browser loads `${basePath}/data/<topic>.json` same-origin (`lib/data.ts:34,72-81`). There is no runtime API call to the crawler.
- **Vercel is optional compute only.** If used to host the crawler's cron/serverless run, it MUST still commit the files to `ajeetkbhardwaj/papers` (GitHub API). It must NOT be introduced as a browser-facing data API, because that would require CORS + `dataUrl` + prebuild changes and would forfeit atomic publishing.

Do not add a "fetch from Vercel at runtime" path to the frontend under this model.

## 11. Rollback

- The publish is a normal git commit/PR; revert it (`git revert <sha>` or “Revert” in the PR) ⇒ Pages rebuilds the previous dataset.
- Keep the last 30 snapshots and their manifests so a revert can be re-driven by `paper-crawler publish --from-snapshot <run_id>` without a fresh crawl.
- Document the rollback in the runbook (`11 §4`).
