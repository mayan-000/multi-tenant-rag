from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from uuid import UUID, uuid4

import httpx
from sqlalchemy import text

from app.adapters.gemini_adapter import normalize_l2
from app.adapters.ports import CachePort, EmbedderPort, StoragePort
from app.main import app
from app.modules.auth.models import Tenant, User
from app.modules.documents.service import get_storage_port
from app.modules.ingestion.consumer import IngestionConsumer
from app.shared.database import AppSessionLocal, WorkerSessionLocal, tenant_session
from app.shared.outbox import (
    DOCUMENT_UPLOADED,
    OutboxEvent,
    claim_next_event,
    enqueue_outbox_event,
)
from app.shared.security import TenantContext, create_access_token, hash_password
from app.worker import process_one_event


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    async def put_object(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = data

    async def get_object(self, key: str) -> bytes:
        return self.objects[key]

    async def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)


class FakeEmbedder:
    def _vec_for_text(self, text_value: str) -> list[float]:
        digest = hashlib.sha256(text_value.encode("utf-8")).digest()
        raw = [float(digest[i % len(digest)] + 1) for i in range(768)]
        return normalize_l2(raw)

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec_for_text(t) for t in texts]

    async def embed_query(self, text_value: str) -> list[float]:
        return self._vec_for_text(text_value)


class FakeCache:
    def __init__(self) -> None:
        self.epochs: dict[UUID, int] = {}
        self.store: dict[str, str] = {}

    async def get_epoch(self, tenant_id: UUID) -> int:
        return self.epochs.get(tenant_id, 0)

    async def bump_epoch(self, tenant_id: UUID) -> int:
        new_val = self.epochs.get(tenant_id, 0) + 1
        self.epochs[tenant_id] = new_val
        return new_val

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self.store[key] = value


async def _create_admin_headers(tenant_id: UUID) -> dict[str, str]:
    async with AppSessionLocal() as session:
        user = User(
            tenant_id=tenant_id,
            email=f"admin-{uuid4().hex[:8]}@example.com",
            password_hash=hash_password("secret-pass-123"),
            role="admin",
            acl_groups=["general", "finance"],
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)

    token = create_access_token(
        TenantContext(
            user_id=user.id,
            tenant_id=tenant_id,
            role="admin",
            acl_groups=list(user.acl_groups),
        )
    )
    return {"Authorization": f"Bearer {token}"}


