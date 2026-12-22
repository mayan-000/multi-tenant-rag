"""Initial schema with pgvector, least-privilege roles, and FORCE RLS.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-20 00:00:00.000000

"""
import os
from collections.abc import Sequence

from alembic import op

from app.config import get_settings

# revision identifiers, used by Alembic.
revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _sql_literal(value: str) -> str:
    """Escape a string as a safe PostgreSQL single-quoted literal."""
    return "'" + value.replace("'", "''") + "'"


def _role_ddl(role_name: str, password: str) -> str:
    escaped_pw = _sql_literal(password)
    return f"""
DO $role_ddl$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role_name}') THEN
        CREATE ROLE {role_name} LOGIN PASSWORD {escaped_pw}
            NOBYPASSRLS NOSUPERUSER NOCREATEDB NOCREATEROLE;
    ELSE
        ALTER ROLE {role_name} WITH LOGIN PASSWORD {escaped_pw}
            NOBYPASSRLS NOSUPERUSER NOCREATEDB NOCREATEROLE;
    END IF;
END
$role_ddl$;
"""


def upgrade() -> None:
    settings = get_settings()
    app_db_password = os.getenv("APP_DB_PASSWORD") or settings.app_db_password or "app_password"
    worker_db_password = os.getenv("WORKER_DB_PASSWORD") or "worker_password"

    # 1. Extensions
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")

    # 2. Enforce pgvector >= 0.8.2 for iterative HNSW scans
    op.execute(
        """
        DO $pgvector_check$
        DECLARE
            v_extversion TEXT;
            v_parts INT[];
        BEGIN
            SELECT extversion INTO v_extversion
            FROM pg_extension
            WHERE extname = 'vector';

            IF v_extversion IS NULL THEN
                RAISE EXCEPTION 'pgvector extension is not installed';
            END IF;

            v_parts := string_to_array(split_part(v_extversion, '-', 1), '.')::int[];
            IF NOT (v_parts >= ARRAY[0, 8, 2]) THEN
                RAISE EXCEPTION
                    'pgvector >= 0.8.2 is required, found %',
                    v_extversion;
            END IF;
        END
        $pgvector_check$;
        """
    )

    # 3. Least-privilege application & worker roles (NOBYPASSRLS)
    op.execute(_role_ddl("app_user", app_db_password))
    op.execute(_role_ddl("worker_user", worker_db_password))

    # 4. Core tables
    op.execute(
        """
        CREATE TABLE tenants (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            name TEXT NOT NULL,
            slug TEXT UNIQUE NOT NULL,
            max_docs INT NOT NULL DEFAULT 10,
            created_at TIMESTAMPTZ DEFAULT now()
        );
        """
    )

    op.execute(
        """
        CREATE TABLE users (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('admin', 'editor', 'viewer')),
            acl_groups TEXT[] NOT NULL DEFAULT ARRAY['general'],
            created_at TIMESTAMPTZ DEFAULT now()
        );
        """
    )

    op.execute(
        """
        CREATE TABLE documents (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            title TEXT NOT NULL,
            r2_key TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            acl_groups TEXT[] NOT NULL DEFAULT ARRAY['general'],
            status TEXT NOT NULL DEFAULT 'QUEUED',
            chunk_count INT DEFAULT 0,
            error_message TEXT,
            deleted_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ DEFAULT now()
        );
        """
    )

    op.execute(
        """
        CREATE TABLE parent_chunks (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            doc_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            section_title TEXT,
            page_number INT,
            content TEXT NOT NULL
        );
        """
    )

    op.execute(
        """
        CREATE TABLE child_chunks (
            chunk_id TEXT NOT NULL,
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            doc_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            parent_id UUID NOT NULL REFERENCES parent_chunks(id) ON DELETE CASCADE,
            acl_groups TEXT[] NOT NULL DEFAULT ARRAY['general'],
            is_deleted BOOLEAN NOT NULL DEFAULT false,
            content TEXT NOT NULL,
            search_tsv TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
            embedding halfvec(768) NOT NULL,
            model_version TEXT NOT NULL DEFAULT 'gemini-embedding-001-768d-l2',
            PRIMARY KEY (tenant_id, chunk_id)
        );
        """
    )

    op.execute(
        """
        CREATE TABLE outbox_events (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL,
            event_type TEXT NOT NULL,
            payload JSONB NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            retry_count INT NOT NULL DEFAULT 0,
            next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_error TEXT,
            created_at TIMESTAMPTZ DEFAULT now(),
            completed_at TIMESTAMPTZ
        );
        """
    )

    # 5. Indexes
    op.execute(
        """
        CREATE INDEX idx_child_hnsw
        ON child_chunks
        USING hnsw (embedding halfvec_cosine_ops)
        WITH (m = 16, ef_construction = 64);
        """
    )
    op.execute("CREATE INDEX idx_child_tsv ON child_chunks USING gin (search_tsv);")
    op.execute("CREATE INDEX idx_child_acl ON child_chunks USING gin (acl_groups);")
    op.execute(
        """
        CREATE INDEX idx_child_tenant_active
        ON child_chunks (tenant_id)
        WHERE is_deleted = false;
        """
    )
    op.execute(
        """
        CREATE INDEX idx_outbox_claimable
        ON outbox_events (next_attempt_at, created_at)
        WHERE status = 'PENDING';
        """
    )

    # 6. Enable + FORCE Row-Level Security on tenant-scoped tables
    op.execute("ALTER TABLE documents ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE documents FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY tenant_docs_policy ON documents
            USING (tenant_id = current_setting('app.current_tenant_id')::uuid)
            WITH CHECK (tenant_id = current_setting('app.current_tenant_id')::uuid);
        """
    )

    op.execute("ALTER TABLE parent_chunks ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE parent_chunks FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY tenant_parents_policy ON parent_chunks
            USING (tenant_id = current_setting('app.current_tenant_id')::uuid)
            WITH CHECK (tenant_id = current_setting('app.current_tenant_id')::uuid);
        """
    )

    op.execute("ALTER TABLE child_chunks ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE child_chunks FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY tenant_children_policy ON child_chunks
            USING (tenant_id = current_setting('app.current_tenant_id')::uuid)
            WITH CHECK (tenant_id = current_setting('app.current_tenant_id')::uuid);
        """
    )

    # 7. Least-privilege table grants
    op.execute("GRANT USAGE ON SCHEMA public TO app_user, worker_user;")
    op.execute(
        """
        GRANT SELECT, INSERT, UPDATE, DELETE
        ON tenants, users, documents, parent_chunks, child_chunks, outbox_events
        TO app_user, worker_user;
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_children_policy ON child_chunks;")
    op.execute("DROP POLICY IF EXISTS tenant_parents_policy ON parent_chunks;")
    op.execute("DROP POLICY IF EXISTS tenant_docs_policy ON documents;")

    op.execute("DROP TABLE IF EXISTS outbox_events;")
    op.execute("DROP TABLE IF EXISTS child_chunks;")
    op.execute("DROP TABLE IF EXISTS parent_chunks;")
    op.execute("DROP TABLE IF EXISTS documents;")
    op.execute("DROP TABLE IF EXISTS users;")
    op.execute("DROP TABLE IF EXISTS tenants;")
