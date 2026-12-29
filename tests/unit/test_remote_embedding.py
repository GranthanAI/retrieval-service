"""A remote (billed) embedding model: tiktoken chunking, nested timeouts, keyword fallback, per-model thresholds, usage.metered.
No network: the tiktoken encoding is a byte-level one built here, the embedding-service is a fake stub."""
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
import tiktoken

from app.clients.embedding_client import EmbeddingClient
from app.core import usage
from app.core.config import Settings, deadline_warnings, settings
from app.core.exceptions import IndexMappingError
from app.events import usage_events
from app.grpc import embedding_pb2
from app.ingestion import build, tokenization
from app.ingestion.tokenization import ModelProfile, TiktokenCounter, WordTokenCounter, load_counter
from app.query import thresholds, tokens
from app.stores import milvus_repository

_BYTES = tiktoken.Encoding("bytes", pat_str=r"(?s:.)", mergeable_ranks={bytes([i]): i for i in range(256)}, special_tokens={})


@pytest.fixture
def byte_encoding(monkeypatch):
    monkeypatch.setattr(tiktoken, "get_encoding", lambda name: _BYTES)
    load_counter.cache_clear()
    tokens._tokenizer.cache_clear()
    tokens._warmed_tiktoken.clear()
    yield
    load_counter.cache_clear()
    tokens._tokenizer.cache_clear()
    tokens._warmed_tiktoken.clear()


def test_tiktoken_id_counts_and_splits(byte_encoding):
    counter = load_counter("tiktoken:cl100k_base")
    assert isinstance(counter, TiktokenCounter) and counter.name == "tiktoken:cl100k_base"
    assert counter.count("abc") == 3 and counter.count("") == 0
    text = "alpha beta gamma " * 40 + "é€😀" * 30          # multi-byte characters span several tokens
    pieces = counter.split(text, 20)
    assert all(0 < counter.count(p) <= 20 for p in pieces)
    assert "".join(pieces).replace(" ", "") == text.replace(" ", "")


def test_unloadable_tiktoken_encoding_falls_back_to_the_word_estimate(monkeypatch):
    def offline(name):
        raise OSError("no network")

    monkeypatch.setattr(tiktoken, "get_encoding", offline)
    load_counter.cache_clear()
    assert isinstance(load_counter("tiktoken:cl100k_base"), WordTokenCounter)
    load_counter.cache_clear()


def test_query_token_count_uses_tiktoken_only_after_warm(byte_encoding, monkeypatch):
    monkeypatch.setattr(settings, "TOKEN_COUNT_TOKENIZER_ID", "tiktoken:cl100k_base")
    assert tokens.count("one two three") == 4          # the estimate: a query never loads (downloads) an encoding
    tokens._tokenizer.cache_clear()
    assert tokens.warm() is True
    assert tokens.count("one two three") == len("one two three")


@pytest.mark.parametrize("max_seq_length,expected", [(8191, 256), (256, 256), (128, 128)])
def test_chunk_limit_does_not_grow_with_the_model(monkeypatch, max_seq_length, expected):
    monkeypatch.setattr(build.runtime, "profile", ModelProfile("m", 768, max_seq_length, "tiktoken:cl100k_base"))
    assert build._model_limit() == expected


def test_default_and_production_timeouts_nest():
    assert deadline_warnings(Settings(_env_file=None)) == []
    production = Settings(_env_file=None, EMBEDDING_QUERY_TIMEOUT_SECONDS=1.0, EMBEDDING_RETRY_ATTEMPTS=1,
                          QUERY_PIPELINE_DEADLINE_SECONDS=3.0, RETRIEVAL_CALLER_DEADLINE_SECONDS=4.0)
    assert deadline_warnings(production) == []


def test_timeouts_that_do_not_nest_are_reported():
    slow = Settings(_env_file=None, EMBEDDING_QUERY_TIMEOUT_SECONDS=1.0, EMBEDDING_RETRY_ATTEMPTS=2)
    assert "QUERY_PIPELINE_DEADLINE_SECONDS" in deadline_warnings(slow)[0]
    caller = deadline_warnings(Settings(_env_file=None, QUERY_PIPELINE_DEADLINE_SECONDS=3.0))
    assert len(caller) == 1 and "RETRIEVAL_GRPC_DEADLINE_MS" in caller[0]


