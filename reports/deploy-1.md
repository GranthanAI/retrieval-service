# deploy-1: retrieval-service

| Item | Done |
|---|---|
| F3 setup scripts | The image now contains `scripts/provision_milvus_collection.py`, `scripts/provision_opensearch_index.py` and `scripts/generation.py`. README: "First-time setup in a container". `generation.py activate` needs `evaluation/` and the `eval` dependencies, so it stays a checkout-only command. |
| CI | After `docker build`: launcher check and `import app.main` inside the image. |
| CI workflow | It did not parse as YAML (unquoted `: ` in a step name). Fixed; it parses now. |

Unit tests (`tests/unit -m "not live_milvus"`, clean export of the repo without `.env`, before these commits, which change no Python): 263 passed,
1 skipped.

Image: `retrieval-service:deploy1` finished building locally, but it has **not been run** (work was limited to code changes). Still to check:

```bash
docker run --rm retrieval-service:deploy1 sh -c 'command -v uvicorn && uvicorn --version'
docker run --rm retrieval-service:deploy1 python -c "import app.main"
docker run --rm retrieval-service:deploy1 python scripts/provision_milvus_collection.py --help
docker run --rm retrieval-service:deploy1 python scripts/provision_opensearch_index.py --help
docker run --rm retrieval-service:deploy1 python scripts/generation.py --help
docker run --rm retrieval-service:deploy1 sh -c 'ls alembic.ini app/db/migrations/versions && alembic --help'
```

Open (not changed): the image installs the GPU build of torch (through docling), with several gigabytes of NVIDIA packages, so it is large and slow to build.
The Dockerfile also falls back to an unlocked `uv sync` if the frozen one fails.
