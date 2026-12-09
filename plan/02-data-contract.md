# 02 — Data Contract (normative)

This document is **normative**. The crawler MUST emit files that satisfy it exactly. If a change is required that would violate this contract, the frontend must be updated in the same release and this document bumped to `v2`.

Everything below is derived from the live consumer code (`ajeetkbhardwaj/papers` = `mtuann/papers`) and the shipped dataset.

---

## 1. Files

Published into the consumer repo at `public/data/`:

```
public/data/
├── topics.json          # array of topic descriptors (6 entries)
├── llm_serving.json     # { "key": "...", "papers": [ Row, ... ] }
├── rag.json
├── agent_cdn.json
├── backdoor_attack.json
├── unlearning.json
└── federated.json
```

Derived files (`index.json`, `<topic>-index.json`, `<topic>-<year>.json`, `feed*.xml`, `sitemap.xml`, `robots.txt`) are **produced by the frontend's `prebuild` scripts**, not by the crawler. The crawler MUST NOT emit them in the default mode. An optional `--emit-derived` mode may produce them for local preview only (see `08`).

Encoding rules:
- UTF-8, no BOM.
- Compact JSON (`JSON.stringify(value)` equivalent: no indentation, no trailing newline requirement, but a trailing newline is permitted).
- Object key order for the wrapper is `{ "key", "papers" }` (informational; parsers are order-insensitive).
- Stable array ordering: `papers` sorted by `date` **descending**; ties broken by `title` ascending (case-insensitive) then `code` presence (`code` first) for determinism.

---

## 2. `topics.json`

An **array** (not an object) of six objects:

```json
[
  {
    "key": "llm_serving",
    "title": "LLM Serving",
    "about": "Systems for serving large language models: request scheduling and SLOs, KV-cache and in-context caching, speculative decoding, disaggregated prefill/decode, and RAG / compound-AI serving.",
    "count": 7298,
    "with_code": 780,
    "new_30d": 1042,
    "repo": "mtuann/llm-serving-papers",
    "updated": "2026-11-28"
  }
]
```

| Field | Type | Required | Meaning | Source of truth |
|---|---|---|---|---|
| `key` | string | yes | Topic identifier; also the filename stem | `config/topics/<key>.yaml` |
| `title` | string | yes | Display title | config |
| `about` | string | yes | One-sentence description shown in UI/feeds | config |
| `count` | integer | yes | `papers.length` **after** emit filtering | computed |
| `with_code` | integer | yes | rows whose `code` is a GitHub repository URL (legacy semantics; CatalyzeX aggregator pages are not counted) | computed |
| `new_30d` | integer | yes | rows with `seen >= updated − 30 days` (UTC, inclusive) | computed |
| `repo` | string | yes | `owner/name` pointer (legacy browse link) | config |
| `updated` | string `YYYY-MM-DD` | yes | run date / max `seen` in the topic (UTC) | computed |

Ordering: preserve a stable canonical order. The current order is `llm_serving, rag, agent_cdn, backdoor_attack, unlearning, federated`. New topics MAY append. The frontend and `build-seo.mjs` currently hardcode a topic list, so **adding a topic also requires a frontend change** — treat new topics as a coordinated change.

Definition of `new_30d`: current data uses `updated − 30d` semantics on the crawl date, not strict calendar months and not the publication date. Implement as `seen >= (updated − timedelta(days=30))`, comparing ISO date strings lexicographically. `with_code` follows the shipped data: only GitHub repository URLs count (the legacy `code` field also contains CatalyzeX aggregate pages, which are preserved but not counted).

---

## 3. `<topic>.json`

