# 03 — Data Sources

Every source is implemented behind a common interface:

```python
class Source(Protocol):
    name: str
    def discover(self, topic: TopicConfig, since: date | None, cursor: str | None) -> Iterable[SourceRecord]: ...
    def fetch(self, external_id: str) -> SourceRecord | None: ...
```

`SourceRecord` is the **internal** canonical-ish record (superset of the wire `Row`): identifiers, raw title/authors/date/venue, per-source URLs, abstract, citation count, `source_name`, `source_id`, `retrieved_at`, `raw_ref`. See `05 §2`.

Sources are registered in `config/settings.yaml` and can be enabled per topic and per run mode (incremental/backfill).

> **Rate limits below are recorded as of 2026-11-30 and MUST be re-verified at implementation time.** All clients enforce: identifying `User-Agent`, `mailto` where supported, per-host concurrency cap, exponential backoff with jitter, `Retry-After` honouring, and a hard per-run quota budget (`settings.quotas`).

---

## 1. Source priority / trust tiers

Identity is resolved by precedence, not by fetch order:

| Tier | Identifier | Authority |
|---|---|---|
| A | DOI (Crossref/DataCite) | highest identity confidence |
| A | arXiv ID | high for preprints |
| B | OpenAlex Work ID | high coverage, good metadata |
| B | DBLP key | high for CS venue attribution |
| B | Semantic Scholar corpusId | good for citations/related |
| C | OpenReview note id | good for ML conference submissions |
| C | Venue proceedings URL | authoritative for venue/date |
| D | normalized title + authors + year | fallback only |

---

## 2. OpenAlex — **discovery backbone + metadata + citations + topics**

- **Role:** primary discovery and metadata source. Accounts for the majority of shipped rows (59,656 `OpenAlex` links).
- **Base:** `https://api.openalex.org`
- **Auth:** none; include `mailto=…` for the polite pool.
- **Key endpoints:**
  - `GET /works` — discovery via `filter` + `search`, cursor pagination.
  - `GET /works/{id}` — single-record hydration.
  - `GET /sources` — venue/source metadata (`host_organization`, `issn`, `type`).
  - `GET /topics`, `GET /concepts` — taxonomy ids for topic targeting.
- **Pagination:** `per-page` up to **200**; `cursor=*` then follow `meta.next_cursor` until null. Never use `page` for large traversals.
- **Useful `filter` keys:** `from_publication_date`, `to_publication_date`, `type:article|preprint|proceedings-article`, `is_oa`, `has_doi`, `primary_topic.id`, `topics.id`, `primary_location.source.id`, `authorships.institutions.country_code`, `language`.
- **`select` fields (bandwidth):** `id,doi,ids,display_name,title,authorships,publication_date,publication_year,primary_location,locations,type,type_crossref,cited_by_count,referenced_works,related_works,abstract_inverted_index,open_access,primary_topic`.
- **Query strategy per topic:** combine (a) `topics.id` from OpenAlex's topic taxonomy, (b) `search=` keyword queries from the topic config, (c) `primary_location.source.id` for venue-anchored sweeps. Union results, de-dup on `id`.
- **Citations:** `cited_by_count` (snapshot). Record `retrieved_at`.
- **Abstract:** reconstruct from `abstract_inverted_index` (see `06 §3`).
- **Rate limit:** polite pool recommends ≲10 req/s; treat as ~8 req/s with concurrency ≤ 4. Cursor pages of 200 keep call counts low.
- **Failure modes:** 403 for abusive bursts (back off ≥60 s); `next_cursor` null early (treat as end); transient 5xx (retry 3×).
- **Caching:** Content-address each page; ETag/`If-None-Match` supported on some endpoints. Store `next_cursor` in the watermark so a killed run resumes.

---

## 3. Crossref — DOI & publisher-venue authority

