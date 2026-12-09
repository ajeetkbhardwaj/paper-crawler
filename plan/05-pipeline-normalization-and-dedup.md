# 05 — Pipeline, Normalization, Identity & De-duplication

This document specifies the deterministic core that turns noisy multi-source records into clean canonical papers and finally into contract `Row`s.

---

## 1. Stage graph

```
run
 ├─ 1. plan           # resolve run mode, topics, sources, quotas
 ├─ 2. discover       # sources → SourceRecord[] (checkpointed by watermark)
 ├─ 3. normalize      # SourceRecord[] → NormalizedRecord[]
 ├─ 4. resolve-id     # assign/collect identifiers, confidence
 ├─ 5. dedup+merge    # cluster into CanonicalPaper[]
 ├─ 6. classify       # canonical → topic memberships (04)
 ├─ 7. enrich         # canonical += citations/abstract/code/related (06)
 ├─ 8. emit           # CanonicalPaper[] → Row[] per topic (02)
 ├─ 9. validate       # invariants + gates (10)
 └─10. publish        # PR to consumer repo (08)
```

Each stage writes to the store and records a checkpoint. A run can stop/restart at any stage (`--from-stage`, `--to-stage`).

---

## 2. Internal canonical records

### 2.1 `SourceRecord` (one per source hit)

```python
class SourceRecord(BaseModel):
    source: str                       # "openalex" | "crossref" | ...
    source_id: str                    # native id
    retrieved_at: datetime            # UTC
    title: str
    authors: list[str]                # natural order, cleaned minimally
    date: str | None                  # raw date string from source
    date_precision: Literal["day","month","year"] | None
    venue: str | None
    venue_id: str | None
    links: dict[str, str]             # canonical label -> url (best-effort at this stage)
    code: str | None
    abstract: str | None
    citations: int | None
    citation_source: str | None
    references: list[str] | None      # external ids
    type: str | None                  # article/preprint/proceedings-article
    raw_ref: str                      # cache key pointing to raw payload
    extra: dict                       # source-specific (e.g., openreview decision)
```

### 2.2 `NormalizedRecord`
`SourceRecord` after §3 normalization plus `identifiers: Identifiers`.

### 2.3 `Identifiers`

```python
class Identifiers(BaseModel):
    doi: str | None          # lowercased, bare
    arxiv_id: str | None     # versionless
    openalex_id: str | None  # "W..."
    s2_id: str | None        # 40-hex
    dblp_key: str | None
    openreview_id: str | None
```

### 2.4 `CanonicalPaper` (post-dedup)
One per real-world work: `id` (canonical), merged `title/authors/date/venue`, union of `links`, `also`, `first`, `code`, all `identifiers`, `member_source_ids[]`, `topics[]`, enrichment fields, provenance.

### 2.5 `Row` (wire)
Defined in `02 §4`; produced only by the emitter, never stored.

---

## 3. Normalization rules

### 3.1 Text / title
1. Unicode **NFKC**; collapse whitespace; strip zero-width chars.
2. Decode HTML entities (`&amp;` → `&`); strip HTML tags and Markdown emphasis/links.
3. Remove outer `"…"`, `“…”`, `[…]`, `《…》` when balanced.
4. Preserve case; do **not** lowercase the stored title (display fidelity). Use a separate `title_key` for matching.
5. `title_key = lower(title)` → remove non-alphanumeric (keep spaces) → collapse spaces. Used only for blocking/matching.
6. Trailing period removed if present.

### 3.2 Authors
1. Input forms: `"Last, First"`, `"First Last"`, `{"given","family"}`, `["A","B"]`.
2. Store display form `"First Last"` (natural order) in a list.
3. Normalize: NFKC, strip titles/suffixes (`Jr.`, `III`), collapse whitespace, trim.
4. `author_key`: lower + strip diacritics (NFKD, drop combining marks) + remove punctuation.
5. Wire string: `", ".join(display_authors)`. If a source provides only a single organization as author, keep it as one entry.
6. Anonymous submissions: store `[]` (wire `""`); frontend renders `"Anonymous (under review)"` when venue ends in `submission)`.