```json
{
  "key": "agent_cdn",
  "papers": [
    ["LLM Semantic Caching with Graph-Based Invalidation in Transactional Microservices — Replication Package", "Albin Joseph", "2026-11-28", "Zenodo", {"OpenAlex": "https://doi.org/10.5281/zenodo.24614374"}, "", "2026-11-28"],
    ["Norn: Context-Length-Aware Optimization of Weight and KV Cache Placement for Offloaded LLM Inference", "Naoto Sugiura, Hiroki Matsutani", "2026-11-24", "arXiv", {"OpenAlex": "https://arxiv.org/abs/2611.32295", "Semantic Scholar": "https://www.semanticscholar.org/paper/94c25b4b7e94be6c608e9f1654ca1d2930f2431d"}, "", "2026-11-28"],
    ["FedDyMem: Efficient Federated Learning with Dynamic Memory and Memory-Reduce for Unsupervised Image Anomaly Detection", "Silin Chen, Andy Liu, Kangjian Di, Yichu Xu, Han-Jia Ye, Wenhan Luo, Ningmu Zou", "2026-11-23", "International Journal of Computer Vision", {"Crossref": "https://doi.org/10.1007/s11263-026-03125-2", "arXiv": "https://doi.org/10.48550/arXiv.2502.21012", "Semantic Scholar": "https://www.semanticscholar.org/paper/42ce0cbffdd39a4058099ed60c7e361db9aa6825"}, "", "2026-01-23", [], "2025-02-01"]
  ]
}
```

`key` MUST equal the filename stem and the `topics.json[].key`.

---

## 4. The `Row` tuple

A row is a JSON **array** with **7 to 9** elements. Position is semantic; never reorder.

| Index | Field | Type | Required | Semantics |
|---|---|---|---|---|
| `0` | `title` | string | yes | Paper title, plain text (no HTML/Markdown/LaTeX math), trimmed, non-empty |
| `1` | `authors` | string **or** string[] | yes | Author list. Current data is a comma-joined **string**; an array is accepted by the loader and joined with `, `. Use a string in v1 for byte-compat; MAY use array if it round-trips identically. `""` allowed when the venue is an anonymous submission |
| `2` | `date` | string | yes | Primary date. MUST match `^\d{4}(-\d{2}(-\d{2})?)?$` (observed: `YYYY`, `YYYY-MM`, `YYYY-MM-DD`) |
| `3` | `venue` | string | yes | Venue / publication-venue label. `""` allowed (unknown). Drives `kindOf()` and `venueFamily()` in the frontend |
| `4` | `links` | object `{source: url}` | yes | Map of **canonical source label → absolute URL**. MAY be `{}` |
| `5` | `code` | string | yes | Absolute URL of a code repository, or `""`. MUST be `https?://…` when non-empty |
| `6` | `seen` | string `YYYY-MM-DD` | yes | Crawl/observation date: the day the crawler confirmed this row |
| `7` | `also` | `[string, string][]` | optional | Alternate/duplicate/source links as `[label, url]` pairs. Omit or `[]` when none |
| `8` | `first` | string `YYYY[-MM[-DD]]` | optional | First-seen / earliest-known version date (e.g., original arXiv submission), at the source's precision. Omit when unknown |

Observed distribution in the shipped 78,409 rows: length 7 → 71,969; length 8 → 616; length 9 → 5,824. Implementations SHOULD omit trailing `[]`/`""` elements (prefer length 7) to match the existing footprint, but MUST accept 7/8/9 on read.

### 4.1 Field-level rules

- **title**: collapse internal whitespace to single spaces; normalize Unicode to NFC; strip surrounding quotes/brackets; do not truncate (the UI clamps). Never empty for a real paper (see §8 for quarantine).
- **authors**: `"First Last, First Last"`. Normalize author name order to natural order for display. For anonymous submissions emit `""`; the loader substitutes `"Anonymous (under review)"` when the venue ends in `submission)`.
- **date**: prefer the **published/venue** date; keep the source's precision (year-only stays `YYYY`). Do not fabricate month/day.
- **links**: keys MUST come from the canonical label set in §5. One entry per source label (no duplicates). URLs absolute (`http`/`https`). Deduplicate by label, keeping the highest-priority URL.
- **code**: single best repository URL; prefer the canonical GitHub repo (strip `.git`, trailing punctuation, query/fragment).
- **seen**: always the current run date for rows touched by this run; preserves "new since last visit" and feed freshness.
- **also**: `[[label, url], …]` for secondary provenance/versions (e.g., a Crossref DOI that differs from the OpenAlex DOI, a publisher landing page). Labels SHOULD be source labels; free-form labels are tolerated.
- **first**: earliest known date for the work across all versions/sources, at the source's precision (`YYYY`, `YYYY-MM`, or `YYYY-MM-DD`). Only emit when it differs meaningfully from `date`.

---

## 5. Canonical `links` labels