- **Role:** confirm/canonicalize DOIs; authoritative publisher venue, issue, published date, license, references.
- **Base:** `https://api.crossref.org`
- **Auth:** none; `mailto` puts you in the polite pool.
- **Endpoints:** `GET /works/{doi}`, `GET /works?query.bibliographic=…&filter=from-pub-date:…`, `GET /works?filter=issn:…`.
- **Content negotiation for BibTeX:** `GET https://doi.org/{doi}` with `Accept: application/x-bibtex` (see `06 §7`).
- **Fields:** `DOI`, `title`, `author` (given/family), `container-title`, `published`/`published-print`/`published-online`, `type`, `publisher`, `URL`, `is-referenced-by-count`, `reference`, `ISSN`.
- **Rate limit:** polite pool ~50 req/s but be conservative (~10 req/s, concurrency ≤ 4).
- **Use:** hydrate rows that have a DOI but thin metadata; verify venue labels; fetch BibTeX on demand (not for all 78k).
- **Failure modes:** 404 for unregistered DOIs (common for preprints); `429` → back off; malformed titles (escape XML entities).

---

## 4. arXiv — preprints

- **Role:** preprints, earliest version dates, abstracts, category (`cs.LG`, `cs.CL`, `cs.DC`, …), version history.
- **API:** `http://export.arxiv.org/api/query?search_query=…&id_list=…&start=…&max_results=…` (Atom XML).
- **Also:** OAI-PMH `http://export.arxiv.org/oai2` for bulk, and subject-class RSS.
- **Fields:** `id` (with version), `title`, `authors`, `published`, `updated`, `summary`, `categories`, `links` (abs/pdf/doi).
- **Query strategy:** `search_query=abs:"retrieval augmented generation"+AND+cat:cs.CL` per topic keyword set; `id_list=` for hydration.
- **Rate limit:** 1 request / 3 s recommended; `max_results` ≤ 2000 but prefer small pages. Use a single-threaded client.
- **`first`:** the `published` date of version 1 is a strong `first` candidate.
- **Failure modes:** malformed/empty results for over-specific queries; 503 overload → back off ≥ 30 s.
- **Note:** arXiv list is best-effort; federation with OpenAlex reduces gaps.

---

## 5. Semantic Scholar (S2) — citations, TLDR, related, code hints

- **Role:** citation counts, TLDRs, references/citations graph, `externalIds`, `fieldsOfStudy`, occasional `openAccessPdf`.
- **Base:** `https://api.semanticscholar.org/graph/v1`
- **Auth:** `x-api-key` header (request a key). Without a key the shared pool is heavily throttled.
- **Endpoints:**
  - `GET /paper/search/bulk?query=…&fields=…` (bulk search, token pagination via `token`).
  - `GET /paper/{id}?fields=…`.
  - `GET /paper/{id}/references`, `/citations`.
- **Fields:** `paperId,externalIds,title,authors,venue,year,publicationDate,abstract,citationCount,referenceCount,tldr,fieldsOfStudy,openAccessPdf,url`.
- **Rate limit:** ~1 req/s unauthenticated (shared); ~10 req/s with an approved key. Enforce 10 rps cap and 429 backoff.
- **Use:** enrich citations (`citationCount`), TLDR, related ids (`references`/`citations`); secondary identity via `externalIds`.
- **Failure modes:** 429 is the norm without a key — this source MUST be rate-limited and is **optional** if no key is configured.

---

## 6. DBLP — CS bibliography & venue completeness

- **Role:** exhaustive CS venue attribution (author-venue-year), proceedings, co-author disambiguation.
- **API:** `https://dblp.org/search/publ/api?q=…&format=json&h=1000&f=0`; author API `search/author/api`.
- **Bulk:** full XML dump `https://dblp.org/xml/dblp.xml.gz` (+ `.dtd`) — preferred for a periodic full refresh; huge, so parse streaming.
- **Fields:** `key` (e.g., `conf/nips/Foo26`), `title`, `authors`, `venue`, `year`, `type`, `doi`, `ee`, `url`, `pages`.
- **Rate limit:** ≤ 1 req/s; no more than ~10k hits per query; prefer the dump for breadth.
- **Use:** 17,079 rows already carry `DBLP` links; use to verify venue strings and fill missing proceedings dates.
- **Failure modes:** rate-limit banners; dump is large (plan disk/time); partial XML on interrupted download.