### 3.3 Dates
1. Accept `YYYY`, `YYYY-MM`, `YYYY-MM-DD`, RFC3339, `Mon YYYY`, `Month YYYY`, `YYYY/MM/DD`.
2. Parse with explicit precision tracking; never invent missing day/month.
3. Validate calendar correctness (reject `2026-02-30`).
4. `date_key` for sorting = zero-padded `YYYY-MM-DD` where missing parts default to `01`/`01` **for comparison only**; the wire value keeps the original precision.
5. `first` = earliest known version date, preserving the source's precision (`YYYY`, `YYYY-MM`, or `YYYY-MM-DD`); never promote a partial date to day precision. Only emit when it differs meaningfully from `date`.

### 3.4 Venue
1. Trim; NFKC; collapse spaces.
2. Normalize known aliases via a YAML map (`config/venues.yaml`), e.g.:
   - `Proc. NeurIPS` / `Advances in Neural Information Processing Systems` → `NeurIPS`
   - `ICML` ↔ `International Conference on Machine Learning` → keep `"ICML <year>"` style
   - preserve decision suffixes: `(submission)`, `(withdrawn)`, `(desk rejected)`.
3. Append/keep the year when the source provides it: `"ICLR 2027 (submission)"`, `"NeurIPS 2026"`, `"CIKM 2026"`.
4. Repository names (`Zenodo`, `Figshare`, `Research Square`, …) kept **verbatim** so `kindOf` → `other`.
5. `venue_family` = strip ` (submission|withdrawn|desk rejected)` and trailing `YYYY(-Spring|Fall)` — must match the frontend's `venueFamily` regex exactly.

### 3.5 Identifiers
- **DOI:** strip `https?://(dx\.)?doi\.org/`, lowercase, URL-decode, trim trailing `.`, `,`, `;`. Validate `^10\.\d{4,9}/\S+$`.
- **arXiv:** extract from `abs/`, `pdf/`, `10.48550/arXiv.<id>`; strip `vN`. Validate `^\d{4}\.\d{4,5}$` (new scheme) or `^[a-z-]+(\.[A-Z]{2})?/\d{7}$` (old scheme).
- **OpenAlex:** `W\d+`.
- **S2:** 40-hex from URL or API `paperId`.
- **DBLP:** from `/rec/<key>.html` → `<key>`.
- **OpenReview:** `forum`/`note` id.

### 3.6 URLs
- Absolute only; add `https://` when scheme missing and host is known.
- Strip tracking params (`utm_*`, `ref`, `fbclid`), fragments for repo URLs.
- Canonicalize GitHub: lowercase owner/repo for comparison but keep original casing in the URL; strip `.git`, trailing punctuation.

---

## 4. Identity resolution

### 4.1 Canonical id (for `papers.id` and cross-topic identity)
Precedence (mirrors `lib/data.ts: generatePaperId`, but internal ids are namespaced):

```
doi:<doi>  >  arxiv:<arxiv_id>  >  openalex:<W>  >  s2:<id>  >  dblp:<key>  >  title-hash:<sha1(title_key|year)>
```

`title-hash` is internal-only (never emitted as a link) to keep de-dup stable for records without any external id.

### 4.2 Identifier confidence
| Evidence | Confidence |
|---|---|
| DOI match | 1.00 |
| arXiv match (exact, versionless) | 0.98 |
| OpenAlex match | 0.95 |
| DBLP match | 0.93 |
| S2 match | 0.90 |
| title+year+author fuzzy ≥ 0.95 with ≥1 shared author | 0.80 |
| title+year fuzzy only | 0.60 (manual review if used to merge) |

---

## 5. De-duplication & merge

### 5.1 Problem
The same work arrives as: an arXiv preprint, an OpenAlex work, a Crossref DOI, a DBLP record, an OpenReview submission, and a proceedings entry — with variant titles, author order, and dates.

### 5.2 Algorithm (union-find over blocking keys)
1. **Exact pass:** group by each strong identifier (DOI, arXiv, OpenAlex, DBLP, S2, OpenReview). Any shared identifier ⇔ same cluster (union).
2. **Blocking pass:** for records still ungrouped, block by `(year ± 1, first_title_token, author_key_of_first_author_lastname)`. Within a block compute:
   - `title_sim = rapidfuzz.fuzz.token_set_ratio(title_key_a, title_key_b)/100`
   - `author_sim = Jaccard(author_key sets)` (empty sets → neutral)
   - `venue_family_equal` (bool)
   - `date_close` = |dates| ≤ 400 days (preprint↔published)
