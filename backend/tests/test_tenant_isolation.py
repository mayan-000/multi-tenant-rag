from __future__ import annotations

from collections.abc import Awaitable, Callable
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.modules.auth.models import Tenant
from app.shared.database import AppSessionLocal, app_engine, tenant_session


def _dummy_halfvec_768() -> str:
    return "[" + ",".join(["0.01"] * 768) + "]"


async def test_rls_and_role_catalog_invariants() -> None:
    """Verify app_user is NOBYPASSRLS and all tenant tables have ENABLE + FORCE RLS."""
    async with AppSessionLocal() as session:
        rolbypassrls = await session.scalar(
            text("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'app_user'")
        )
        assert rolbypassrls is False

        rows = (
            await session.execute(
                text(
                    """
                    SELECT relname, relrowsecurity, relforcerowsecurity
                    FROM pg_class
                    WHERE relname IN ('documents', 'parent_chunks', 'child_chunks')
                    """
                )
            )
        ).all()

    rls_map = {row[0]: (bool(row[1]), bool(row[2])) for row in rows}
    assert rls_map == {
        "documents": (True, True),
        "parent_chunks": (True, True),
        "child_chunks": (True, True),
    }


async def test_cross_tenant_isolation_select_update_delete_insert(
    create_test_tenant: Callable[[str | None], Awaitable[Tenant]],
) -> None:
    """Prove Tenant B cannot read, modify, delete, or spoof inserts into Tenant A's data."""
    tenant_a = await create_test_tenant("Tenant A")
    tenant_b = await create_test_tenant("Tenant B")

    doc_id = uuid4()
    parent_id = uuid4()
    chunk_id = f"chunk-{uuid4().hex[:12]}"

    # Seed Tenant A rows via app_user + tenant_session(tenant_a.id)
    async with tenant_session(tenant_a.id) as session_a:
        await session_a.execute(
            text(
                """
                INSERT INTO documents (id, tenant_id, title, r2_key, file_hash, status)
                VALUES (:id, :tid, :title, :r2_key, :file_hash, 'READY')
                """
            ),
            {
                "id": doc_id,
                "tid": tenant_a.id,
                "title": "Tenant A Confidential Policy",
                "r2_key": f"tenants/{tenant_a.id}/doc.pdf",
                "file_hash": "abc123",
            },
        )
        await session_a.execute(
            text(
                """
                INSERT INTO parent_chunks (
                    id, tenant_id, doc_id, section_title, page_number, content
                )
                VALUES (:id, :tid, :doc_id, 'Section 1', 1, 'Top secret parent chunk')
                """
            ),
            {"id": parent_id, "tid": tenant_a.id, "doc_id": doc_id},
        )
        await session_a.execute(
            text(
                """
                INSERT INTO child_chunks (
                    chunk_id, tenant_id, doc_id, parent_id, content, embedding
                )
                VALUES (
                    :chunk_id, :tid, :doc_id, :parent_id,
                    'Top secret child chunk', CAST(:emb AS halfvec(768))
                )
                """
            ),
            {
                "chunk_id": chunk_id,
                "tid": tenant_a.id,
                "doc_id": doc_id,
                "parent_id": parent_id,
                "emb": _dummy_halfvec_768(),
            },
        )

    # Tenant A sees its own rows
    async with tenant_session(tenant_a.id) as session_a:
        assert await session_a.scalar(text("SELECT COUNT(*) FROM documents")) == 1
        assert await session_a.scalar(text("SELECT COUNT(*) FROM parent_chunks")) == 1
        assert await session_a.scalar(text("SELECT COUNT(*) FROM child_chunks")) == 1

    # Tenant B sees 0 rows across all three RLS-protected tables
    async with tenant_session(tenant_b.id) as session_b:
        assert await session_b.scalar(text("SELECT COUNT(*) FROM documents")) == 0
        assert await session_b.scalar(text("SELECT COUNT(*) FROM parent_chunks")) == 0
        assert await session_b.scalar(text("SELECT COUNT(*) FROM child_chunks")) == 0

        # Tenant B cannot UPDATE Tenant A's document
        upd = await session_b.execute(
            text("UPDATE documents SET title = 'Hacked' WHERE id = :id"),
            {"id": doc_id},
        )
        assert upd.rowcount == 0

        # Tenant B cannot DELETE Tenant A's document
        deleted = await session_b.execute(
            text("DELETE FROM documents WHERE id = :id"),
            {"id": doc_id},
        )
        assert deleted.rowcount == 0

    # Tenant B cannot INSERT a row spoofing tenant_id = tenant_a.id (WITH CHECK rejects)
    with pytest.raises(DBAPIError):
        async with tenant_session(tenant_b.id) as session_b:
            await session_b.execute(
                text(
                    """
                    INSERT INTO documents (id, tenant_id, title, r2_key, file_hash)
                    VALUES (:id, :spoof_tid, 'Spoofed', 'r2/spoof', 'deadbeef')
                    """
                ),
                {"id": uuid4(), "spoof_tid": tenant_a.id},
            )

    # Confirm Tenant A's document is completely intact
    async with tenant_session(tenant_a.id) as session_a:
        title = await session_a.scalar(
            text("SELECT title FROM documents WHERE id = :id"),
            {"id": doc_id},
        )
        assert title == "Tenant A Confidential Policy"


async def test_query_without_tenant_context_fails_closed(
    create_test_tenant: Callable[[str | None], Awaitable[Tenant]],
) -> None:
    """Querying RLS tables without app.current_tenant_id must fail closed with no data leak."""
    tenant_a = await create_test_tenant("Unscoped Check")
    async with tenant_session(tenant_a.id) as session_a:
        await session_a.execute(
            text(
                """
                INSERT INTO documents (id, tenant_id, title, r2_key, file_hash)
                VALUES (:id, :tid, 'Private Doc', 'r2/private', 'hash1')
                """
            ),
            {"id": uuid4(), "tid": tenant_a.id},
        )

    with pytest.raises(DBAPIError):
        async with AppSessionLocal() as unscoped:
            await unscoped.execute(text("SELECT id FROM documents"))


async def test_set_local_does_not_leak_across_transactions_on_same_connection(
    create_test_tenant: Callable[[str | None], Awaitable[Tenant]],
) -> None:
    """Verify transaction-local set_config resets when the transaction ends on a pooled conn."""
    tenant_a = await create_test_tenant("Pool Leak Check")
    async with tenant_session(tenant_a.id) as session_a:
        await session_a.execute(
            text(
                """
                INSERT INTO documents (id, tenant_id, title, r2_key, file_hash)
                VALUES (:id, :tid, 'Scoped Doc', 'r2/scoped', 'hash2')
                """
            ),
            {"id": uuid4(), "tid": tenant_a.id},
        )

    async with app_engine.connect() as conn:
        # Transaction 1: bind tenant_a locally
        async with conn.begin():
            await conn.execute(
                text("SELECT set_config('app.current_tenant_id', :tid, true)"),
                {"tid": str(tenant_a.id)},
            )
            count = await conn.scalar(text("SELECT COUNT(*) FROM documents"))
            assert count == 1

        # Transaction 2 on the exact same physical connection: tenant context must be cleared
        async with conn.begin():
            leaked = await conn.scalar(
                text("SELECT current_setting('app.current_tenant_id', true)")
            )
            assert leaked in (None, "")

        with pytest.raises(DBAPIError):
            async with conn.begin():
                await conn.execute(text("SELECT COUNT(*) FROM documents"))
