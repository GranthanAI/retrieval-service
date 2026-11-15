# GranthanAI Retrieval: Performance of Every Tested Combination

Status as of 7 Nov 2026. Sources: `retrieval-service/docs/retrieval-quality.md`, `retrieval-service/docs/configuration.md`, `embedding-service/docs/performance.md`, `embedding-service/docs/reranker-benchmark.md`, the `docs/test-report.md` files in each repo, and the live and retrieval-only tests run on 7 Nov. Repo heads: retrieval-service `d4ae297`, embedding-service `fb91bc9`, llm-service `626020e`, memory-service `c3db5de`.

---

## 1. Summary

| | Start (before any fix) | Now on `main` (generation 1 index) | Recommended setup (generation 2 index) |
|---|---|---|---|
| Held-out Recall@5 (questions never tuned on) | 0.741 | 0.809 | **0.939** (with neighbour chunks) |
| Main-set Recall@5 | 0.500 | 0.889 | **0.993** |
| "What is phase 6 about?" | Phase 6 never retrieved | Rank 1 | Rank 1 |
| "Check again" (follow-up) | Nothing relevant | Rank 1 (with query rewrite) | Rank 1 |
| Exit-criteria questions (main) | 3/8 | 3/8 | **8/8** |
| Search time (median) | about 0.4 to 0.6 s | about 0.4 to 0.6 s | about 0.4 to 0.6 s |
| Question waiting behind an upload | 8.9 s | 8.9 s (flag off) | **0.1 to 0.2 s** (priority lanes on) |

**Best combination measured:** generation 2 index + all-MiniLM-L6-v2 + Phase 1 ranking fixes + heading boost + neighbour expansion + top_k 8 + query rewrite, with **no reranker**. Settings in section 9.

---

## 2. How it was measured

### Benchmark

- **Corpus** (synthetic, in `evaluation/fixtures/`):
  - `PHASES.md`: twelve similar `### Phase N` sections, each with `#### Tasks` and `#### Exit criteria`, plus Open items.
  - `hld.md` and `lld.md`: both mention phases.
  - `runbook.md`: identifiers such as `MAX_RETRY_ATTEMPTS`, `TXN-102394`, `/api/v1/subscriptions`.
  - `invoices.csv`.
  - `billing-handbook.pdf`: 6 pages; one section spans pages 3 to 5, and a pricing table is on page 6.
- **Question sets.** They grew over time, so compare numbers only within the same set:

  | Set | Used for | Questions | Answerable |
  |---|---|---|---|
  | Original | Phase 0 and Phase 1 first results | 27 | 22 |
  | Main | Tuning, from the Phase 1 review onwards | 80 | 72 |
  | Held-out v1 | Phase 1 review | 33 | 29 |
  | Held-out v2 | Phase 2 onwards | 45 | 41 |

  - The **main** set has 8 questions per category: phase, phase_title, phase_exit, hinglish, multi_file, identifier, table, csv, page, unanswerable.
  - The **held-out** set is never tuned against. It uses paraphrases, typos, mixed Hindi and English, questions answered only in the body text, multi-file questions, and exit-criteria-like questions phrased without "phase" or "exit criteria".
- **Gold answers** are evidence text that a returned chunk must contain, so the labels survive chunker changes.

### Metrics

| Metric | Meaning |
|---|---|
| Recall@k | Share of answerable questions with a correct chunk in the top k |
| MRR@10 | How high the first correct chunk ranks (1.0 = always first) |
| nDCG@10 | Ranking quality of all correct chunks |
| Identifier recall@5 | Exact lookups such as `TXN-102394` |
| Page attribution | The first correct chunk reports the right page |
| Multi-file coverage | Share of required files that have a correct chunk in the top 10 |
| No-answer recall | Unanswerable questions where the system abstains |

### Environment

- Real mode: `all-MiniLM-L6-v2` on CPU, live Milvus 2.4.15 and OpenSearch 2.11.0, using throwaway indexes created from each generation's schema.
- The dev machine was shared with other benchmarks, so latencies are noisy. Treat them as orders of magnitude, not exact values.
- One held-out question moves a metric by about 2.4 points (41 answerable); one main question moves it by about 1.4 points.
- Unless stated otherwise, request top_k is 10 and 0 queries were degraded (both search engines answered).