3. **Merge if** `title_sim ≥ 0.92` AND (`author_sim ≥ 0.5` OR either author set empty) AND (`venue_family_equal` OR `date_close`). Union-find merges transitively.
4. **Guard against over-merge:** if `title_sim ≥ 0.98` but `year gap > 2` and different author sets → do NOT merge (likely distinct works with generic titles).
5. **Manual review:** clusters with `0.85 ≤ title_sim < 0.92` go to `review_queue` (cluster-level), not merged automatically.

Complexity: O(n) blocking + intra-block O(k²). At 78k–500k rows with good blocking this is minutes in `polars` + `rapidfuzz`.

### 5.3 Merge precedence (per field)

| Field | Winner rule |
|---|---|
| `title` | longest clean title from the source with highest identity confidence; if a DOI exists, prefer Crossref/publisher title; else prefer the one with correct capitalization (most uppercase-initial tokens) |
| `authors` | the source with the most complete list (most authors); preserve its order; union if one is a strict superset after normalization |
| `date` (wire) | prefer the **published** (venue) date over preprint; if none, earliest full date; keep precision |
| `first` | earliest date across all versions (`arxiv v1`, OpenReview `cdate`, Crossref `published-online`), preserving source precision; emitted only if `< date` |
| `venue` | highest-tier venue that is *actual publication*; if only preprint, `arXiv`; keep decision suffixes from OpenReview |
| `links` | union, one URL per canonical label, priority per `03 §1` (DOI→Crossref; OpenAlex; S2; DBLP; OpenReview; arXiv; proceedings; Publisher; HuggingFace) |
| `code` | highest-confidence repo: explicit source link > PWC/HF > title search; prefer non-archived, more stars; strip to repo root |
| `citations` | max across sources of the **same snapshot day**; store source + date; never mix dates |
| `abstract` | longest abstract with valid sentence structure; prefer publisher/OpenAlex over truncated snippet |

Conflict logging: every overridden value writes a `merge_decision` row (`paper_id`, `field`, `source`, `old`, `new`, `rule`, `run_id`) for auditability.

### 5.4 `also` assembly
- For each cluster, secondary source URLs that are not the chosen `links` value but point to a distinct record are candidates for `also`.
- Include: alternate DOI (e.g., Crossref DOI ≠ OpenAlex DOI), preprint vs publisher landing duplicates, OpenReview forum when the main link is the proceedings PDF.
- Format `[label, url]`; cap at 10 entries; dedupe by `(label, url)`; deterministic order by source priority.
- Observed 919 rows use `also`; keep it sparse — only emit when genuinely a second source/version exists.

### 5.5 `seen`
- Set to the run date for every row the run emitted (new or changed).
- Unchanged rows carried forward keep their prior `seen` (so "new since last visit" is meaningful) **unless** re-verified this run, in which case `seen` is refreshed. Policy: refresh `seen` only for rows whose payload changed or that are within the incremental window; carried rows retain `seen`.

### 5.6 Idempotency
- Deterministic ordering everywhere (sort by canonical id before emitting).
- `seen` is run-dependent; therefore "idempotent" means "same input snapshot ⇒ same output except `seen`", documented explicitly. For byte-reproducibility, support `--fixed-date YYYY-MM-DD` to pin `seen` (used by tests/snapshots).
- Re-running the dedup with the same store yields identical clusters (union-find is order-independent given sorted inputs).

---

## 6. Incremental discovery & watermarks

Per `(source, topic)` maintain a watermark in the store:

| Source | Watermark |
|---|---|
| OpenAlex | max `from_publication_date` seen + cursor of the last completed page |
| Crossref | max `published` date + query index |
| arXiv | max `updated` timestamp |
| S2 | bulk search token / max `publicationDate` |
| DBLP | dump mtime / per-venue last year crawled |
| OpenReview | per-invitation max `cdate`/`pdate` + offset |
| Proceedings | last successful index fetch (immutable ⇒ skip) |
| GitHub | last star refresh timestamp |

Incremental window: re-scan `since = watermark − lookback_days` (default 7) to catch late-indexed/updated records. Full mode ignores watermarks.

---

## 7. Failure & partial-run semantics

- A source failing does **not** abort the run; it records `status=failed` and the previous topic data is retained.
- If the union of successful sources can still produce a valid file (≥ `min_coverage_ratio` of the prior count, default 0.8), emit with a warning; otherwise skip emitting that topic and keep the last good file.
- Never emit an empty or drastically shrunken topic file without `--allow-shrink`; publish gate catches this (see `10`).
- All state transitions are transactional per stage.
