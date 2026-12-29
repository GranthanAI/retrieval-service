"""`usage.metered` 1.0 events for billing-service (cost only), written to the transactional outbox.

One event per document for indexing and one per query. Nothing is written when nothing was billed (local embedding models).
The outbox worker (worker mode) publishes the rows, keyed by user_id."""
import asyncio
import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core import metrics
from app.core.config import settings
from app.core.logging import get_logger
from app.repositories.outbox_repository import OutboxRepository

logger = get_logger(__name__)

INGEST, QUERY = "retrieval.ingest", "retrieval.query"

_background: set[asyncio.Task] = set()      # strong references until the writes finish


def build_event(event_id: uuid.UUID, user_id: str, feature: str, tally: dict[str, int]) -> dict:
    return {
        "event_type": "usage.metered",
        "schema_version": "1.0",
        "event_id": str(event_id),
        "occurred_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "producer": "retrieval-service",
        "user_id": user_id,
        "conversation_id": None,
        "request_message_id": None,
        "feature": feature,
        "calls": [
            {"provider": "openai", "model": model, "purpose": feature, "input_tokens": tokens, "cached_input_tokens": 0,
             "output_tokens": 0, "usage_estimated": False}
            for model, tokens in tally.items()
        ],
        "fixed_cost_micro_inr": 0,
    }


async def record(session_factory: async_sessionmaker, user_id: str, feature: str, tally: dict[str, int]) -> None:
    """Writes one event to the outbox. Never raises: losing a cost record must not fail the query or the file."""
    if not tally:
        return
    try:
        user = str(uuid.UUID(user_id))      # billing needs the owner's uuid
        event_id = uuid.uuid4()             # fixed once written, so a re-published row is de-duplicated by billing
        async with session_factory() as db:
            await OutboxRepository.insert(db, event_id=event_id, topic=settings.KAFKA_TOPIC_USAGE_METERED,
                                          payload=build_event(event_id, user, feature, tally))
            await db.commit()
        metrics.usage_metered_total.labels(feature=feature).inc()
    except Exception as exc:  # noqa: BLE001
        metrics.usage_metering_failures_total.labels(feature=feature).inc()
        logger.error("usage_events.record_failed", feature=feature, tokens=sum(tally.values()), error=type(exc).__name__)


def record_in_background(session_factory: async_sessionmaker, user_id: str, feature: str, tally: dict[str, int]) -> None:
    """`record` off the request path (queries)."""
    if not tally:
        return
    task = asyncio.create_task(record(session_factory, user_id, feature, dict(tally)))
    _background.add(task)
    task.add_done_callback(_background.discard)


async def drain() -> None:
    if _background:
        await asyncio.gather(*list(_background), return_exceptions=True)
