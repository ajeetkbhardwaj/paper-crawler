# 06 — Enrichment

Enrichment adds value **after** identity is resolved and the paper is classified. It is the most rate-limit-sensitive part of the system, so every step is budgeted, cached, and incremental.

> **Contract note:** in contract v1 the wire `Row` exposes none of these fields (see `02 §9`). Enrichment is stored internally and MAY be emitted as an on-demand **sidecar** (`public/data/enriched/...`) when explicitly enabled. It is never injected inline in v1.

---

## 1. Enrichment tasks & sources

| Task | Primary source | Fallback | Field(s) |
|---|---|---|---|
| Citation count | OpenAlex `cited_by_count` | S2 `citationCount` | `citations`, `citation_source`, `citation_updated` |
| Abstract | OpenAlex `abstract_inverted_index` | S2 `abstract`, arXiv `summary`, Crossref `abstract` | `abstract` |
| Code repo | explicit source link / PWC / HF | GitHub exact-title search | `code`, `code_repo`, `code_stars`, `code_updated` |
| Related papers | S2 `references`/`citations` | OpenAlex `related_works`/`referenced_works` | `related` |
| BibTeX | Crossref content negotiation | generated from canonical fields | `bibtex` |
| TLDR | S2 `tldr` | LLM one-liner (budgeted) | `tldr` |
| Venue id | OpenAlex `primary_location.source.id` | DBLP venue | `venue_id` |
| Review URL | OpenReview `forum` | — | `review_url` |
| Discussion | HF papers page | — | `discussion` |
| Version | arXiv version / OpenReview revision | — | `version` |

---

## 2. Scheduling & budgets

| Task | Cadence | Scope | Budget |
|---|---|---|---|
| Citations | weekly | all canonical papers | OpenAlex batch (see §2.1) |
| Abstracts | once per paper, refresh if missing | canonical papers lacking abstract | OpenAlex/S2 |
| Code match | on new/changed papers | rows with no `code` | GitHub budget |
| Code stars | weekly | existing `code` set (~4.4k) | GitHub REST 5k/h |
| Related | monthly (or on demand) | per topic top-N or all | S2 budget |
| BibTeX | on demand when sidecar requested | single paper | Crossref 1 call |
| TLDR | once per paper | papers with abstract | S2 |

### 2.1 OpenAlex batch hydration
OpenAlex supports filtering many ids in one request:
`GET /works?filter=ids.openalex:W1|W2|...&select=id,cited_by_count,abstract_inverted_index,related_works,primary_location&per-page=50`
- Batch ≤ 50 ids per call; ~2 req/s; 59k papers ⇒ ~1,200 calls weekly, easily within budget.
- Record `citation_updated = run_date` for every hydrated paper (even if the count is unchanged) so staleness is measurable.

### 2.2 S2 budget
Without a key, S2 is unusable at scale (shared 1 rps). Policy: if `S2_API_KEY` is absent, run S2 tasks in `degraded` mode (only for the top 200 newest per topic) and mark the run report accordingly.

---

## 3. Abstracts

### 3.1 OpenAlex inverted index reconstruction
OpenAlex gives `abstract_inverted_index = {"word": [pos1, pos2, ...], ...}`.

```python
def reconstruct(inv: dict[str, list[int]] | None) -> str | None:
    if not inv: return None
    size = max(p for ps in inv.values() for p in ps) + 1
    out = [""] * size
    for word, positions in inv.items():
        for p in positions:
            if 0 <= p < size:
                out[p] = word
    text = " ".join(w for w in out if w).strip()
    return text or None
```

### 3.2 Cleaning
- Decode HTML entities; strip tags (`<jats:p>`, `<sub>`, `<sup>`), keep their text.
- Collapse whitespace; strip leading `Abstract`/`ABSTRACT`.
- Strip leading/trailing boilerplate (`©`, `Preprint submitted to`, copyright lines).
- Keep LaTeX as-is (frontend renders plain text); limit to 4,000 chars (store full in `data/enriched/raw` if longer, emit truncated).
- Reject abstracts shorter than ~120 chars or that are clearly truncated (`…` mid-word) unless no alternative exists.

### 3.3 Precedence
Publisher/OpenAlex abstract → S2 → arXiv summary → Crossref. Store the chosen `abstract_source` and `abstract_updated`.

### 3.4 TLDR
- Use S2 `tldr.text` when present.
- Otherwise, optional LLM summarizer over the cleaned abstract (batched, cached, budget: only for top-N per topic per week). Store `tldr_source`.

---

## 4. Code repositories & stars

### 4.1 Candidate generation (priority)
1. **Explicit** repo/code URL already in a `SourceRecord` (venue proceedings often include a GitHub link; OpenReview/arXiv sometimes do).
2. **Hugging Face** papers page links (models/spaces) — store as `HuggingFace` link, and a Space may be treated as a demo, not code.
3. **Papers with Code** reference if available (best-effort).
4. **GitHub search** (budgeted): query `"<exact title>" in:name,description,readme` or `"<first author lastname>" "<title token>"`; accept only if normalized title similarity ≥ 0.90 and the repo isn't a generic fork/list.