---

## 3. Stage-by-stage progression

### 3.1 Phase 0 baseline vs Phase 1 (original 27-question set, real mode)

| Metric | Phase 0 | Phase 1 |
|---|---|---|
| Recall@5 | 0.432 | 0.909 |
| Recall@10 | 0.432 | 0.955 |
| MRR@10 | 0.500 | 0.827 |
| nDCG@10 | 0.447 | 0.857 |
| Identifier recall@5 | 1.000 | 1.000 |
| Page attribution | 0.000 | 0.333 |
| Multi-file coverage | 0.500 | 1.000 |
| No-answer recall | 0 | 0 |

At Phase 0, "what is phase 6 about?" returned hld "Delivery phases", "Exit criteria" three times, an lld table and hld "Security", but never Phase 6.

**What Phase 1 changed:**
- MMR relevance normalised to 0–1, with a relevance floor of 0.5.
- `top_k` and `max_tokens` honoured.
- Milvus HNSW searched with `ef` instead of `nprobe`.
- Keyword-only fallback when the query can't be embedded.
- Phrase boosts on headings and content, with the document scope moved into a filter.
- Near-duplicate removal, per-file balancing, and the heading-match boost.

### 3.2 Before vs after Phase 1 (80-question main set, 33-question held-out v1, top_k 10)

| Metric | Main before | Main after | Held-out before | Held-out after |
|---|---|---|---|---|
| Recall@5 | 0.500 (36/72) | 0.889 (64/72) | 0.741 (21.5/29) | 0.868 (25.17/29) |
| Recall@8 | 0.500 | 0.917 (66/72) | 0.741 | 0.902 (26.17/29) |
| Recall@10 | 0.500 | 0.931 (67/72) | 0.741 | 0.902 |
| MRR@10 | 0.539 | 0.789 | 0.793 | 0.842 |
| nDCG@10 | 0.500 | 0.815 | 0.753 | 0.843 |
| Identifier recall@5 | 8/8 | 8/8 | n/a | n/a |
| Page attribution | 10/16 | 12/16 | 2/5 | 3/5 |
| Multi-file coverage | 4/8 | 7/8 | 0.5/1 | 0.5/1 |
| No-answer recall | 0/8 | 0/8 | 0/4 | 0/4 |

### 3.3 Generation 1 vs generation 2 (80 main, 45 held-out v2, MiniLM, no reranker, top_k 10)

**Generation 2 adds:**
- Chunks sized in the embedding model's own tokens: target 200, overlap 30, maximum 240.
- Heading paths (`file › h1 › h2 › h3`) at the start of every chunk.
- Page tracking per block, and tables never split mid-row.
- English and exact-identifier keyword analyzers.

| Metric | Main g1 | Main g2 | Held-out g1 | Held-out g2 |
|---|---|---|---|---|
| Recall@5 | 0.889 (64/72) | **0.993 (71.5/72)** | 0.809 (33.17/41) | **0.915 (37.5/41)** |
| Recall@10 | 0.931 (67/72) | 0.993 (71.5/72) | 0.870 (35.67/41) | 0.951 (39/41) |
| MRR@10 | 0.789 | 0.875 | 0.726 | 0.738 |
| nDCG@10 | 0.815 | 0.900 | 0.744 | 0.779 |
| Identifier recall@5 | 8/8 | 8/8 | n/a | n/a |
| Page attribution | 12/16 | **16/16** | 3/5 | 4/5 |
| Multi-file coverage | 7/8 | 7.5/8 | 5/7 | **7/7** |
| No-answer recall | 0/8 | 0/8 | 0/4 | 0/4 |

**Per category** (Recall@5 / MRR@10 / nDCG@10):

