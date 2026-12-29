"""Similarity settings that depend on the embedding model: EMBEDDING_SIMILARITY_OVERRIDES[<active model>][<key>], else the
setting's own value."""
import json

from app.core.config import settings
from app.stores import generations


def value(key: str, default: float) -> float:
    table = json.loads(settings.EMBEDDING_SIMILARITY_OVERRIDES or "{}")
    return float(table.get(generations.expected_embedding()[0], {}).get(key, default))
