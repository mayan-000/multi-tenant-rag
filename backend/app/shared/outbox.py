from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

DOCUMENT_UPLOADED = "DOCUMENT_UPLOADED"
DOCUMENT_UPDATED = "DOCUMENT_UPDATED"
DOCUMENT_ACL_CHANGED = "DOCUMENT_ACL_CHANGED"
DOCUMENT_DELETED = "DOCUMENT_DELETED"


class OutboxEvent(BaseModel):
    id: UUID
    tenant_id: UUID
    event_type: str
    payload: dict[str, Any]
    status: str
    retry_count: int
    next_attempt_at: datetime
    last_error: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


async def enqueue_outbox_event(
    session: AsyncSession,
    tenant_id: UUID,
    event_type: str,
    payload: dict[str, Any],
) -> UUID:
    """Insert an outbox event inside the caller's active DB transaction."""
    result = await session.execute(
        text(
            """
            INSERT INTO outbox_events (tenant_id, event_type, payload)
            VALUES (:tenant_id, :event_type, CAST(:payload AS jsonb))
            RETURNING id
            """
        ),
        {
            "tenant_id": tenant_id,
            "event_type": event_type,
            "payload": json.dumps(payload),
        },
    )
    event_id: UUID = result.scalar_one()
    return event_id


async def claim_next_event(session: AsyncSession) -> OutboxEvent | None:
    """Atomically claim the next due PENDING event using FOR UPDATE SKIP LOCKED."""
    row = (
        await session.execute(
            text(
                """
                SELECT
                    id,
                    tenant_id,
                    event_type,
                    payload,
                    status,
                    retry_count,
                    next_attempt_at,
                    last_error,
                    created_at,
                    completed_at
                FROM outbox_events
                WHERE status = 'PENDING'
                  AND next_attempt_at <= now()
                ORDER BY next_attempt_at ASC, created_at ASC
                FOR UPDATE SKIP LOCKED
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    if row is None:
        return None

    await session.execute(
        text(
            """
            UPDATE outbox_events
            SET status = 'PROCESSING'
            WHERE id = :event_id
            """
        ),
        {"event_id": row["id"]},
    )

    payload_val = row["payload"]
    if isinstance(payload_val, str):
        payload_dict: dict[str, Any] = json.loads(payload_val)
    else:
        payload_dict = dict(payload_val)

    return OutboxEvent(
        id=row["id"],
        tenant_id=row["tenant_id"],
        event_type=row["event_type"],
        payload=payload_dict,
        status="PROCESSING",
        retry_count=row["retry_count"],
        next_attempt_at=row["next_attempt_at"],
        last_error=row["last_error"],
        created_at=row["created_at"],
        completed_at=row["completed_at"],
    )


async def mark_event_completed(session: AsyncSession, event_id: UUID) -> None:
    """Mark an outbox event COMPLETED and clear any previous error."""
    await session.execute(
        text(
            """
            UPDATE outbox_events
            SET status = 'COMPLETED',
                completed_at = now(),
                last_error = NULL
            WHERE id = :event_id
            """
        ),
        {"event_id": event_id},
    )


async def mark_event_retry_or_failed(
    session: AsyncSession,
    event_id: UUID,
    error: str,
    max_retries: int = 5,
    base_backoff_seconds: int = 5,
) -> str:
    """Increment retry_count and either schedule exponential backoff or dead-letter."""
    row = (
        await session.execute(
            text(
                """
                SELECT retry_count
                FROM outbox_events
                WHERE id = :event_id
                FOR UPDATE
                """
            ),
            {"event_id": event_id},
        )
    ).mappings().first()

    if row is None:
        raise ValueError(f"Outbox event {event_id} not found")

    new_retry_count = int(row["retry_count"]) + 1
    truncated_error = error[:4000]

    if new_retry_count >= max_retries:
        await session.execute(
            text(
                """
                UPDATE outbox_events
                SET status = 'FAILED',
                    retry_count = :retry_count,
                    last_error = :last_error
                WHERE id = :event_id
                """
            ),
            {
                "event_id": event_id,
                "retry_count": new_retry_count,
                "last_error": truncated_error,
            },
        )
        return "FAILED"

    backoff_seconds = base_backoff_seconds * (2 ** (new_retry_count - 1))
    await session.execute(
        text(
            """
            UPDATE outbox_events
            SET status = 'PENDING',
                retry_count = :retry_count,
                next_attempt_at = now() + make_interval(secs => :backoff_seconds),
                last_error = :last_error
            WHERE id = :event_id
            """
        ),
        {
            "event_id": event_id,
            "retry_count": new_retry_count,
            "backoff_seconds": float(backoff_seconds),
            "last_error": truncated_error,
        },
    )
    return "PENDING"
