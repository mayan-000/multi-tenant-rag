"""Async PostgreSQL outbox worker using `SELECT ... FOR UPDATE SKIP LOCKED`.

Runs with `INGESTION_CONCURRENCY=1` to stay within the 512 MB free-tier container
memory budget and avoid idle Redis polling against Upstash command quotas.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.shared.database import WorkerSessionLocal
from app.shared.outbox import (
    OutboxEvent,
    claim_next_event,
    mark_event_completed,
    mark_event_retry_or_failed,
)

logger = logging.getLogger(__name__)

EventHandler = Callable[[OutboxEvent], Awaitable[None]]


async def process_one_event(
    handler: EventHandler,
    max_retries: int = 5,
    base_backoff_seconds: int = 5,
) -> bool:
    """Claim one due outbox event, execute handler, and record outcome.

    Returns True if an event was claimed and processed, False if the queue is empty.
    """
    async with WorkerSessionLocal() as session:
        async with session.begin():
            event = await claim_next_event(session)

    if event is None:
        return False

    try:
        await handler(event)
    except Exception as exc:
        logger.exception("Outbox event %s (%s) failed", event.id, event.event_type)
        async with WorkerSessionLocal() as session:
            async with session.begin():
                await mark_event_retry_or_failed(
                    session,
                    event.id,
                    error=str(exc),
                    max_retries=max_retries,
                    base_backoff_seconds=base_backoff_seconds,
                )
        return True

    async with WorkerSessionLocal() as session:
        async with session.begin():
            await mark_event_completed(session, event.id)
    return True


async def run_outbox_worker(
    stop_event: asyncio.Event,
    handler: EventHandler,
    poll_interval_seconds: float = 1.0,
) -> None:
    """Sequential concurrency=1 outbox polling loop until stop_event is set."""
    while not stop_event.is_set():
        try:
            processed = await process_one_event(handler)
        except Exception:
            logger.exception("Unexpected error in outbox worker loop")
            processed = False

        if processed:
            continue

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=poll_interval_seconds)
        except TimeoutError:
            continue