| Set / category (n) | Generation 1 | Generation 2 |
|---|---|---|
| main phase_exit (8) | 0.375 / 0.184 / 0.287 | **1.000 / 0.521 / 0.640** |
| main csv (8) | 0.875 / 0.306 / 0.447 | 1.000 / 0.498 / 0.621 |
| main hinglish (8) | 0.875 / 0.802 / 0.848 | 1.000 / 0.917 / 0.938 |
| main page (8) | 1.000 / 0.875 / 0.908 | 1.000 / 0.938 / 0.954 |
| main multi_file (8) | 0.875 / 1.000 / 0.888 | 0.938 / 1.000 / 0.952 |
| main phase, phase_title, identifier, table (8 each) | 1.000 (table MRR 0.938) | 1.000 / 1.000 / 1.000 |
| held-out phase_exit (6) | 0.833 / 0.417 / 0.490 | **1.000 / 0.514 / 0.605** |
| held-out multi_file (7) | 0.500 / 0.549 / 0.533 | **0.786 / 0.726 / 0.732** |
| held-out csv (2) | 0.500 / 0.208 / 0.393 | 1.000 / 0.292 / 0.465 |
| held-out paraphrase (5) | 0.733 / 0.700 / 0.706 | 0.800 / 0.700 / 0.743 |
| held-out body (9) | 1.000 / 1.000 / 1.000 | 1.000 / 0.944 / 0.959 (slightly lower) |
| held-out hinglish (4) | 1.000 / 1.000 / 0.969 | 1.000 / 0.750 / 0.821 (lower: one answer moved down from rank 1) |
| held-out typo (4), page (1), table (3) | unchanged | unchanged |

Acceptance check: `phase_exit` Recall@5 ≥ 0.8 on generation 2. Met: main 8/8 (was 3/8), held-out 6/6.

**Chunk sizes in generation 2:** median 46 tokens, maximum 224. The fixtures have short sections; check the distribution on real documents. One real dev PDF produced 3,495 chunks.

---

## 4. Ranking options

### 4.1 Heading-match boost (`HEADING_MATCH_BOOST`)

| Setup | Boost | Main R@5 | Main MRR | Main nDCG | Held-out R@5 | Held-out MRR | Held-out nDCG |
|---|---|---|---|---|---|---|---|
| Phase 1, g1 (held-out v1) | 0 | 0.792 (57/72) | 0.645 | 0.692 | 25.17/29 | 0.842 | 0.843 |
| Phase 1, g1 (held-out v1) | 1.0 | **0.889 (64/72)** | **0.789** | **0.815** | 25.17/29 | 0.842 | 0.843 |
| g2, no reranker | 0 | 0.979 (70.5/72) | 0.813 | 0.854 | 0.915 (37.5/41) | 0.738 | 0.779 |
| g2, no reranker | 1.0 | **0.993 (71.5/72)** | **0.875** | **0.900** | 0.915 (37.5/41) | 0.738 | 0.779 |
| g2 + MiniLM reranker | 0 or 1.0 | identical | identical | identical | identical | identical | identical |

Main-set categories with the boost on (Phase 1, g1):
- phase: 0.50 → 1.00
- hinglish: 0.625 → 0.875
- phase_exit: 0.25 → 0.375
- page MRR: 0.75 → 0.875

**Verdict:** keep it on.
- On the held-out set it never fires, because those questions avoid heading words. That shows no harm, not proof of benefit.
- With a reranker on it makes no difference, so the reranker makes it redundant.

### 4.2 Request top_k (how many chunks llm-service asks for)

| Index | top_k 5 | top_k 8 | top_k 10 |
|---|---|---|---|
| Main, g1 | 0.847 (61/72) | 0.889 (64/72) | 0.931 (67/72) |
| Main, g2 | 0.979 (70.5/72) | 0.979 (70.5/72) | 0.993 (71.5/72) |
| Held-out, g1 | 0.764 (31.33/41) | 0.825 (33.83/41) | 0.870 (35.67/41) |
| Held-out, g2 | 0.772 (31.67/41) | **0.919 (37.67/41)** | 0.951 (39/41) |

**Verdict:** 8 (set in llm-service).
- On generation 2, going from 5 to 8 finds 6 more held-out questions.
- Going from 8 to 10 finds 1.33 more held-out and 1 more main.
- Generation 2 chunks are small, so 8 chunks cost fewer prompt tokens than before.

### 4.3 Neighbour expansion (`EXPAND_NEIGHBOURS`)

