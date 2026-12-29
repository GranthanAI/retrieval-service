import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.clients.embedding_client import EmbeddingClient
from app.clients.file_service_client import FileServiceClient
from app.core.config import deadline_warnings, settings
from app.core.exceptions import IndexMappingError, IndexMissingError
from app.core.logging import get_logger
from app.db.postgres import dispose_engine, get_engine
from app.db.session import get_session_factory
from app.events.consumers.file_deleted_consumer import run_file_deleted_consumer
from app.events.consumers.file_processing_retry_consumer import run_file_processing_retry_consumer
from app.events.consumers.file_uploaded_consumer import run_file_uploaded_consumer
from app.events.ingestion_pool import BoundedIngestionPool
from app.events.producers.processing_status_producer import start_producer, stop_producer
from app.events import usage_events
from app.grpc.retrieval_servicer import RetrievalServicer
from app.grpc.server import start_server, stop_server
from app.ingestion import build
from app.query import tokens
from app.stores import generations
from app.stores.milvus_repository import MilvusRepository
from app.stores.opensearch_repository import OpenSearchRepository
from app.workers.generation_refresher import refresh_once, run_generation_refresher
from app.workers.outbox_worker import run_outbox_worker
from app.workers.reconciliation_worker import run_reconciliation_worker

logger = get_logger(__name__)


async def _verify_opensearch_mapping() -> None:
    """Refuse to start against an OpenSearch index whose mapping is wrong (every scoped query would silently return nothing). An
    unreachable OpenSearch is not fatal here: readiness reports it and the service recovers when it returns."""
    try:
        await OpenSearchRepository().verify_mapping()
    except (IndexMappingError, IndexMissingError):
        raise
    except Exception as exc:  # noqa: BLE001 - unreachable, not misconfigured
        logger.warning("lifespan.opensearch_mapping_check_skipped", error=str(exc))


async def _verify_milvus_dimension() -> None:
    """Refuse to start when the active collection holds vectors of another size than the configured model produces. A missing
    collection or an unreachable Milvus is not fatal (readiness and keyword-only search cover those)."""
    try:
        await MilvusRepository().verify_dimension()
    except IndexMappingError:
        raise
    except Exception as exc:  # noqa: BLE001 - unreachable, not misconfigured
        logger.warning("lifespan.milvus_dimension_check_skipped", error=str(exc))


async def _startup_api(app: FastAPI) -> None:
    """DEPLOYMENT_MODE=api branch (LLD §9): DB pool, gRPC server (Phase 9).
    Every real client `pipeline.run()` needs (embedding, File Service,
    Milvus, OpenSearch) is constructed once here and handed to the
    servicer — no more fakes at this layer.
    """
    app.state.db_engine = get_engine()
    session_factory = get_session_factory()
    await refresh_once(session_factory)           # which generation is active (legacy generation 1 until one is registered)
    await _verify_opensearch_mapping()
    await _verify_milvus_dimension()
    for problem in deadline_warnings(settings):
        logger.warning("lifespan.timeouts_do_not_nest", problem=problem)
    await asyncio.to_thread(tokens.warm)  # tokenizer for max_tokens/total_tokens: downloaded here, never inside a request

    embedding_client = EmbeddingClient()
    app.state.api_embedding_client = embedding_client

    file_service_client = FileServiceClient()
    app.state.file_service_client = file_service_client
    servicer = RetrievalServicer(
        session_factory=session_factory,
        file_service_client=file_service_client,
        embedding_client=embedding_client,
        milvus_repository=MilvusRepository(),
        opensearch_repository=OpenSearchRepository(),
    )
    app.state.grpc_server = await start_server(servicer)
    app.state.api_generation_stop = asyncio.Event()
    app.state.api_generation_task = asyncio.create_task(run_generation_refresher(session_factory, app.state.api_generation_stop))

    logger.info("lifespan.api.startup")


async def _startup_worker(app: FastAPI) -> None:
    """DEPLOYMENT_MODE=worker branch (LLD §9): DB pool, Kafka consumers,
    bounded ingestion pool (LLD §6.1.1), outbox worker (LLD §3.3). The
    reconciliation sweep lands in Phase 6.
    """
    app.state.db_engine = get_engine()
    session_factory = get_session_factory()

    embedding_client = EmbeddingClient()
    app.state.embedding_client = embedding_client

    await refresh_once(session_factory)
    await _verify_milvus_dimension()
    try:
        await build.ensure_model_profile(embedding_client)    # model name check + the tokenizer chunker v2 sizes chunks with
    except Exception as exc:  # noqa: BLE001
        if generations.current().chunker_version != "1":
            raise                                              # the active generation cannot be built without it: refuse to start
        logger.warning("lifespan.worker.model_profile_unavailable", error=str(exc))

    pool = BoundedIngestionPool(session_factory, embedding_client)
    await pool.start()
    app.state.ingestion_pool = pool

    producer = await start_producer()
    app.state.kafka_producer = producer

    stop_events: dict[str, asyncio.Event] = {}
    tasks: dict[str, asyncio.Task] = {}

    def _spawn(name: str, coro) -> None:
        stop_event = asyncio.Event()
        stop_events[name] = stop_event
        tasks[name] = asyncio.create_task(coro(stop_event))

    _spawn("file_uploaded_consumer", lambda se: run_file_uploaded_consumer(session_factory, pool, se))
    _spawn(
        "file_processing_retry_consumer", lambda se: run_file_processing_retry_consumer(session_factory, pool, se)
    )
    _spawn("file_deleted_consumer", lambda se: run_file_deleted_consumer(session_factory, se))
    _spawn("outbox_worker", lambda se: run_outbox_worker(session_factory, producer, se))
    if settings.RECONCILIATION_ENABLED:
        _spawn(
            "reconciliation_worker",
            lambda se: run_reconciliation_worker(session_factory, pool, embedding_client, se),
        )

    _spawn("generation_refresher", lambda se: run_generation_refresher(session_factory, se))

    app.state.worker_stop_events = stop_events
    app.state.worker_tasks = tasks

    logger.info("lifespan.worker.startup")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Startup/shutdown wiring for the Retrieval Service, branched on
    DEPLOYMENT_MODE (LLD §9). The FastAPI health app itself runs in every
    mode; only the mode-specific branch below differs. Never both a gRPC
    server and Kafka consumers in the same real deployment (api != worker),
    though DEPLOYMENT_MODE=all runs both for local/dev convenience.
    """
    logger.info("retrieval_service.startup.begin", deployment_mode=settings.DEPLOYMENT_MODE)

    if settings.DEPLOYMENT_MODE in ("api", "all"):
        await _startup_api(app)
    if settings.DEPLOYMENT_MODE in ("worker", "all"):
        await _startup_worker(app)

    logger.info("retrieval_service.startup.complete")
    try:
        yield
    finally:
        logger.info("retrieval_service.shutdown.begin")
        if settings.DEPLOYMENT_MODE in ("api", "all"):
            app.state.api_generation_stop.set()
            await app.state.api_generation_task
            await stop_server(app.state.grpc_server)
            await app.state.api_embedding_client.close()
            await app.state.file_service_client.close()
        if settings.DEPLOYMENT_MODE in ("worker", "all"):
            for stop_event in app.state.worker_stop_events.values():
                stop_event.set()
            await asyncio.gather(*app.state.worker_tasks.values())
            await app.state.ingestion_pool.stop()
            await app.state.embedding_client.close()
            await stop_producer()
        await usage_events.drain()          # query usage still being written
        await dispose_engine()
        logger.info("retrieval_service.shutdown.complete")
