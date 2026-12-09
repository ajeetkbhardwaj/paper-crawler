# 04 — Taxonomy & Classification

The crawler must decide **which of the six topics** each paper belongs to. The existing 78,409 rows are already labelled by topic — that is a free, high-quality bootstrap training set.

---

## 1. Topic definitions

Each topic is defined by a config file `config/topics/<key>.yaml` with: display metadata (from `topics.json`), `include` keyword rules, `exclude` rules, `venue_families` (priors), OpenAlex topic/concept ids, and discovery query strings. `about` is copied verbatim from `topics.json` so the UI text is unchanged.

### 1.1 `llm_serving` — LLM Serving
- **About:** Systems for serving large language models: request scheduling and SLOs, KV-cache and in-context caching, speculative decoding, disaggregated prefill/decode, and RAG / compound-AI serving.
- **Include (seed):** `LLM serving`, `inference serving`, `KV cache`, `paged attention`, `continuous batching`, `request scheduling`, `SLO`, `speculative decoding`, `disaggregated prefill`, `prefill/decode`, `prefix caching`, `serving system`, `inference engine`, `throughput/latency` (with model serving context), `vLLM`, `Orca`, `Sarathi`, `TensorRT-LLM`.
- **Exclude:** training-only optimization without serving/inference angle; generic GPU kernels without serving.
- **Venue priors:** MLSys, OSDI, NSDI, SOSP, ATC, EuroSys, ASPLOS, ISCA, MICRO, HPCA.

### 1.2 `rag` — Retrieval-Augmented Generation
- **About:** Retrieval-augmented generation: retrievers and indexes for LLMs, RAG pipelines, GraphRAG, agentic and multimodal RAG, evaluation, robustness and security.
- **Include:** `retrieval-augmented`, `RAG`, `GraphRAG`, `retriever`, `vector index`, `dense retrieval` (with generation context), `agentic RAG`, `multimodal RAG`, `RAG evaluation`, `self-RAG`, `corrective RAG`, `hybrid retrieval` (with generation).
- **Exclude:** pure information-retrieval/ranking with no LLM/generation component; pure recommender systems.
- **Venue priors:** ACL, EMNLP, NAACL, NeurIPS, ICLR, ICML, SIGIR, CIKM, KDD, WWW, ACL Anthology.

### 1.3 `agent_cdn` — Agent CDN
- **About:** Content-delivery and network infrastructure for LLMs and AI agents: KV-cache and knowledge delivery networks, edge, in-network and semantic caching, web caches for agent and crawler traffic, and the agentic web.
- **Include:** `semantic cache`/`semantic caching`, `KV cache network`, `knowledge delivery`, `edge caching` (with LLM/agent context), `Internet of Agents`, `agentic web`, `AI crawler`, `prerendering` for AI crawlers, `content delivery` + model inference, `LLM CDN`, `network caching` + agent.
- **Exclude:** general web caching/CDN with no AI/LLM/agent angle; generic edge computing.
- **Venue priors:** SIGCOMM, NSDI, MobiCom, INFOCOM, HotNets, CoNEXT, EuroSys, WWW, ATC.

### 1.4 `backdoor_attack` — Backdoor Learning
- **About:** Backdoor (trojan) attacks on machine-learning models and defenses against them, including federated and LLM settings.
- **Include:** `backdoor`, `trojan`, `poisoning attack`, `trigger pattern`, `backdoor defense`, `clean-label attack`, `supply-chain attack` (ML), `backdoor` + `LLM`/`federated`.
- **Exclude:** generic adversarial examples without backdoor/trigger; general malware/network intrusion unless ML model backdoors.
- **Venue priors:** IEEE S&P, USENIX Security, CCS, NDSS, NeurIPS, ICLR, ICML, CVPR, ACL.