def test_similarity_overrides_apply_to_the_active_model_only(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_SIMILARITY_OVERRIDES", '{"text-embedding-3-small": {"mmr_lambda": 0.6}}')
    assert thresholds.value("mmr_lambda", 0.7) == 0.7
    monkeypatch.setattr(settings, "EMBEDDING_MODEL_EXPECTED", "text-embedding-3-small")
    assert thresholds.value("mmr_lambda", 0.7) == 0.6
    assert thresholds.value("mmr_relevance_floor", 0.5) == 0.5


@pytest.mark.parametrize("bad", ['[]', '{"m": {"typo": 1}}', '{"m": {"mmr_lambda": 2}}', 'nope'])
def test_malformed_overrides_fail_at_startup(bad):
    with pytest.raises(ValueError):
        Settings(_env_file=None, EMBEDDING_SIMILARITY_OVERRIDES=bad)


class _Stub:
    def __init__(self, total_tokens):
        self.total_tokens = total_tokens

    def _extra(self):
        return {} if self.total_tokens is None else {"total_tokens": self.total_tokens}

    async def GenerateEmbedding(self, request, timeout):
        return embedding_pb2.EmbeddingResponse(model=settings.EMBEDDING_MODEL_EXPECTED, dimension=384, embedding=[0.0], **self._extra())

    async def GenerateEmbeddings(self, request, timeout):
        return embedding_pb2.BatchEmbeddingResponse(
            model=settings.EMBEDDING_MODEL_EXPECTED, dimension=384,
            embeddings=[embedding_pb2.FloatVector(values=[0.0]) for _ in request.texts], **self._extra())


@pytest.mark.parametrize("total_tokens,expected", [(7, 21), (0, 0), (None, 0)])
async def test_billed_tokens_are_summed_over_batches(monkeypatch, total_tokens, expected):
    from app.grpc import embedding_pb2_grpc

    monkeypatch.setattr(embedding_pb2_grpc, "EmbeddingServiceStub", lambda channel: _Stub(total_tokens))
    monkeypatch.setattr(settings, "EMBEDDING_BATCH_SIZE", 2)
    client = EmbeddingClient("unused:1")
    monkeypatch.setattr(client, "_get_channel", lambda: None)
    with usage.collect() as tally:
        await client.embed_chunks(["a"] * 5)          # three batches
    assert sum(tally.values()) == expected


def _outbox(monkeypatch):
    rows = []

    async def insert(db, **kwargs):
        rows.append(kwargs)

    async def commit():
        pass

    @asynccontextmanager
    async def session():
        yield SimpleNamespace(commit=commit)

    monkeypatch.setattr(usage_events.OutboxRepository, "insert", insert)
    return session, rows


async def test_usage_event_follows_the_billing_contract(monkeypatch):
    session, rows = _outbox(monkeypatch)
    user = str(uuid.uuid4())
    await usage_events.record(session, user, usage_events.INGEST, {"text-embedding-3-small": 42})
    [row] = rows
    event = row["payload"]
    assert row["topic"] == "usage.metered" and event["event_id"] == str(row["event_id"])
    assert (event["user_id"], event["producer"], event["feature"]) == (user, "retrieval-service", "retrieval.ingest")
    assert event["calls"] == [{"provider": "openai", "model": "text-embedding-3-small", "purpose": "retrieval.ingest",
                               "input_tokens": 42, "cached_input_tokens": 0, "output_tokens": 0, "usage_estimated": False}]


async def test_nothing_is_published_for_a_local_model_or_a_non_uuid_user(monkeypatch):
    session, rows = _outbox(monkeypatch)
    await usage_events.record(session, str(uuid.uuid4()), usage_events.QUERY, {})
    usage_events.record_in_background(session, str(uuid.uuid4()), usage_events.QUERY, {})
    await usage_events.record(session, "eval-user", usage_events.QUERY, {"m": 1})     # never raises
    await usage_events.drain()
    assert rows == []


async def test_outbox_worker_keys_usage_events_by_user(monkeypatch):
    from app.workers import outbox_worker

    sent = []
    rows = [SimpleNamespace(topic="usage.metered", payload={"user_id": "u1"}), SimpleNamespace(topic="file.deleted", payload={})]

    async def fetch(db, limit):
        return rows

    async def noop(*args):
        pass

    async def send(topic, message, key=None):
        sent.append((topic, key))

    monkeypatch.setattr(outbox_worker.OutboxRepository, "fetch_unprocessed_for_update", fetch)
    monkeypatch.setattr(outbox_worker.OutboxRepository, "mark_processed", noop)
    await outbox_worker._publish_batch(SimpleNamespace(commit=noop), SimpleNamespace(send_and_wait=send))
    assert sent == [("usage.metered", b"u1"), ("file.deleted", None)]


@pytest.mark.parametrize("stored,fails", [(384, False), (768, True), (None, False)])
async def test_a_collection_of_another_dimension_fails(monkeypatch, stored, fails):
    client = SimpleNamespace(
        has_collection=lambda name: stored is not None,
        describe_collection=lambda name: {"fields": [{"name": "chunk_id", "params": {}}, {"name": "embedding", "params": {"dim": stored}}]})
    monkeypatch.setattr(milvus_repository, "_get_client", lambda: client)
    if fails:
        with pytest.raises(IndexMappingError):
            await milvus_repository.MilvusRepository().verify_dimension()
    else:
        await milvus_repository.MilvusRepository().verify_dimension()