---

## 7. OpenReview — ML conference submissions, reviews, decisions

- **Role:** ICLR/NeurIPS/ICML submissions, decisions (`Accept`/`Reject`/`Withdraw`), review URLs; explains venue labels like `ICLR 2027 (submission)`.
- **APIs:** `https://api2.openreview.net` (v2), `https://api.openreview.net` (v1 legacy).
- **Endpoints:** `GET /notes?invitation=…&limit=…&offset=…`; `GET /notes?id=…`; group/venue endpoints.
- **Fields:** `id`, `forum`, `invitation`, `content.title`, `content.authors`, `content.venue`, `content.venueid`, `cdate`/`pdate`, `content.pdf`, `content.decision`.
- **Rate limit:** no published hard limit; be conservative (1–2 req/s, concurrency ≤ 2), send a descriptive UA.
- **Use:** 16,980 rows already have `OpenReview` links. Map `content.venue` → wire `venue` (e.g., `ICLR 2027 (submission)`, `NeurIPS 2026`); store forum URL in `links.OpenReview` and `review_url`.
- **Failure modes:** schema drift between API v1/v2; invitation renaming year-over-year; pagination offsets shifting during active review periods (re-fetch from offset 0 for changed venues).

---

## 8. Conference proceedings (structured venue sources)

These give authoritative venue + date + PDF/landing links and high recall for CS topics. Each is a small scraper/adapter:

| Venue | Endpoint | Notes |
|---|---|---|
| NeurIPS | `https://papers.nips.cc/`, `https://proceedings.neurips.cc/paper_files/paper/<year>` | HTML index → paper pages (title, authors, pdf) |
| ICML | `https://proceedings.mlr.press/` (PMLR volumes) | per-volume HTML; stable |
| ACL / EMNLP / NAACL | `https://aclanthology.org/events/<venue>-<year>/` | ACL Anthology BibTeX + landing pages |
| MLSys | `https://proceedings.mlsys.org/` | per-year index |
| USENIX (OSDI/NSDI/ATC/Security) | `https://www.usenix.org/conference/<conf><year>/technical-sessions` | HTML + presentation pages |

Rules:
- Prefer official BibTeX/landing links; store the proceedings URL under the venue label (`NeurIPS`, `ACL`, …) in `links`, exactly matching the observed labels in `02 §5`.
- Emit `venue` as `"<VENUE> <YEAR>"` (e.g., `ICML 2026`) so `venueFamily` and `kindOf` behave.
- Respect each site's `robots.txt`; cache aggressively (proceedings are immutable once published).

---

## 9. GitHub — code repositories & stars

- **Role:** resolve/validate `code` URLs and keep `code_stars` fresh.
- **Base:** `https://api.github.com`
- **Auth:** `GITHUB_TOKEN`/PAT (required for sane limits and cross-repo publish).
- **Endpoints:** `GET /repos/{owner}/{repo}` (stars, pushed_at, topics, archived), `GET /search/repositories?q=…`, `GET /search/code` (needs auth).
- **Rate limit:** REST 5,000 req/h authenticated; **Search API 30 req/min authenticated** (10/min unauth). Batch and cache aggressively; do not search per paper.
- **Strategy (in priority order):**
  1. explicit code/repo URL present in source record → validate via `/repos/{owner}/{repo}`.
  2. Hugging Face / Papers-with-Code style references present in source.
  3. GitHub search **once per paper** using exact quoted title + first author (budgeted), accept only high-confidence matches (title token overlap ≥ 0.9).
  4. `README` badge URL if crawling a topic repo.