### 1.5 `unlearning` — Machine Unlearning
- **About:** Removing the influence of specific data from trained models: exact and approximate unlearning, evaluation and LLM unlearning.
- **Include:** `machine unlearning`, `unlearning`, `right to be forgotten` (ML), `data deletion` (model), `exact unlearning`, `approximate unlearning`, `unlearning evaluation`, `LLM unlearning`, `membership inference` (with unlearning).
- **Exclude:** data deletion in databases/storage with no model; general privacy without unlearning.
- **Venue priors:** NeurIPS, ICLR, ICML, IEEE S&P, USENIX Security, CCS, TMLR, ACL.

### 1.6 `federated` — Federated Learning
- **About:** Training models across many clients without sharing raw data: optimization, heterogeneity, privacy, robustness and systems.
- **Include:** `federated learning`, `federated optimization`, `FedAvg`, `federated` + (`heterogeneity`|`privacy`|`robustness`|`systems`), `cross-device`, `cross-silo`, `secure aggregation` (FL context), `personalized federated`.
- **Exclude:** federated *databases/query* with no model training; federated identity/auth.
- **Venue priors:** IEEE TMC, IEEE IoT Journal, IEEE TNNLS, IEEE TPDS, NeurIPS, ICML, ICLR, MLSys, INFOCOM, ICDCS.

> These seed lists are starting points. The classifier is trained on the **actual labelled dataset** (below), so the learned decision boundary matters more than the manual keywords; keywords mainly drive *discovery* and serve as tie-breakers/explainability.

---

## 2. Bootstrap labelled corpus

Source: the six shipped files `mtuann/papers/public/data/<topic>.json` (78,409 rows) — treat each row's membership in `<topic>.json` as a positive label.

Preprocessing:
1. Load all rows; build a text field `title + " " + venue` (abstract unavailable in Row data; add it later from OpenAlex when training v2).
2. Split by **publication year** to avoid temporal leakage: train ≤ 2024, validate 2025, test 2026. (Adjust as new years arrive.)
3. Handle multi-topic papers (a title may appear in >1 file): represent as multi-label; count overlaps first (expected small).
4. Drop rows with empty titles; de-dup exact `(title, year, venue)` within each label.

This gives ~60k train / ~8k val / ~10k test at current volumes.

---

## 3. Classifier design (ensemble, explainable, cheap)

### 3.1 Stage A — rule/keyword score (fast, explainable)
For each topic, compute weighted keyword hits over `title + venue`:
- phrase match weight 3, token match weight 1, `exclude` hit ⇒ score 0 for that topic (hard veto unless overridden).
- produce a per-topic score in `[0,1]` by normalizing against the topic's expected hit count.

### 3.2 Stage B — supervised text model (primary)
Two interchangeable backends behind one interface:

1. **TF-IDF (word 1–2 grams + char 3–5 grams) + LinearSVC / LogisticRegression** (one-vs-rest or multinomial).
   - Fast (seconds to train), strong baseline for scientific titles, fully CPU.
   - Calibrate with `CalibratedClassifierCV` to get probabilities.
2. **Embedding kNN / linear probe** using a scientific encoder (e.g., SPECTER2, `allenai/specter2_base`, or `BAAI/bge-small-en-v1.5`).
   - Embed titles; nearest-centroid or kNN vote over training set; excellent for paraphrase robustness.
   - Cache embeddings in the store (`paper_embeddings`) to avoid recompute.

Start with Stage B.1; add B.2 if validation precision plateaus. Ensemble: `p = α·p_B1 + (1−α)·p_B2`, α tuned on validation (default 0.6).

### 3.3 Stage C — venue prior
A curated `venue_families → topic` map (from §1). If a paper's venue family strongly implies a topic and the text score is borderline (`0.35–0.55`), nudge the score up by a small prior (≤ 0.1). Priors never override a confident text veto.