async def test_document_upload_delta_sync_acl_and_delete(
    client: httpx.AsyncClient,
    create_test_tenant: Callable[[str | None], Awaitable[Tenant]],
) -> None:
    tenant = await create_test_tenant("Delta Sync")
    headers = await _create_admin_headers(tenant.id)

    storage = FakeStorage()
    embedder = FakeEmbedder()
    cache = FakeCache()
    assert isinstance(storage, StoragePort)
    assert isinstance(embedder, EmbedderPort)
    assert isinstance(cache, CachePort)

    consumer = IngestionConsumer(storage=storage, embedder=embedder, cache=cache)
    app.dependency_overrides[get_storage_port] = lambda: storage

    try:
        # 1. Upload v1 Markdown with 3 distinct sections
        v1_md = (
            b"# Overview\nCompany handbook introduction and mission statement.\n\n"
            b"# Security Policy\nAll employees must enable hardware MFA.\n\n"
            b"# Legacy Travel Policy\nPaper receipts must be mailed to headquarters.\n"
        )

        resp = await client.post(
            "/api/v1/documents",
            headers=headers,
            files={"file": ("handbook.md", v1_md, "text/markdown")},
            data={"title": "Employee Handbook", "acl_groups": "general,finance"},
        )
        assert resp.status_code == 201, resp.text
        doc_data = resp.json()
        doc_id = UUID(doc_data["id"])
        assert doc_data["status"] == "QUEUED"
        assert doc_data["acl_groups"] == ["general", "finance"]

        processed = await process_one_event(consumer.handle_event)
        assert processed is True
        assert await cache.get_epoch(tenant.id) == 1

        get_resp = await client.get(f"/api/v1/documents/{doc_id}", headers=headers)
        assert get_resp.status_code == 200
        assert get_resp.json()["status"] == "READY"
        assert get_resp.json()["chunk_count"] == 3

        async with tenant_session(tenant.id) as scoped:
            v1_child_ids = set(
                (
                    await scoped.execute(
                        text("SELECT chunk_id FROM child_chunks WHERE doc_id = :doc_id"),
                        {"doc_id": doc_id},
                    )
                )
                .scalars()
                .all()
            )
            v1_parent_count = int(
                (
                    await scoped.execute(
                        text("SELECT count(*) FROM parent_chunks WHERE doc_id = :doc_id"),
                        {"doc_id": doc_id},
                    )
                ).scalar_one()
            )
        assert len(v1_child_ids) == 3
        assert v1_parent_count == 3

        # 2. Re-upload v2 with only 2 sections (1 unchanged, 1 modified, 1 removed)
        v2_md = (
            b"# Overview\nCompany handbook introduction and mission statement.\n\n"
            b"# Security Policy\nPasskeys are now required in addition to hardware MFA.\n"
        )

        put_resp = await client.put(
            f"/api/v1/documents/{doc_id}",
            headers=headers,
            files={"file": ("handbook_v2.md", v2_md, "text/markdown")},
        )
        assert put_resp.status_code == 200, put_resp.text
        assert put_resp.json()["status"] == "QUEUED"

        processed = await process_one_event(consumer.handle_event)
        assert processed is True
        assert await cache.get_epoch(tenant.id) == 2

        async with tenant_session(tenant.id) as scoped:
            v2_child_ids = set(
                (
                    await scoped.execute(
                        text("SELECT chunk_id FROM child_chunks WHERE doc_id = :doc_id"),
                        {"doc_id": doc_id},
                    )
                )
                .scalars()
                .all()
            )
            v2_parent_count = int(
                (
                    await scoped.execute(
                        text("SELECT count(*) FROM parent_chunks WHERE doc_id = :doc_id"),
                        {"doc_id": doc_id},
                    )
                ).scalar_one()
            )

        # Delta sync: 2 active children, 2 active parents; stale child & orphan parent deleted
        assert len(v2_child_ids) == 2
        assert v2_parent_count == 2
        assert len(v1_child_ids & v2_child_ids) == 1  # Overview chunk preserved deterministically
        assert len(v1_child_ids - v2_child_ids) == 2  # Old Security + removed Legacy deleted

        # 3. PATCH ACL -> DOCUMENT_ACL_CHANGED
        acl_resp = await client.patch(
            f"/api/v1/documents/{doc_id}/acl",
            headers=headers,
            json={"acl_groups": ["executive", "legal"]},
        )
        assert acl_resp.status_code == 200, acl_resp.text

        processed = await process_one_event(consumer.handle_event)
        assert processed is True
        assert await cache.get_epoch(tenant.id) == 3

        async with tenant_session(tenant.id) as scoped:
            acl_rows = (
                await scoped.execute(
                    text("SELECT acl_groups FROM child_chunks WHERE doc_id = :doc_id"),
                    {"doc_id": doc_id},
                )
            ).scalars().all()
        assert len(acl_rows) == 2
        assert all(row == ["executive", "legal"] for row in acl_rows)

        # 4. DELETE document -> DOCUMENT_DELETED
        del_resp = await client.delete(f"/api/v1/documents/{doc_id}", headers=headers)
        assert del_resp.status_code == 200, del_resp.text

        processed = await process_one_event(consumer.handle_event)
        assert processed is True
        assert await cache.get_epoch(tenant.id) == 4

        async with tenant_session(tenant.id) as scoped:
            deleted_flags = (
                await scoped.execute(
                    text("SELECT is_deleted FROM child_chunks WHERE doc_id = :doc_id"),
                    {"doc_id": doc_id},
                )
            ).scalars().all()
        assert len(deleted_flags) == 2
        assert all(flag is True for flag in deleted_flags)

        # Soft-deleted doc no longer returned by GET
        missing_resp = await client.get(f"/api/v1/documents/{doc_id}", headers=headers)
        assert missing_resp.status_code == 404
    finally:
        app.dependency_overrides.pop(get_storage_port, None)