| g2, no reranker, top_k 10 | Main R@5 | Main MRR | Main nDCG | Held-out R@5 | Held-out MRR | Held-out nDCG |
|---|---|---|---|---|---|---|
| Off (default) | 0.993 (71.5/72) | 0.875 | 0.900 | 0.915 (37.5/41) | 0.738 | 0.779 |
| **On** | 0.993 (71.5/72) | 0.875 | 0.900 | **0.939 (38.5/41)** | **0.743** | **0.788** |

**Verdict:** recommended on. It gains one held-out question at no loss on main. Its extra prompt tokens weren't measured; each chunk gets at most two neighbours of about 46 tokens.

### 4.4 Cross-encoder reranker

**Quality** (g2, 30 candidates reranked):

| | Main R@5 | Main R@8 | Main MRR | Main nDCG | Held-out R@5 | Held-out R@8 | Held-out MRR | Held-out nDCG |
|---|---|---|---|---|---|---|---|---|
| No reranker | 0.993 (71.5/72) | 0.993 | 0.875 | 0.900 | **0.915 (37.5/41)** | 0.951 (39/41) | 0.738 | 0.779 |
| ms-marco-MiniLM-L-6-v2 | **1.000 (72/72)** | 1.000 | **0.975** | **0.979** | 0.890 (36.5/41) | **0.963 (39.5/41)** | **0.811** | **0.838** |
| bge-reranker-v2-m3 | not measured | | | | | | | |

With the MiniLM reranker on, by held-out category:
- **Worse:** body R@5 1.00 → 0.89; multi_file 0.79 → 0.64; phase_exit MRR 0.51 → 0.35.
- **Better:** paraphrase R@5 0.80 → 1.00; csv, hinglish and table MRR up.

**Speed and memory** (CPU):

| Reranker | Time per query | Memory | Notes |
|---|---|---|---|
| ms-marco-MiniLM-L-6-v2 (English, 22M parameters) | 2.59 s median, 4.35 s p95 standalone; 2.0–2.4 s median, 3.0–4.6 s p95 in the full pipeline | 610 MB | 7.2 s to load; shared machine; `max_length` 512 |
| bge-reranker-v2-m3 (multilingual, ~568M parameters) | **34.6 s median, 43.4 s p95** | 2.8 GB peak | 12 s to load; 20 calls on an idle machine |

**Verdict:** keep it off.
- It ranks better (MRR +0.10 main, +0.07 held-out) but finds one fewer held-out question at Recall@5.
- It takes longer than the 0.8 s reranker timeout and the 1.8 s query deadline, so every reranked query would time out and fall back.
- bge isn't usable on this CPU.

### 4.5 Weak-retrieval signal (coverage)

| Signal | Result |
|---|---|
| Rank-based (no reranker) | Labels everything STRONG. The best candidate is rank 1 in some engine whether or not the question is answerable (answerable top scores 0.90–1.00; unanswerable 0.87–1.00). |
| Reranker-based, ms-marco thresholds chosen on main (weak −9, strong −4.5) | See below |

| Set | Answerable: STRONG / WEAK / NONE | Unanswerable: STRONG / WEAK / NONE |
|---|---|---|
| Main (tuned on) | 67 / 5 / 0 | 1 / 1 / 6 |
| Held-out (not tuned on) | 29 / 5 / **7** | 0 / 0 / 4 |

**Verdict:** not shipped (`COVERAGE_ENABLED=false`).
- On the held-out set, 12 of 41 answerable questions would be told the documents don't cover them.
- Only 4 of the 16 flagged questions were really unanswerable.
- The Phase 3 target (no-answer recall well above 0, while costing at most 2 points of answerable Recall@5) was not met.

---

## 5. Embedding models

g2 chunking, no reranker, top_k 10, models run in-process on CPU. Each model got the chunk size its own sequence limit allows, so model and chunk size are mixed in this comparison.