### 4.2 Validation
For every candidate repo `owner/name`:
- `GET /repos/{owner}/{name}` → exists? `archived`? `stargazers_count`, `pushed_at`, `full_name`, `html_url`.
- Reject: archived with 0 stars unless it's the only candidate; forks without upstream activity; repos whose name matches a survey/list (`awesome-`, `papers`, `reading-list`) unless title match is exact.
- Canonicalize to `https://github.com/{full_name}`.

### 4.3 Selection when multiple
Rank by: explicit-source (3) > PWC/HF (2) > search (1); then non-archived; then stars; then most recent `pushed_at`. Store runner-ups in `code_candidates` for audit.

### 4.4 Stars refresh
- Weekly over the `code` set (~4.4k). Batch `GET /repos/{owner}/{repo}` at ~4 rps with 4 concurrency ⇒ ~20 min, within 5k/h.
- Update `code_stars`, `code_updated = pushed_at`, `stars_checked_at`.
- If a repo 404s or is archived and a better candidate exists, re-run §4.3 for that paper only.

### 4.5 Observed baseline
Current GitHub-repo `with_code` per topic: `llm_serving 780`, `rag 1401`, `agent_cdn 25`, `backdoor_attack 448`, `unlearning 371`, `federated 1118` (total 4,143). The raw non-empty `code` count is 4,423 because 280 rows point at CatalyzeX aggregate pages. Use 4,143 as the star-refresh recall baseline; a healthy run should not drop `with_code` materially.

---

## 5. Related papers

- **S2** `references` and `citations` for a paper → map `externalIds` to canonical ids → keep only ids present in the corpus (so links resolve in the UI).
- **OpenAlex** `referenced_works` and `related_works` as fallback.
- Store top 10 per paper (configurable), ordered by: shared topic, recency, then citation count.
- Because this requires per-paper calls, run it:
  - on demand for the detail sheet (lazy), and/or
  - monthly for the top N newest per topic (N=2,000) to keep it fresh where users look.
- Cache aggressively; references change rarely.

---

## 6. BibTeX

### 6.1 Preferred: DOI content negotiation
`GET https://doi.org/<doi>` with `Accept: application/x-bibtex` → authoritative entry. Cache by DOI (immutable). Strip the `@misc`-only junk for repository DOIs when a better type exists.

### 6.2 Fallback: generate
```bibtex
@article{<key>,
  title   = {<title>},
  author  = {<Last, First and Last, First>},
  journal = {<venue>},
  year    = {<year>},
  doi     = {<doi>},
  url     = {<primary url>}
}
```
- `key = <firstauthorlastname><year><firsttitleword>` slugified, deduped.
- Escape braces, `&`, `%`, `_`, `#`, `$`.
- Type: `@inproceedings` for proceedings venues, `@article` otherwise, `@misc` for preprints/repositories.

### 6.3 Emission
BibTeX is **on demand** (sidecar/detail), never bulk-embedded. Cache in `paper_bibtex`.

---

## 7. Venue & review metadata

- `venue_id`: OpenAlex `primary_location.source.id` (e.g., `S12345`).
- `review_url`: OpenReview forum URL when the paper has an OpenReview record; store the decision in `extra.openreview_decision`.
- `version`: arXiv version suffix (`v3`) and/or OpenReview revision number.
- `discussion`: HF papers discussion URL when present.

---

## 8. Enrichment store & sidecar emission

Tables: `paper_enrichment` (one row per paper: abstract, citations, tldr, …), `citation_history`, `code_candidates`, `related_edges`, `paper_bibtex` (see `07`).

Sidecar layout (opt-in `--emit-enriched`):

```
public/data/enriched/
├── index.json                         # { "<paper-id>": "<sidecar-relative-path>" } (optional shard)
└── <topic>/
    └── <sha1(paper-id)[:16]>.json     # enrichment object for one paper
```

Object:
```json
{
  "schema_version": 1,
  "id": "doi:10.1007/s11263-026-03125-2",
  "abstract": "…",
  "abstract_source": "OpenAlex",
  "abstract_updated": "2026-11-30",
  "citations": 12,
  "citation_source": "OpenAlex",
  "citation_updated": "2026-11-30",
  "tldr": "…",
  "related": ["arxiv:2502.21012", "doi:…"],
  "code_stars": 128,
  "code_updated": "2026-10-01",
  "review_url": "https://openreview.net/forum?id=…",
  "venue_id": "S12345",
  "bibtex": "@inproceedings{…}"
}
```

The detail sheet fetches `enriched/<topic>/<hash>.json` lazily. Until the frontend supports it, sidecars are local artifacts only (not published), or published inertly under `public/data/enriched/`.

---

## 9. Provenance & audit

Every enriched field stores `(value, source, updated_at, run_id)` so the UI/audit can show "citations from OpenAlex, 2026-11-30". Never overwrite with a lower-confidence source on the same day; on a newer day, update and append to `citation_history`.

---

## 10. Enrichment failure policy

- Missing enrichment never blocks publication of the core `Row`.
- A failed enrichment task is logged and retried next cycle; exponential cooldown per paper on repeated failures (e.g., 3 strikes ⇒ next retry in 7 days).
- Respect quotas: if a source budget is exhausted, stop that task, keep partial results, record `enrichment_partial=true` in the run report.
