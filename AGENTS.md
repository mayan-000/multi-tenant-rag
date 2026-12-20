# Agent Instructions — Multi-Tenant Enterprise RAG Platform (v3.1)

## 1. Role & Scope
- Solve the assigned task inside the current repository with minimal, surgical diffs.
- Do not refactor unrelated modules, rename public APIs, or edit Alembic migration history / generated files unless explicitly requested.
- If requirements are ambiguous or conflict with existing tests, stop and list the exact questions before editing.

## 2. Repo Map & Commands
- Layout: `backend/` (Python 3.12, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy async, Alembic, `pymupdf`), `frontend/` (React 19, TypeScript, Vite, Tailwind CSS, TanStack Query), `docker-compose.yml` (Postgres 17 + `pgvector`, Redis, MinIO).
- Local infra: `docker compose up -d`
- Backend install: `cd backend && pip install -r requirements.txt` (or `uv sync` if using `uv`)
- Backend lint / typecheck: `cd backend && ruff check . && mypy app`
- Backend test (targeted): `cd backend && pytest tests/test_tenant_isolation.py -q`
- Backend test (full): `cd backend && pytest -q`
- Backend migrations: `cd backend && alembic upgrade head`
- Retrieval evals: `cd backend && python evals/eval_retrieval.py`
- Frontend install: `cd frontend && npm install`
- Frontend lint / typecheck / build: `cd frontend && npm run lint && npx tsc --noEmit && npm run build`

## 3. Architectural Invariants (Do Not Violate)
- **Modular Monolith Boundaries:** Modules in `backend/app/modules/` (`auth`, `documents`, `ingestion`, `retrieval`, `analytics`) must not import another module's internal ORM models or write SQL against another module's tables. Communicate via read interfaces or `outbox_events`.
- **Hexagonal Ports & Adapters:** Third-party SDKs (Google GenAI, Cohere, Cloudflare R2/S3, Upstash Redis) live strictly inside `backend/app/adapters/` and implement `Protocol` classes from `adapters/ports.py`. Domain modules depend only on ports.
- **Tenant Isolation (RLS):** All app-facing DB queries must run via `app_engine` (`app_user`, `NOBYPASSRLS`) inside a transaction executing `SET LOCAL app.current_tenant_id = :tid`. Keep `ENABLE` + `FORCE ROW LEVEL SECURITY` on `documents`, `parent_chunks`, and `child_chunks`.
- **Filtered Hybrid Search:** In `modules/retrieval/hybrid_search.py`, set `SET LOCAL hnsw.iterative_scan = relaxed_order;` before vector search, and apply `is_deleted = false AND acl_groups && :user_acl_groups` to both dense (`halfvec(768)`) and sparse (`tsvector`) CTEs.
- **Embeddings & LLM Models:** Default LLM is `gemini-3.5-flash-lite` (do not revert to deprecated `gemini-2.5-flash`). For `gemini-embedding-001` at `output_dimensionality=768`, L2-normalize both document and query vectors before storage/querying, and pass `RETRIEVAL_DOCUMENT` / `RETRIEVAL_QUERY` task types.
- **Free-Tier Guardrails:**
  - Do not add `torch`, `transformers`, or local ML weights (container RAM budget is 512 MB; ingestion concurrency stays at `1`).
  - Use PostgreSQL `outbox_events` (`SELECT ... FOR UPDATE SKIP LOCKED`) for async job queueing—do not introduce idle Redis polling workers (e.g., `arq`) that burn Upstash's monthly command cap.
  - Use `INCR cache_ver:{tenant_id}` for O(1) cache invalidation; avoid Redis `SCAN`/`DEL` prefix wipes.
  - Keep `cohere_adapter.py` fallback to RRF order intact and preserve the `rerank_status` flag (`cohere` | `fallback_rrf`).
- **Delta Sync Hygiene:** When re-ingesting a document (`DOCUMENT_UPDATED`), upsert changed chunks via deterministic `sha256` `chunk_id` and delete stale `child_chunks` / orphan `parent_chunks`.

## 4. Execution Loop (Plan -> Edit -> Verify)
1. Search first (`rg`/read) to locate owning files and existing patterns; avoid guessing paths.
2. For multi-file changes, draft a short checklist (files, RLS/ACL edge cases, rollback) before modifying code.
3. Apply edits in small batches; run the targeted test/typecheck command after each meaningful change.
4. Cap retries at 3 on the same error—summarize the hypothesis, inspect logs, and change approach instead of looping.

## 5. Guardrails & Safety
- Never commit secrets, `.env` values, real PII/internal docs (free-tier Gemini inputs may be used for model improvement), or destructive git/DB commands (`reset --hard`, `DROP TABLE`, weakening RLS) without explicit approval.
- Keep new dependencies justified; prefer standard library or already-installed packages.
- Clean up temporary scratch files and stale notes before finishing.

## 6. Output Contract
- Keep responses terse: list changed files, key behavior changes, and exact verification commands run.
- Flag any skipped checks or residual risks explicitly.
