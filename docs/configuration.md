# Configuration: models and parsing

Everything below is a field of `Settings` (`app/core/config.py`). Set it as an environment variable or in `.env`; the defaults are the
values in `.env.example`. A wrong value (an unknown `DOCLING_DEVICE`, a malformed `RERANK_COVERAGE_THRESHOLDS`) fails when the service
starts, not at the first query. `tests/unit/test_configurable.py` checks that `.env.example` lists only real settings and loads cleanly.

The embedding service has its own settings (`embedding-service/.env.example`). Where a choice spans both services, both halves are shown.

## What changing a setting requires

| You change | Where | You must |
|---|---|---|
| Reranker on/off, which reranker, its timeout, `RERANK_TOP_N` | retrieval-service (`RERANK_*`); the model also has to be enabled in embedding-service (`RERANKER_MODEL`, `RERANKER_ALLOWED_MODELS`) | restart. No re-index. |
| Coverage thresholds, `COVERAGE_ENABLED`, `EXPAND_NEIGHBOURS` | retrieval-service | restart. No re-index. |
| Docling: `ENABLED`, `DEVICE`, `NUM_THREADS`, `DOCUMENT_TIMEOUT_SECONDS`, `REUSE_CONVERTER` | retrieval-service | restart. Affects documents uploaded afterwards. |
| Docling: `TABLE_STRUCTURE`, `TABLE_MODE` | retrieval-service | restart, **and build a new index generation** to apply it to documents already indexed (the generation's `parser_version` records it, and `make reindex` refuses on a mismatch). |
| **Embedding model** (`MODEL_NAME`, prefixes, `MAX_SEQ_LENGTH`) | embedding-service | **build a new index generation** (below). Never switch it on a live index. |
| Chunk sizes (`CHUNK_*_V2`), contextual text | retrieval-service | new index generation. |

If you change a parse or chunk setting without a new generation, documents indexed from then on use the new value while older ones keep the
old one. The active generation is never rewritten in place.

## Reranker: use it or not, and which one

```
retrieval-service:   RERANK_ENABLED=true
                     RERANK_MODEL=cross-encoder/ms-marco-MiniLM-L-6-v2     # empty = embedding-service's default
embedding-service:   RERANKER_MODEL=BAAI/bge-reranker-v2-m3               # its default
                     RERANKER_ALLOWED_MODELS=cross-encoder/ms-marco-MiniLM-L-6-v2
                     RERANKER_MAX_LOADED=1                                  # models kept in memory; others are evicted least-recently-used
```

A request may only select a model that embedding-service lists (`RERANKER_MODEL` or `RERANKER_ALLOWED_MODELS`); anything else is refused with
INVALID_ARGUMENT, so no caller can make the service download or load an arbitrary model. If the call fails or is too slow the query falls
back to the non-reranked path and `retrieval_rerank_fallback_total` counts it.

**Measured cost on this machine (CPU, 12 logical cores), 30 passages per query:**

| Reranker | Time per query | Memory | Source |
|---|---|---|---|
| `cross-encoder/ms-marco-MiniLM-L-6-v2` (English) | 2.59 s median, 4.35 s p95 (passages of 200 tokens, shared machine). In the full pipeline with real chunks: 2.0 to 2.4 s median, 3.0 to 4.6 s p95 | 610 MB | embedding-service `docs/reranker-benchmark.md`; `p3-ms-real.json` |
| `BAAI/bge-reranker-v2-m3` (multilingual) | **34.6 s median, 43.4 s p95** (20 calls, idle machine, passages of 200 tokens) | 2.8 GB peak, 12 s to load | `scripts/bench_rerank.py` run on 2026-11-07 |

The defaults are `RERANK_TIMEOUT_SECONDS=0.8`, `MILVUS_QUERY_TIMEOUT_SECONDS=1.0` (raised from 0.5) and `QUERY_PIPELINE_DEADLINE_SECONDS=1.8`. **Neither reranker fits them on CPU**: with
`RERANK_ENABLED=true` and the defaults every query would time out and fall back. That is why it ships off. To use one you must raise those
timeouts (and llm-service's retrieval timeout) or reduce the work (`RERANK_TOP_N`, a GPU). bge at 35 s per query is not usable
interactively on this CPU. With real (shorter) chunks it would be faster than 35 s, but I did not measure that.

**Coverage thresholds.** Reranker scores are not comparable across models (`ms-marco` returns raw logits, about -11 to +4 here), so
`RERANK_COVERAGE_THRESHOLDS` is a JSON table per model: `{"<RERANK_MODEL>": {"weak_min": x, "strong_min": y}}`; the key `default` applies when
`RERANK_MODEL` is empty. A reranker with no entry still returns `top_score` but no coverage verdict. **The table ships empty**: thresholds for `ms-marco` chosen on
the main set (`weak_min` -9, `strong_min` -4.5) caught 7 of 8 unanswerable questions there but flagged 12 of 41 answerable held-out questions
as weak or none-found (7 as none), so they would make the model deny covered questions. `bge-reranker-v2-m3` was never measured on the benchmark.
Leave `COVERAGE_ENABLED=false` until a reranker's thresholds hold up on questions they were not chosen on.

## Embedding model: which one

The model lives in embedding-service:

```
embedding-service:   MODEL_NAME=intfloat/multilingual-e5-large
                     QUERY_PREFIX=query:                  # added to GenerateEmbedding (single texts)
                     PASSAGE_PREFIX=passage:              # added to GenerateEmbeddings (batches)
                     MAX_SEQ_LENGTH=0                     # 0 = the model's own limit; a smaller number caps it
                     TOKENIZER_ID=                        # empty = derived from MODEL_NAME
```

Two safeguards:

* `MODEL_PATH` (a local copy) is used only if its last folder name matches `MODEL_NAME`. Otherwise it is ignored with a warning, so changing
  `MODEL_NAME` can never silently keep loading the old weights under the new name.
* retrieval-service takes the model it expects from the **active index generation**, not from a setting. If the embedding service answers with a
  different model or vector size, ingestion and queries fail with a mismatch error instead of mixing vectors from two models in one index.

**To switch the embedding model** (vectors are not comparable, so this is a new generation, never an in-place change):

1. Start a second embedding-service with the new `MODEL_NAME` and prefixes. Keep production on the old one.
2. `make generation-create GENERATION=3 ARGS="--embedding-model intfloat/multilingual-e5-large --embedding-dimension 1024"` creates the Milvus
   collection (sized for that model) and the OpenSearch index and registers the generation as `building`.
3. Point `EMBEDDING_SERVICE_GRPC_TARGET` at the second service, then `make reindex GENERATION=3`. It refuses unless that service serves the
   generation's model, and it does not touch the active generation.
4. `make activate GENERATION=3 ARGS="--candidate-query-prefix 'query: ' --candidate-passage-prefix 'passage: '"` benchmarks both generations,
   each with its own model, and switches only if the new one is not worse on both question sets. Add `--dry-run` to check without switching.
   Then repoint production at the new embedding service.

The benchmark can also compare models without touching any index: `python -m evaluation.run --real --embedding-model <id> --query-prefix ...`.

## Production: text-embedding-3-small (768 dimensions)

Local `all-MiniLM-L6-v2` (384) stays the development default. The provider itself is configured in embedding-service
(`EMBEDDING_PROVIDER=openai`, `OPENAI_API_KEY`; see its `reports/openai-embeddings.md`). **None of this has been run against a real
OpenAI key.**

Variables for retrieval-service (api and worker):

```
EMBEDDING_MODEL_EXPECTED=text-embedding-3-small
EMBEDDING_DIMENSION_EXPECTED=768
EMBEDDING_QUERY_TIMEOUT_SECONDS=1.0      # per attempt
EMBEDDING_RETRY_ATTEMPTS=1               # 2 attempts
QUERY_PIPELINE_DEADLINE_SECONDS=3.0
RETRIEVAL_CALLER_DEADLINE_SECONDS=4.0    # = llm-service RETRIEVAL_GRPC_DEADLINE_MS=4000
RERANK_ENABLED=false                     # the openai embedding-service has no reranker
```

The timeouts nest: 2 x 1.0 s embedding + 0.5 s keyword search < 3.0 s pipeline < 4.0 s caller. The service warns at startup
(`lifespan.timeouts_do_not_nest`) when they do not. When the query cannot be embedded it is answered from keywords alone
(`EMBEDDING_FAILURE_FALLBACK_BM25`), counted in `retrieval_embedding_fallback_total{reason}`.

The tokenizer is `tiktoken:cl100k_base` (from `GetModelInfo`), baked into the Docker image (`TIKTOKEN_CACHE_DIR`). Chunks stay as
small as today: `CHUNK_MODEL_LIMIT_TOKENS=256`, although the model reads 8191. `TOKEN_COUNT_TOKENIZER_ID` (the `max_tokens` budget
of a response) stays MiniLM's.

Billed tokens are published as `usage.metered` (billing-service prices the model): one event per document for indexing, one per
query, through the outbox. **A worker (`DEPLOYMENT_MODE=worker` or `all`) must be running to publish them.** `make reindex` prints
its tokens instead (operator cost).

### Order for an empty production

1. billing-service: deploy and `python -m billing.cli pricing seed`.
2. embedding-service in openai mode.
3. retrieval-service with the variables above, then, in the image and before the first start: `alembic upgrade head`,
   `python scripts/provision_milvus_collection.py` (creates the collection with `EMBEDDING_DIMENSION_EXPECTED` = 768) and
   `python scripts/provision_opensearch_index.py`. If the Milvus collection name is already taken by 384-dimension vectors, set a
   new `MILVUS_COLLECTION_NAME`; the service refuses to start on a dimension mismatch and never alters a collection.
4. Start the api and worker.

This gives generation 1 (chunker v1). If you want the chunker of a later generation, follow the next section on the empty store
before the first upload (the benchmark gate then makes billed calls).

### Order with existing data

Vectors of two models cannot share an index, so this builds a new generation next to the old one. `N` = the next unused
generation number (`make generation-status`). Do it from a checkout (`uv sync --group eval`): activation runs the benchmark.

1. billing-service deployed and price-seeded.
2. Start a **second** embedding-service in openai mode (another port). The running one stays on MiniLM.
3. `make generation-bootstrap` (only if no generation is registered yet).
4. `make generation-create GENERATION=2 ARGS="--embedding-model text-embedding-3-small --embedding-dimension 768"`
5. `EMBEDDING_SERVICE_GRPC_TARGET=<second> make reindex GENERATION=2` (billed; prints the tokens). Re-run it until every
   READY document is covered; documents uploaded meanwhile go to the old generation only, so pause uploads or run it again.
6. `EMBEDDING_SERVICE_GRPC_TARGET=<second> EMBEDDING_QUERY_TIMEOUT_SECONDS=10 make activate GENERATION=2 ARGS="--candidate-via-service --dry-run"`,
   then without `--dry-run`. The active side is embedded locally, the candidate through the second service (billed). It refuses
   if the new generation scores worse on the benchmark.
7. Immediately set the production variables above, point `EMBEDDING_SERVICE_GRPC_TARGET` at the openai service (or switch the
   first one to openai; memory-service shares it, see its own migration) and restart api and workers. Between the activation and
   the restart, queries are answered from keywords only and new uploads fail with a model mismatch: keep uploads paused.

Rollback: restore the old variables and embedding-service, then `make activate GENERATION=1 ARGS="--active-via-service"`. It
needs every READY document in generation 1 (re-index those added after the switch) **and the same benchmark gate applies**: if
MiniLM scores below the OpenAI generation it is refused, and there is no force flag. Decide this before switching.

### Similarity settings that depend on the model

| Setting (override key) | Value | What it compares | Status |
|---|---|---|---|
| `MMR_RELEVANCE_FLOOR` (`mmr_relevance_floor`) | 0.5 | a candidate's RRF score, min-max normalised within the pool (not a cosine; the dense ranks behind it come from the model). Also gates the per-file picks | **calibrate** |
| `MMR_LAMBDA` (`mmr_lambda`) | 0.7 | weight of that relevance against the chunk-to-chunk **cosine** of the embeddings | **calibrate** |
| `DEDUPE_JACCARD_THRESHOLD` | 0.9 | word-3-shingle overlap of two chunk texts | model-independent |
| `HEADING_MATCH_BOOST` | 1.0 | not a threshold: a word-pair match between query and heading | model-independent |
| `RERANK_COVERAGE_THRESHOLDS` | empty | reranker score, already per reranker model | unused without a reranker |
| `COVERAGE_RANK_STRONG_MIN` / `WEAK_MIN` | 0.55 / 0.30 | the best candidate's rank-based score; signal is off | ranks only |
| request `min_relevance_score` | caller's (llm-service sends 0) | reranker score only | unused without a reranker |

Override with `EMBEDDING_SIMILARITY_OVERRIDES={"text-embedding-3-small": {"mmr_lambda": <n>}}`. No values are set: calibrating
them needs an API key and the benchmark.

## Docling (PDF, Word, PowerPoint, Excel, HTML)

| Setting | Default | Effect |
|---|---|---|
| `DOCLING_ENABLED` | `true` | `false` refuses those file types with a clear message and never imports Docling. Text, Markdown, CSV and code files still work. A text-only deployment then starts without loading torch (importing the parser took 77 s cold when Docling was loaded). |
| `DOCLING_TABLE_STRUCTURE` | `true` | Table detection. See the timings below: it did not change the parse time on the test PDF. Changes what is extracted: new generation. |
| `DOCLING_TABLE_MODE` | empty | Docling's default, or `fast` / `accurate`. Changes what is extracted: new generation. |
| `DOCLING_DEVICE` | `auto` | `auto`, `cpu`, `cuda`, `mps`, `xpu`. A GPU was not available here and was not measured. |
| `DOCLING_NUM_THREADS` | `0` | Docling's own default. |
| `DOCLING_DOCUMENT_TIMEOUT_SECONDS` | `0` | Stops a document that takes longer than this. `0` = no limit. |
| `DOCLING_REUSE_CONVERTER` | `false` | One shared converter instead of a new one per file; parses are then one at a time. |

**Measured on this machine** (6-page text-and-table PDF, idle CPU, same process; each line is consecutive parses):

| Setting | Parse time |
|---|---|
| defaults: new converter per file | 18.6 s, 28.8 s (20.1 s in an earlier run) |
| `DOCLING_REUSE_CONVERTER=true` | 20.9 s (builds it), then 16.2 s, 17.7 s |
| `DOCLING_TABLE_STRUCTURE=false` | 18.2 s, 18.6 s |
| `DOCLING_TABLE_MODE=fast` | 19.6 s, 20.2 s |
| `DOCLING_NUM_THREADS=2` | 32.3 s, 24.1 s |
| `DOCLING_NUM_THREADS=4 / 6 / 8 / 12` | 18.3 s / 15.0 s / 15.9 s / 23.2 s (second parse of each) |

So a 5 to 6 page PDF takes **about 15 to 20 s** once the worker is warm, and none of these settings changes that much on this CPU. The first
file after a worker starts is far slower (52 s, 57 s and 140 s in three measurements: model loading). Too few threads (2) is clearly slower,
and using all 12 logical cores is not better than 6 to 8. The remaining cost is Docling's layout model running on the CPU, about 3 s per page;
a GPU (`DOCLING_DEVICE=cuda`) is the lever I would try, but it is untested here. Reusing the converter saves the repeated model setup but
the per-page work dominates.

Not verified: whether the table text is as good with `DOCLING_TABLE_STRUCTURE=false` (one table block was found either way; the text was not
compared), so do not turn it off expecting a speed-up or assuming no loss.

## Optional features (all off by default)

| Setting | Notes |
|---|---|
| `OCR_ENABLED` | OCR only on PDF pages with fewer than `OCR_MIN_CHARS_PER_PAGE` characters, at most `OCR_MAX_PAGES_PER_DOCUMENT` per file. Needs an OCR model for Docling that is not installed here, so the code path is tested with a fake engine only. Without a model it records `engine_unavailable` and indexes the file as before. |
| `CONTEXTUAL_CHUNKS_ENABLED` | Master switch. When on, and only for a generation created with `--contextual`, a model named by `CONTEXT_LLM_URL` / `CONTEXT_LLM_MODEL` / `CONTEXT_LLM_API_KEY` receives each chunk's text and writes one or two sentences placing it in its document. **This sends document text to that model.** Tested with a mock endpoint only; never run against a live model. |
| `EXPAND_NEIGHBOURS` | Adds the previous and next chunk of the same section while `max_tokens` allows. |
| `LOG_QUERY_TEXT` | Adds the query text to the `retrieval.feedback` log line. A hash is always logged; document content never is. |
