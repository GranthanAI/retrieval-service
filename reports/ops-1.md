# ops-1 report: retrieval-service

| Part | Status |
| --- | --- |
| O1 CI (`.github/workflows/ci.yml`) | green locally |
| O2 Dockerfile / .dockerignore | not built locally |
| O3 metrics | n/a |
| O4 Sentry | done, tested with a fake event |

## O1 CI
`uv sync`, lint, `pytest tests/unit -m "not live_milvus"`, `docker build`. Lint: no linter configured, so `uvx ruff check --select E9,F63,F7,F82 app tests` (passes); `make lint` added. tests/integration (Kafka, Milvus, OpenSearch, Postgres) is not run.

Unit tests: 264 passed (259 existing plus 5 new).

## O2 Docker
Existing Dockerfile unchanged. Added .dockerignore. **`docker build` not run locally** (large dependency set over a slow link); CI will build it.

## O3 Metrics
Not in scope.

## O4 Sentry
`app/core/sentry.py` + `app/core/redaction.py`; initialised in `create_app()`, which every DEPLOYMENT_MODE (api, worker, all) goes through, so the API process and the worker process both get it. The three Kafka consumers and the ingestion pool capture once per event. Test: `tests/unit/test_sentry.py`.

Redaction (`app/core/redaction.py`): drops request bodies, cookies and `request.env`, query strings, local variables and user data except the id; blanks any key named like key, token, secret, password, credential, authorization, cookie, jwt, bearer, email, invite, share, signature, razorpay (substring) or otp, code, pin, phone, session, content, body, document, prompt, message, text, snippet, summary, fact, title, filename, payload (whole word); masks JWTs, Bearer tokens, e-mail addresses, Razorpay ids, API keys and URL secrets inside strings. `traces_sample_rate` 0.05, `send_default_pii=False`, no local variables. Without a DSN nothing starts.

## Environment variables the owner must set
`SENTRY_DSN` (empty = Sentry off), `SENTRY_ENVIRONMENT` (defaults to `ENVIRONMENT`), `SENTRY_RELEASE` (the git sha, set by the deploy)


## Still red / not done
Nothing red.
