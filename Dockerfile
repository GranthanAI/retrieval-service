# ==============================================================================
# STAGE 1: Builder
# ==============================================================================
FROM python:3.12-slim AS builder

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Matches the runtime stage's WORKDIR (/app) deliberately: `uv sync` bakes an
# absolute shebang into installed console scripts like `uvicorn`. If this
# stage builds at a different path than where the venv is copied to below,
# those scripts fail at runtime with "no such file or directory".
WORKDIR /app

COPY pyproject.toml uv.lock ./

# Exactly what uv.lock pins (--frozen fails instead of re-resolving), with the CPU build of PyTorch instead of the default
# group's CUDA wheels: the server has no GPU.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev --no-group torch-default --group torch-cpu

# Tokenizers are downloaded on first use: bake them in so the service needs no extra internet host at run time.
# cl100k_base = the OpenAI embedding model (app/ingestion/tokenization.py); the MiniLM tokenizer = the local model's chunking
# and TOKEN_COUNT_TOKENIZER_ID (app/query/tokens.py).
RUN TIKTOKEN_CACHE_DIR=/opt/tiktoken HF_HOME=/opt/huggingface /app/.venv/bin/python -c \
    "import tiktoken; tiktoken.get_encoding('cl100k_base'); from huggingface_hub import hf_hub_download; hf_hub_download('sentence-transformers/all-MiniLM-L6-v2', 'tokenizer.json')"

# ==============================================================================
# STAGE 2: Runtime
# ==============================================================================
FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken \
    HF_HOME=/opt/huggingface

# antiword reads legacy .doc uploads (LEGACY_DOC_COMMAND); without it .doc gets a "save as .docx" error.
RUN apt-get update && apt-get install -y --no-install-recommends antiword \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -r appgroup && useradd -r -g appgroup -s /sbin/nologin appuser

WORKDIR /app

# Ownership is set while copying: a later `chown -R` would store every file a second time.
COPY --from=builder --chown=appuser:appgroup /app/.venv /app/.venv
COPY --from=builder --chown=appuser:appgroup /opt/tiktoken /opt/tiktoken
# Writable: Docling downloads its models into HF_HOME on first use.
COPY --from=builder --chown=appuser:appgroup /opt/huggingface /opt/huggingface

COPY --chown=appuser:appgroup app /app/app
COPY --chown=appuser:appgroup protos /app/protos
COPY --chown=appuser:appgroup alembic.ini /app/
# First-time setup on a new server (README, "First-time setup in a container").
COPY --chown=appuser:appgroup scripts/provision_milvus_collection.py scripts/provision_opensearch_index.py scripts/generation.py /app/scripts/
COPY --chown=appuser:appgroup README.md /app/

RUN chown appuser:appgroup /app

USER appuser

# gRPC (api/all) and HTTP health/metrics (every mode) — DEPLOYMENT_MODE
# selects behavior at runtime (LLD §9), a single image for both deployments.
EXPOSE 50060
EXPOSE 8060

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8060"]
