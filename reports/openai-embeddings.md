# OpenAI embeddings for production (text-embedding-3-small, 768): retrieval-service

MiniLM (384) stays the development default. No call was made to OpenAI or any other provider. No Docker image was built or pulled.
Settings, production order and thresholds: `docs/configuration.md`, "Production: text-embedding-3-small".

## Done

* **Proto**: `embedding.proto` copied from embedding-service and regenerated (`total_tokens`).
* **Tokenizer**: `tiktoken:<encoding>` for chunking and for `TOKEN_COUNT_TOKENIZER_ID`; a query never downloads one.
* **Chunk size**: capped at `CHUNK_MODEL_LIMIT_TOKENS=256`, so an 8191-token model does not make chunks bigger.
* **Timeouts**: defaults unchanged; production values documented; startup warning when they do not nest.
* **Fallback**: keyword-only when the query cannot be embedded, now counted in `retrieval_embedding_fallback_total`.
* **Thresholds**: `EMBEDDING_SIMILARITY_OVERRIDES` for `mmr_lambda` and `mmr_relevance_floor`. Values unchanged.
* **Dimension guard**: startup fails when the active Milvus collection has another vector size.
* **Usage**: `usage.metered` through the outbox (Kafka key = user_id): one per document for indexing, one per query. Local
  models publish nothing. A worker must be running to publish.
* **Activation**: the benchmark gate could only load Hugging Face models, so it could not activate an OpenAI generation.
  `activate --candidate-via-service` / `--active-via-service` embeds through embedding-service instead.
* **Image**: CPU-only torch (`torch-cpu` dependency group, same versions as development); the unlocked `uv sync` fallback is
  gone; `COPY --chown` instead of `chown -R` (no second copy of the venv); tokenizer files baked in.

## Checked without a build

`uv lock --check` passes. The default `uv export` differs from before only by `tiktoken`. The export with `--group torch-cpu`
has `torch==2.14.0+cpu` / `torchvision==0.29.0+cpu` on Linux and no `nvidia-*` or `cuda*` package.

## Open

1. **Build the image**: new size, that it installs and starts, that the baked tokenizers load offline, and that Docling works
   on CPU torch. CI's build and import steps cover part of this.
2. **Calibrate** `mmr_lambda` and `mmr_relevance_floor` (needs a key).
3. Measure real embedding latency; 1.0 s / 3.0 s / 4.0 s are the planned values, not measurements. llm-service retries a
   `TIMEOUT` or `UNAVAILABLE` answer once, so a bad case can take two deadlines.
4. A call that times out here after OpenAI billed it is not metered. A crash between embedding and the outbox write loses that
   record; `retrieval_usage_metering_failures_total` counts failed writes.
5. The migration commands (create, reindex, activate) were not run; `ServiceEmbedder` has never run against a service.
6. Integration tests (they need containers) were not run.
7. The image holds `cl100k_base` and the MiniLM tokenizer only; another encoding is downloaded at first use.

## Tests

`uv run pytest tests/unit`: 288 passed (14 min 31 s), against a baseline of 263 passed, 1 skipped; 24 tests are new. `ruff check --select E9,F63,F7,F82` (the repo's lint) passes on app, tests, scripts and evaluation. `tests/integration` was not run.