- **Fields stored:** `code` (canonical URL), `code_stars`, `code_updated` (from `pushed_at`).
- **Failure modes:** 403/429 secondary rate limits; archived/deleted repos (drop or replace); renamed repos (`/repos` follows redirect but record canonical `full_name`).
- **Note:** 4,423 of 78,409 rows have a non-empty `code`, of which 4,143 are GitHub repos (⬇ `with_code` per topic: 780/1401/25/448/371/1118); the remaining 280 are CatalyzeX aggregate pages. Star refresh is cheap (~4.1k repos) and can run weekly under the 5k/h REST budget.

---

## 10. Hugging Face — papers, models, spaces

- **Role:** community links and code/demo hints (1,305 observed `HuggingFace` links).
- **Endpoints:** `https://huggingface.co/api/papers/{id}`, `https://huggingface.co/api/models?search=…`, `https://huggingface.co/api/spaces?search=…`.
- **Auth:** optional token for higher limits.
- **Use:** add `HuggingFace` link; occasionally discover a Space as a demo/code URL.
- **Rate limit:** unspecified; be polite (≤ 5 req/s, cache).
- **Failure modes:** 404 for unpublished/removed papers; JSON shape drift.

---

## 11. Optional / secondary sources

| Source | Why | Notes |
|---|---|---|
| Zenodo / Figshare / OSF / Research Square / SSRN / Preprints.org / Qeios | the dataset contains many such DOIs (Zenodo 3,242 rows) | resolve via DataCite (`https://api.datacite.org/dois/{doi}`) for repository metadata |
| bioRxiv / medRxiv / ChemRxiv | cross-domain preprints | only if a topic needs them; respect API terms |
| Papers with Code | code links, tasks | API availability fluctuates; treat as best-effort |
| OpenCitations / Europe PMC | citation graph fallback | optional enrichment |
| Google Scholar | — | **do not scrape** (ToS); excluded |

Repository-DOI venues (`Zenodo`, `Figshare`, `SSRN Electronic Journal`, `Research Square`, `Preprints.org`, `Qeios`, `bioRxiv`, `medRxiv`, …) are classified `other` by the frontend's `kindOf`. Preserve their exact labels so the UI behaves correctly.

---

## 12. Quota budget (per daily incremental run, initial targets)

| Source | Calls | Concurrency | Wall budget | Notes |
|---|---|---|---|---|
| OpenAlex | ≤ 2,000 pages | 4 | 15 min | 200/page ⇒ 400k records capacity |
| Crossref | ≤ 1,000 | 4 | 5 min | only for DOI-thin rows |
| arXiv | ≤ 300 | 1 | 5 min | 3 s spacing |
| S2 | ≤ 5,000 (with key) | 8 | 10 min | conditional on key |
| DBLP | ≤ 200 | 1 | 3 min | or dump in weekly full |
| OpenReview | ≤ 2,000 | 2 | 5 min | venue delta only |
| GitHub | ≤ 1,000 REST | 4 | 5 min | `with_code` deltas + weekly star refresh |
| Proceedings | ≈ 20 index pages | 2 | 3 min | weekly |

Enforce per-source counters; when a budget is exhausted, stop that source for the run (do not fail the whole run), record it in the run report, and resume next run via watermark.

---

## 13. Common client requirements

- One `httpx.AsyncClient` per host with a `Limits(max_connections, max_keepalive_connections)` and a per-host `asyncio.Semaphore`.
- Retry policy via `tenacity`: retry on `429`, `500–599`, connection/timeout errors; exponential backoff (base 1 s, cap 60 s) with full jitter; honour `Retry-After`.
- Structured log line per request: `source`, `url` (redacted), `status`, `latency_ms`, `run_id`, `attempt`.
- Cache: content-addressed raw responses under `data/cache/<source>/<sha256>.json.gz` plus an index keyed by request URL + params + ETag; TTL configurable (immutable proceedings: ∞; volatile citations: 1 day).
- User-Agent: `paper-crawler/0.1 (+https://github.com/ajeetkbhardwaj/paper-crawler; mailto:… )`.
- Never log secrets; never embed API keys in cached URLs.