| | **all-MiniLM-L6-v2 (current)** | multilingual-e5-large (`query:` / `passage:`) | paraphrase-multilingual-mpnet-base-v2 |
|---|---|---|---|
| Size on disk / vector size | 263 MB / 384 | 2.2 GB / 1024 | 1.1 GB / 768 |
| Chunks / max chunk tokens | 80 / 224 | 79 / 467 | 105 / 103 |
| Main R@5 / R@8 | 0.993 (71.5/72) / 0.993 | 0.993 (71.5/72) / **1.000** | 0.979 (70.5/72) / 0.986 |
| Main MRR / nDCG | 0.875 / 0.900 | **0.925 / 0.939** | 0.896 / 0.916 |
| Held-out R@5 / R@8 | 0.915 (37.5/41) / 0.951 | **0.931 (38.2/41) / 0.963** | 0.833 (34.2/41) / 0.846 |
| Held-out MRR / nDCG | 0.738 / 0.779 | **0.787 / 0.817** | 0.739 / 0.749 |
| Query latency (whole pipeline, median) | **0.4–0.6 s** | 1.3 s | 0.9 s |
| Ingesting the 7 fixtures | about 64 s | 80 s | 65 s |

Per category (R@5 / MRR@10):

| Category | MiniLM | e5-large | mpnet |
|---|---|---|---|
| main hinglish (8) | 1.00 / 0.92 | **1.00 / 1.00** | 1.00 / 1.00 |
| held-out hinglish (4) | 1.00 / 0.75 | **1.00 / 1.00** | 1.00 / 1.00 |
| main phase_exit (8) | 1.00 / 0.52 | **1.00 / 0.85** | 0.88 / 0.48 |
| held-out paraphrase (5) | 0.80 / 0.70 | **0.93 / 0.75** | 0.73 / 0.70 |
| held-out multi_file (7) | 0.79 / 0.73 | 0.79 / 0.72 | 0.64 / 0.64 |
| held-out body (9) | **1.00 / 0.94** | 1.00 / 0.89 | 0.89 / 0.83 |

**Verdict:**
- **e5-large has the best quality,** especially for Hinglish, but costs about 3× the query time, 8× the model size and 2.7× the vector storage. Use it when you have a GPU or Hinglish quality becomes a problem.
- **mpnet is not recommended:** held-out Recall@5 drops to 0.833.
- **Not compared yet:** bge-m3 and multilingual-e5-base (not downloaded).

---

## 6. Query rewrite and live tests

### 6.1 Query rewrite on vs off