Derived from 78,409 rows. The loader only extracts IDs from a subset; the rest are display links.

| Label (casing) | Observed | Loader uses it for | Notes |
|---|---|---|---|
| `OpenAlex` | 59,656 | `openalex_id` | value often `https://openalex.org/W…` **or** a DOI URL — both handled |
| `Crossref` | 39,849 | `doi` | `https://doi.org/…` |
| `Semantic Scholar` | 18,901 | `s2_id` | 40-hex corpus id |
| `SemanticScholar` | 271 | `s2_id` | alias label, tolerated |
| `DBLP` | 17,079 | `dblp_key` | `https://dblp.org/rec/…` |
| `OpenReview` | 16,980 | — (display only) | forum/PDF URL |
| `arXiv` | 16,018 | `arxiv_id` | `abs/`/`pdf/`/DOI form all handled |
| `Publisher` | 1,443 | — | publisher landing page |
| `HuggingFace` | 1,305 | — | HF papers page |
| `ICML`, `NeurIPS`, `ACL`, `EMNLP`, `NAACL` | 566–289 each | — | proceedings pages |
| `MLSys`, `USENIX-Security`, `OSDI`, `NSDI`, `ATC` | 19–68 each | — | proceedings pages |

Emit rules:
- Emit only labels in this table unless a new source is added deliberately (adding labels is non-breaking; the loader ignores unknown labels).
- Prefer these exact casings. If multiple aliases are available, emit the preferred one (`Semantic Scholar`, not `SemanticScholar`).
- Never emit `doi` lowercase as a key; use `Crossref` for DOI links (this matches the data the loader's `extractIds` expects: it lowercases keys and matches `doi`/`crossref`).

---

## 6. Invariants (machine-checkable; publish gate)

For every emitted file:

1. `papers` is an array; every element is an array of length 7, 8, or 9.
2. `row[0]` is a non-empty string, no HTML tags, length ≤ 1000.
3. `row[1]` is a string or array of strings; joined length ≤ 5000.
4. `row[2]` matches `^\d{4}(-\d{2}(-\d{2})?)?$` and is a valid calendar date at its precision.
5. `row[3]` is a string, length ≤ 300, no HTML.
6. `row[4]` is an object; every value matches `^https?://`; keys ⊆ canonical labels; no duplicate labels.
7. `row[5]` is `""` or matches `^https?://`.
8. `row[6]` matches `^\d{4}-\d{2}-\d{2}$` and equals this run's date for touched rows.
9. If length ≥ 8: `row[7]` is an array of `[string,string]` with URL as the second element.
10. If length ≥ 9: `row[8]` matches `^\d{4}(-\d{2}(-\d{2})?)?$` and is not after `row[2]` at comparable precision.
11. No exact duplicates: the tuple `(lower(title), date, lower(venue))` is unique within a topic file.
12. `topics.json` `count` == file length; `with_code` == count of rows with a GitHub repository URL; `new_30d` recomputed from `seen`; `updated` == max `seen`.
13. Every row with a non-empty `code` must also have at least one of `OpenAlex`/`Crossref`/`arXiv`/`Semantic Scholar`/`DBLP` in `links` **unless** the row came from a venue-proceedings-only source (documented exception).
14. JSON parses in strict mode; UTF-8; no NaN/Infinity.

Failure of any invariant blocks publishing (§ `08`). The one exception is the M0 bootstrap of the shipped dataset: 2 titles exceed 1,000 characters, 3 titles contain HTML, and 16 venues exceed 300 characters. `validate --no-strict-limits` accepts those legacy rows; strict mode remains the publish gate for newly crawled data.

---

## 7. Frontend compatibility matrix (must not break)

| Consumer | Requirement | Source |
|---|---|---|
| `lib/data.ts: loadPapers` | destructures first 9 positions; `Object.entries(links)`; `date.slice(0,4)` for `year` | rows must have valid index-2 string |
| `lib/data.ts: extractIds` | parses `doi`/`crossref`, `arxiv`, `openalex`, `semantic scholar`/`semanticscholar`, `dblp` from `links` | labels/casing as §5 |
| `lib/data.ts: kindOf` | `venue` regex: repository-like → `other`; `arxiv` or `(submission|withdrawn|desk rejected)` suffix → `preprint`; else `published` | keep venue suffixes verbatim where meaningful |
| `lib/data.ts: venueFamily` | strips ` (submission|withdrawn|desk rejected)` and trailing `YYYY(-Spring|Fall)` | venue strings should end with year when applicable |
| `lib/data.ts: generatePaperId` | `doi` → `arxiv_id` → `openalex_id` → `title|date|venue` | at least one id strongly preferred |
| `scripts/build-index.mjs` | `INDEX_FIELDS = title,authors,date,venue,year,links,code,seen,id`; year shards only for `federated`,`rag` | row must expose those positions; `date` must start with year |
| `scripts/build-feed.mjs` | needs `date` parseable by `new Date()`; keeps 50/topic, 100 overall | date format must be ISO-ish |
| `scripts/build-seo.mjs` | hardcoded topic list + `BASE_URL` | adding topics requires frontend edit |
| `app/[topic]/page.tsx`, `generateStaticParams` | reads `topics.json` | `topics.json` must remain an array |

> The crawler MAY emit `authors` as an array; the loader joins it. However `build-index.mjs`/`build-feed.mjs` also join arrays, so both shapes are safe. Prefer string for minimal diff against legacy data.

---

## 8. Quarantine (rows that violate the contract)

A discovered record that cannot satisfy the invariants is **not dropped silently**:
- Write it to `data/quarantine/<topic>-<run_date>.jsonl` with a `reason` field and the raw source payload id.
- Exclude it from the emitted file.
- Surface the count in the run report; fail the run if quarantine ratio > `settings.max_quarantine_ratio` (default 2%).

---

## 9. Optional enrichment — sidecar, not inline

The frontend README advertises enriched fields (`abstract`, `citations`, `related`, `bibtex`, `tldr`, …), but **the shipped `Row` data does not contain them and `loadPapers` ignores any elements beyond index 8.** Do **not** append them to rows in v1 (they would be dead weight on every page load).

Instead, v1 defines an optional sidecar (built only when enabled; safe to add later):

```
public/data/enriched/<topic>/<paper-id-slug>.json
```

with a small object (`schema_version`, `id`, `abstract`, `citations`, `citation_source`, `citation_updated`, `related`, `code_stars`, `code_updated`, `bibtex`, `tldr`, `review_url`, `venue_id`, `discussion`). The detail sheet can fetch it on demand. This keeps the hot path small and the contract stable. Enabling the sidecar requires a frontend enhancement (out of scope for the crawler alone).

If inline enrichment is ever desired, it MUST be introduced as contract `v2` with a coordinated frontend change and a `Row` length of ≥10 documented here first.

---

## 10. Contract versioning

- `schema_version: 1` (implicit; no field in files — the 7–9 tuple is the version).
- **Additive, non-breaking:** new `links` labels; populating optional `also`/`first`; new sidecar files; new topics (with frontend update).
- **Breaking:** reordering/retyping row positions; changing date format; changing `topics.json` from array to object; adding inline row elements. Requires contract `v2` + frontend PR + migration script.
- Each publish records the contract version and the crawler git SHA in the PR body and in `data/releases/<run_date>.json`.

---

## 11. Canonicalisation quick reference (implementation aid)

| Input | Normalized |
|---|---|
| `https://doi.org/10.1000/ABC123.` | DOI `10.1000/abc123`; link `https://doi.org/10.1000/abc123` |
| `http://arxiv.org/abs/2502.21012v3` | `arxiv_id = 2502.21012`; link `https://arxiv.org/abs/2502.21012` |
| `https://openalex.org/W4387654321` | `openalex_id = W4387654321` |
| `https://www.semanticscholar.org/paper/Title/42ce0…6825` | `s2_id = 42ce0…6825` |
| `https://dblp.org/rec/conf/nips/Foo26.html` | `dblp_key = conf/nips/Foo26` |
| `"NeurIPS 2026"` (venue) | keep verbatim; `venueFamily` → `NeurIPS` |
| `"ICLR 2027 (submission)"` | keep; `kindOf` → `preprint` |
| `2026-1-5` | `2026-01-05` |
| `2026-11` | keep `2026-11` (month precision) |

See `05-pipeline-normalization-and-dedup.md` for the full algorithms.