async def test_outbox_retry_exponential_backoff_and_dead_letter(
    create_test_tenant: Callable[[str | None], Awaitable[Tenant]],
) -> None:
    tenant = await create_test_tenant("Retry DLQ")

    async with WorkerSessionLocal() as session:
        async with session.begin():
            event_id = await enqueue_outbox_event(
                session,
                tenant.id,
                DOCUMENT_UPLOADED,
                {"doc_id": str(uuid4())},
            )

    async def _failing_handler(_event: OutboxEvent) -> None:
        raise RuntimeError("transient upstream failure")

    # Attempt 1 -> retry_count=1, status=PENDING, next_attempt_at pushed into future
    assert await process_one_event(_failing_handler, max_retries=2, base_backoff_seconds=5) is True

    async with WorkerSessionLocal() as session:
        row = (
            await session.execute(
                text(
                    """
                    SELECT status, retry_count, last_error, next_attempt_at > now() AS in_future
                    FROM outbox_events
                    WHERE id = :event_id
                    """
                ),
                {"event_id": event_id},
            )
        ).mappings().one()
    assert row["status"] == "PENDING"
    assert row["retry_count"] == 1
    assert "transient upstream failure" in row["last_error"]
    assert row["in_future"] is True

    # Because next_attempt_at is in the future, immediate claim returns False
    assert await process_one_event(_failing_handler, max_retries=2, base_backoff_seconds=5) is False

    # Fast-forward next_attempt_at so attempt 2 runs immediately -> dead-letter FAILED
    async with WorkerSessionLocal() as session:
        async with session.begin():
            await session.execute(
                text("UPDATE outbox_events SET next_attempt_at = now() WHERE id = :event_id"),
                {"event_id": event_id},
            )

    assert await process_one_event(_failing_handler, max_retries=2, base_backoff_seconds=5) is True

    async with WorkerSessionLocal() as session:
        row = (
            await session.execute(
                text(
                    """
                    SELECT status, retry_count, last_error
                    FROM outbox_events
                    WHERE id = :event_id
                    """
                ),
                {"event_id": event_id},
            )
        ).mappings().one()
    assert row["status"] == "FAILED"
    assert row["retry_count"] == 2
    assert "transient upstream failure" in row["last_error"]


async def test_outbox_skip_locked_non_blocking(
    create_test_tenant: Callable[[str | None], Awaitable[Tenant]],
) -> None:
    tenant = await create_test_tenant("Skip Locked")

    async with WorkerSessionLocal() as session:
        async with session.begin():
            event_id_1 = await enqueue_outbox_event(
                session,
                tenant.id,
                DOCUMENT_UPLOADED,
                {"doc_id": str(uuid4()), "seq": 1},
            )
            event_id_2 = await enqueue_outbox_event(
                session,
                tenant.id,
                DOCUMENT_UPLOADED,
                {"doc_id": str(uuid4()), "seq": 2},
            )

    # Transaction 1 holds a FOR UPDATE SKIP LOCKED claim on event 1 without committing yet.
    async with WorkerSessionLocal() as tx1:
        async with tx1.begin():
            claimed_1 = await claim_next_event(tx1)
            assert claimed_1 is not None
            assert claimed_1.id == event_id_1

            # Transaction 2 must skip locked event 1 without blocking and claim event 2.
            async with WorkerSessionLocal() as tx2:
                async with tx2.begin():
                    claimed_2 = await claim_next_event(tx2)
                    assert claimed_2 is not None
                    assert claimed_2.id == event_id_2

                    # A third concurrent claim sees no remaining unlocked PENDING rows -> None.
                    async with WorkerSessionLocal() as tx3:
                        async with tx3.begin():
                            claimed_3 = await claim_next_event(tx3)
                            assert claimed_3 is None