Retrieval-only test on 7 Nov: 3 questions, the three design-doc fixtures, top_k 8, **generation 1 index**, 0 new LLM calls (rewrites taken from the earlier live run's logs).

| Question | Rewrite OFF | Rewrite ON | Rewrite sent | Rewrite time |
|---|---|---|---|---|
| what is phase 6 about? | Phase 6 at rank 1 (942 ms) | Phase 6 at rank 1 (770 ms search) | none (first turn) | 943 ms logged (but no rewrite ran, so the metric is wrong) |
| Check again | **Phase 6 not retrieved** (1,008 ms) | **Phase 6 at rank 1** (905 ms search) | "Explain phase 6 again." | 879 ms |
| Phase 6 mein kya karna hai? | Phase 6 at rank 1 (1,117 ms) | Phase 6 at rank 1 (774 ms search) | "What should be done in Phase 6?" | 803 ms |

**Verdict:** keep the rewrite on.
- It finds Phase 6 in 3 of 3 turns, against 2 of 3 without it, at a cost of under 1 s and one extra model call per turn.
- Only 3 questions were tested, each measured once.
- Inconsistency found: turn 2 sent the rewrite as both the keyword query and the vector query, while turn 3 kept the original as the keyword query.

### 6.2 Live chat test

| Turn | Result | Time to first text / whole turn |
|---|---|---|
| what is phase 6 about? | Correct answer; 8 citations, but **only 1 was Phase 6 content** (generation 1 index) | 7.4 s / 8.4 s |
| Check again | Failed: Groq 429 (tokens per minute) | 8.7 s |
| Phase 6 mein kya karna hai? | Failed: Groq 429 | 6.4 s |

Run on 7 Nov on the generation 1 index, using Groq `openai/gpt-oss-20b` with a Gemini fallback.

- **Calls used:** 16, of which 12 came from llm-service and 4 from memory-service's background work.
- **Groq limit:** 8,000 tokens per minute. Each answer call needs about 3,200–3,400 tokens, so across all users that is roughly 2 chat turns per minute.

**Model calls per chat turn** (read from the code; token counts not captured):

| Service | Call | When it happens |
|---|---|---|
| llm-service | Request analyzer (JSON mode) | Most turns; skipped for small talk |
| llm-service | Retrieval-query rewrite | Turns with history |
| llm-service | Web-search query rewrite | Only when web search runs |
| llm-service | Answer generation (streamed) | Every turn; on a 429 it retries, then falls back to Gemini |
| memory-service | Anchor extraction | After turns, while `ANCHOR_LLM_EXTRACTION` is on |
| memory-service | Fact extraction | After turns |
| memory-service | Summarisation and consolidation | Every 20 messages or 6,000 tokens |
| memory-service | Fact-relation judge | When facts are merged |

---

## 7. Latency, load and ingestion

### 7.1 Whole search (`pipeline.run`), as pasted from the runs

| Configuration | p50 | p95 |
|---|---|---|
| Fake embedder, in-memory stores | 133–201 ms | 233–302 ms |
| Real MiniLM + live Milvus/OpenSearch, no reranker (g1 and g2) | 400–577 ms | 592–1,058 ms |
| Run "p3a" (configuration not labelled; probably reranker or neighbours) | 819–1,694 ms | 934–4,688 ms |
| Run "p3ms": MiniLM reranker on | 1,987–2,404 ms | 2,993–4,601 ms |
| Timeout probe, default timeouts | 580–616 ms | 716–1,035 ms |

The query deadline is 1.8 s.

### 7.2 Milvus vector search

- At the old 0.5 s timeout: 119 searches, 0 failed. p50 229 ms, p95 337 ms, p99 353 ms, max 418 ms.
- The slowest search used 84% of the budget.
- In an earlier, busier sweep, 3 of about 560 searches timed out (about 0.5%). Each timeout silently degraded that query to keyword-only.
- The default timeout is now **1.0 s**.

### 7.3 Embedding service under load (priority lanes)

All-MiniLM-L6-v2 on CPU. A 128-text ingestion batch loops while one query arrives every 100 ms.

| Case | Query samples | p50 | p95 | Max | Queries over 400 ms |
|---|---|---|---|---|---|
| Before (single lock) | 3 | 8,852 ms | 10,481 ms | 10,481 ms | 3 of 3 |
| Lanes on, slice 8 | 52 | 210 ms | 726 ms | 3,550 ms | 8 |
| Lanes on, slice 2 | 96 | **102 ms** | **487 ms** | 1,191 ms | 10 |

- Idle query p50 is 33–120 ms (noisy, shared machine).
- A bulk batch takes 7.2 s before, and 7.0–9.2 s with slice 2.
- The flag ships off (`PRIORITY_LANES_ENABLED=false`). **Recommended on, with `BULK_SLICE_SIZE=2`.**

### 7.4 Ingestion and parsing

| Measurement | Result |
|---|---|
| Ingesting the 7 fixtures, real MiniLM | g1 69.5 s; g2 64.2–144.8 s (shared machine) |
| Ingesting the 7 fixtures, fake embedder | g1 76.4 s; g2 0.37 s (the old path wasted time outside the model) |
| Docling parse, 6-page PDF, warm | 15–20 s (about 3 s per page) |
| Docling, first file after a worker starts | 52–140 s (model loading) |
| Docling `NUM_THREADS` 2 / 4 / 6 / 8 / 12 | 24–32 s / 18.3 s / 15.0 s / 15.9 s / 23.2 s |
| Docling `TABLE_STRUCTURE=false`, `TABLE_MODE=fast`, `REUSE_CONVERTER=true` | no meaningful speed change |
| Dev reindex into generation 2 | 48 of 49 PDFs indexed; `c0.pdf` failed because its original can't be downloaded from storage (403) |

---

## 8. Combinations not tested yet

| Combination | Why it matters |
|---|---|
| Reranker + e5-large | Could give the best quality overall, if the latency can be fixed |
| Reranker + neighbour expansion | Both help held-out recall; the interaction is unknown |
| e5-large at MiniLM's chunk size | Separates the model's effect from the chunk-size effect |
| bge-m3, multilingual-e5-base | Smaller multilingual models; may give most of e5-large's gain for less cost |
| Faster reranker: top 10–15 only, `max_length` 256, ONNX int8 | Might bring MiniLM under the 0.8 s timeout |
| bge-reranker-v2-m3 quality | Only its timing was measured |
| Contextual chunk text (generation 3) | Never run against a real model |
| OCR | No OCR model installed; tested with a fake engine only |
| Full text for small documents (`RETRIEVAL_FULL_TEXT_ENABLED`) | Built, but not tested end-to-end |
| Query rewrite on the full benchmark | Only 3 questions tested |
| The live chat test on generation 2 | The live test ran on generation 1 |
| Low-relevance cut-off for citations | Proposed to remove noisy citations; not built |

---

## 9. Recommended configuration

### retrieval-service
```env
# Index: switch on generation 2 after c0.pdf is fixed
#   make activate GENERATION=2
EMBEDDING_MODEL_EXPECTED=all-MiniLM-L6-v2

# Phase 1 ranking (already the defaults)
MMR_LAMBDA=0.7
MMR_RELEVANCE_FLOOR=0.5
HEADING_MATCH_BOOST=1.0
DEDUPE_JACCARD_THRESHOLD=0.9
BALANCE_ACROSS_FILES=true
OPENSEARCH_PHRASE_BOOST_ENABLED=true
EMBEDDING_FAILURE_FALLBACK_BM25=true
MILVUS_HNSW_EF=64
MILVUS_QUERY_TIMEOUT_SECONDS=1.0

# Change from the default
EXPAND_NEIGHBOURS=true

# Keep off
RERANK_ENABLED=false
COVERAGE_ENABLED=false
COVERAGE_RANK_SIGNAL_ENABLED=false
OCR_ENABLED=false
CONTEXTUAL_CHUNKS_ENABLED=false
```

### embedding-service
```env
PRIORITY_LANES_ENABLED=true
BULK_SLICE_SIZE=2
QUERY_CACHE_SIZE=1000
# leave QUERY_CACHE_REDIS_URL empty (untested against a real server)
```

### llm-service
```env
RETRIEVAL_TOP_K=8
RETRIEVAL_MAX_TOKENS=4000
RETRIEVAL_QUERY_REWRITE_ENABLED=true
RETRIEVAL_PREVIOUS_CHUNKS_ENABLED=true
RETRIEVAL_FULL_TEXT_ENABLED=false
```

### memory-service
```env
ANCHOR_USER_ONLY_PINNING=true
ANCHOR_LLM_EXTRACTION=false   # saves a call per turn; loses model-judged anchors such as decisions and open items
```

### Expected results with this setup

| Measure | Value |
|---|---|
| Recall@5, main / held-out | 0.993 / 0.939 |
| MRR, main / held-out | 0.875 / 0.743 |
| Exit-criteria questions | 8/8 main, 6/6 held-out |
| Search time | about 0.4–0.6 s median |

---

## 10. Test suites (fresh run, 7 Nov, 13:23 UTC)

| Repo | Suite | Total | Passed | Failed | Errors | Skipped |
|---|---|---|---|---|---|---|
| retrieval-service | Unit + benchmark smoke | 261 | 261 | 0 | 0 | 0 |
| retrieval-service | Integration (Postgres, Kafka, Milvus, OpenSearch) | 63 | 63 | 0 | 0 | 0 |
| embedding-service | Unit | 51 | 51 | 0 | 0 | 0 |
| llm-service | All | 773 | 771 | 0 | 0 | 2 |
| memory-service | All | 423 | 419 | 3 | 1 | 0 |

memory-service's 3 failures and 1 error also fail on the commit before the anchor change (`4caa558`). They come from the shared dev Cassandra, not from this work.

---

## 11. Before launch

1. **Fix `c0.pdf`** (its original is missing from storage), then switch on generation 2.
2. **Turn on priority lanes** in embedding-service, with `BULK_SLICE_SIZE=2`.
3. **Raise Groq capacity** (a higher tier or a second provider in the order). 8,000 tokens per minute is about 2 chat turns a minute across all users.
4. **Reduce model calls per turn:** fold the retrieval-query rewrite into the request analyzer's call, and turn off the model-based anchor pass.
5. **Fix the rewrite timing metric**, and make the rule for keyword query vs vector query deliberate.
6. **Re-run the 3-question test on generation 2** to confirm the noisy citations are gone.