### 3.4 Stage D — abstain / human review
- `score ≥ accept_threshold` (default **0.60**) ⇒ assign.
- `reject_threshold (0.40) < score < accept_threshold` ⇒ **abstain** → `review_queue`.
- `score ≤ reject_threshold` ⇒ not in topic.
- Optional LLM tie-breaker for the abstain band (batch, cached, budgeted) producing a short rationale; results are logged and become future training data.

### 3.5 Multi-label policy
- A paper MAY belong to up to **2** topics (e.g., `federated` + `backdoor_attack`). Assign every topic whose calibrated score ≥ `accept_threshold` but cap at 2 by score; log dropped memberships.
- Emit the same `Row` (identical tuple) in each topic file it belongs to, but recompute `topics.json` counts per file. **De-duplication is within a topic file, not across topics.**

---

## 4. Thresholds & calibration

| Parameter | Default | Tuning |
|---|---|---|
| `accept_threshold` | 0.60 | maximise per-topic precision@100 ≥ 0.90 first, then recall |
| `reject_threshold` | 0.40 | keep abstain band ≤ 10% of candidates |
| `max_topics_per_paper` | 2 | raise only with evidence |
| `min_title_tokens` | 3 | below ⇒ abstain (too ambiguous) |
| `venue_prior_bonus` | 0.08 | capped |
| `embedding_k` | 15 | tune on validation |
| `ensemble_alpha` | 0.6 | tune on validation |

Calibrate probabilities on the validation year. Store the calibration curve and thresholds in the model artifact; the crawler loads them, not hardcodes them.

---

## 5. Evaluation

Per topic, on the held-out test year:
- **Precision@100 / Precision@k** (primary — the UI shows ranked lists).
- **Recall** estimated via a source-completeness sample (union of venue proceedings vs emitted set).
- **F1**, **AUC-ROC**, **calibration error (ECE)**.
- **Abstain rate** and review-queue size.
- **Confusion matrix** between adjacent topics (esp. `federated`↔`backdoor_attack`, `rag`↔`llm_serving`, `unlearning`↔`federated`).

Gates (block model promotion): precision@100 ≥ 0.90 per topic, macro-F1 ≥ 0.85, abstain ≤ 10%. Store a model card (`models/<run_id>/card.md`) with metrics, data slice, and thresholds.

---

## 6. Human-in-the-loop review

- Review queue rows written to `data/review/<topic>-<run_date>.csv` with columns: `title, authors, venue, date, links, score, top_terms, proposed_topic, decision(accept/reject/other), reviewer, notes`.
- Decisions are imported back as labelled examples (`label_source=human`) and included in the next training snapshot.
- Maintain a **frozen golden set** of ≥ 500 human-labelled rows per topic (sampled across years/venues) used only for evaluation, never training.

---

## 7. Discovery query expansion (feeds `03`)

For each topic config, store:
- `openalex.topics`: list of OpenAlex topic ids (resolve live via `/topics?search=`).
- `openalex.search`: 15–40 phrase queries (seed keywords + known method names/benchmarks).
- `arxiv.categories`: e.g., `cs.LG, cs.CL, cs.DC, cs.CR, cs.IR, cs.NI, cs.SE`.
- `venues.families`: from §1.
- `negative`: exclusion phrases.

Expansion workflow (offline, periodic): take top TF-IDF terms from the labelled corpus per topic → propose new queries → human approves → commit config. This keeps discovery aligned with how the field actually names things.

---

## 8. Taxonomy change management

- Adding a topic = new config file + retrain + frontend update (topic list in `scripts/build-seo.mjs`, `lib/data.ts TOPIC_COLOR`, sitemap). Treat as a minor release.
- Renaming a `key` is **breaking** (filenames + `topics.json` + URLs) — require migration.
- Changing `about`/`title` is cosmetic and non-breaking.
- Re-labelling existing rows changes counts; document in the release notes and expect feed diffs.
- Keep a `taxonomy_version` string in config and record it in each publish's release metadata.
