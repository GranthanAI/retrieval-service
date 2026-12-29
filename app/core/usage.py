"""Collects the tokens an embedding provider bills, for whoever wraps the calls in `collect()`.

Only a provider that bills by token sets `total_tokens` on a response (local models never do, and a cached answer says 0)."""
import contextlib
from collections.abc import Iterator
from contextvars import ContextVar

_tally: ContextVar[dict[str, int] | None] = ContextVar("embedding_usage", default=None)


@contextlib.contextmanager
def collect() -> Iterator[dict[str, int]]:
    """Yields {model: billed tokens}, filled by the embedding calls made inside the block (tasks started in it included)."""
    tally: dict[str, int] = {}
    token = _tally.set(tally)
    try:
        yield tally
    finally:
        _tally.reset(token)


def add(response) -> None:
    """Adds an embedding response's `total_tokens` to the collector in effect, if any."""
    tally = _tally.get()
    if tally is None or not response.HasField("total_tokens") or response.total_tokens <= 0:
        return
    tally[response.model] = tally.get(response.model, 0) + int(response.total_tokens)
