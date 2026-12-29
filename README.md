# Multi-Tenant Enterprise RAG Platform

A B2B SaaS knowledge assistant where isolated organizations (**Tenants**) upload internal documents (`.pdf`, `.md`, `.txt`), manage role- and department-based document access (`acl_groups`), and query their knowledge base with streaming cited answers and live pipeline trace observability.

Built as an **Event-Driven Modular Monolith** with **Hexagonal (Ports & Adapters)** external integrations, engineered to run end-to-end on **₹0 free-tier cloud infrastructure** (~220–300 MB backend RAM).

---

## Architecture

```text
React 19 + Vite + Tailwind + TanStack Query (Vercel / Cloudflare Pages)
   │  SSE (/api/v1/retrieval/chat/stream) + REST (/auth, /documents, /analytics)
   ▼
FastAPI Modular Monolith + In-Process Async Outbox Worker (Render / Koyeb)
   ├── modules/auth        → JWT, RBAC (admin/editor/viewer), Demo Switcher (Acme vs. Nova)
   ├── modules/documents   → R2 upload, ACL editor, soft-delete + atomic outbox_events write
   ├── modules/ingestion   → SKIP LOCKED worker (concurrency=1), pymupdf, Parent-Child + SHA-256 delta sync
   ├── modules/retrieval   → Epoch cache → Query rewrite → Hybrid RRF → Cohere rerank/fallback → SSE LLM
   └── modules/analytics   → Live RLS storage quotas, cache hit rate, rerank fallback rate, latency waterfall
         │                     │                       │                       │
         ▼                     ▼                       ▼                       ▼
  Neon Postgres 17       Upstash Redis           Cloudflare R2       Google AI Studio + Cohere
  pgvector >= 0.8.2      Epoch cache (INCR)      Raw document        gemini-embedding-001 (768d L2)
  halfvec(768) + GIN     Sliding-window RL       object storage      gemini-3.5-flash-lite
  FORCE RLS + Outbox                                                 rerank-v3.5 (+ RRF fallback)
```

---

## Key Engineering Highlights

- **Strict Multi-Tenant Isolation (`FORCE RLS`):** Dedicated least-privilege `app_user` and `worker_user` roles (`NOBYPASSRLS`) with `ENABLE` + `FORCE ROW LEVEL SECURITY` on `documents`, `parent_chunks`, and `child_chunks`. Every request binds transaction-local context (`set_config('app.current_tenant_id', :tid, true)`) so pooled connections never leak tenant state.
- **Department-Level Access Control (`acl_groups`):** Pre-filtered via GIN-indexed array overlap (`is_deleted = false AND acl_groups && :user_acl_groups`) inside **both** dense and sparse CTEs, paired with `SET LOCAL hnsw.iterative_scan = relaxed_order` (`pgvector >= 0.8.2`) to preserve filtered HNSW recall.
- **Transactional Outbox & Delta Ingestion:** Document mutations and `outbox_events` rows commit in a single ACID transaction. An in-process `SELECT ... FOR UPDATE SKIP LOCKED` worker (`concurrency=1`) parses PDFs via `pymupdf`, builds Parent (~1,200 tok) + Child (~250 tok) chunks with deterministic `sha256` `chunk_id`s, upserts deltas, and prunes stale children / orphan parents.
- **Free-Tier Guardrails:**
  - `halfvec(768)` + manual L2 normalization cuts vector storage/RAM by ~50%.
  - O(1) cache invalidation via `INCR cache_ver:{tenant_id}` (zero Redis `SCAN`/`DEL`, zero idle worker polling).
  - Automatic `CohereReranker` fallback to Postgres RRF top-K on 429/timeout/missing key, surfaced transparently as `Reranker: Cohere` vs. `Reranker: Fallback (RRF)` in `PipelineInspector`.
  - No `torch`, `transformers`, or local ML weights.

---

## Retrieval Evaluation Benchmark

Measured via `backend/evals/eval_retrieval.py` against live PostgreSQL 17 (`halfvec(768)` HNSW + `tsvector` GIN + `FORCE RLS`) across **30 golden queries** (`backend/evals/golden_dataset.json`):

| Retrieval Mode | Recall@5 | MRR |
| --- | ---: | ---: |
| Vector Only (`halfvec`) | 1.0000 | 0.9667 |
| Keyword Only (`tsvector`) | 0.2667 | 0.2667 |
| Hybrid RRF (`halfvec` + `tsvector`) | 1.0000 | 0.9667 |
| Hybrid RRF + Rerank | 1.0000 | 1.0000 |

> Default run uses offline deterministic 768d embeddings/reranking for zero-cost CI reproducibility. Run with `--live` (with `GEMINI_API_KEY` + `COHERE_API_KEY` set) to benchmark live API models.

---

## Local Quickstart

### 1. Environment & Local Infrastructure
```bash
cp .env.example .env
# Fill GEMINI_API_KEY, COHERE_API_KEY, R2_* / MinIO credentials, and JWT_SECRET_KEY

docker compose up -d postgres redis
```

### 2. Backend Setup, Migrations & Server
```bash
cd backend
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt

.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --port 8000
```
- API health: `http://localhost:8000/health`
- OpenAPI docs: `http://localhost:8000/docs`
- Demo tenants (**Acme FinTech** & **Nova HealthTech**, roles `admin` / `editor` / `viewer`) auto-seed on first `/api/v1/auth/demo-tenants` or `/demo-switch` call.

### 3. Frontend Setup & Dev Server
```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```
- UI: `http://localhost:5173`

---

## Verification & Quality Gates

```bash
# Backend lint, typecheck, tests (21 tests incl. FORCE RLS isolation, L2 norm, outbox delta sync, hybrid search & SSE)
cd backend
.venv/bin/ruff check .
.venv/bin/mypy app
.venv/bin/pytest -v
.venv/bin/python evals/eval_retrieval.py

# Frontend lint, typecheck, production bundle
cd frontend
npm run lint
npx tsc --noEmit
npm run build
```

---

## ₹0 Cloud Deployment Checklist

1. **Neon Postgres (Free Tier):** Create DB (verify `pgvector >= 0.8.2`), set `MIGRATION_DATABASE_URL`, `APP_DB_PASSWORD`, `WORKER_DB_PASSWORD`, and run `alembic upgrade head`.
2. **Upstash Redis (Free Tier):** Copy `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN`.
3. **Cloudflare R2 (Free Tier):** Create bucket `rag-documents` and S3 API credentials (`R2_ENDPOINT_URL`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`).
4. **Render / Koyeb (Free Tier):** Deploy `backend/Dockerfile` with `INGESTION_CONCURRENCY=1`, `DATABASE_URL` (`app_user`), `WORKER_DATABASE_URL` (`worker_user`), `GEMINI_API_KEY`, `COHERE_API_KEY`, and `CORS_ORIGINS` set to your frontend URL.
5. **Vercel / Cloudflare Pages (Free Tier):** Deploy `frontend/` with `VITE_API_BASE_URL` pointing to your Render/Koyeb backend URL.

> **Free-Tier Data Privacy Notice:** Free-tier Google AI Studio (Gemini) API inputs may be used by Google to improve products. Do not upload confidential PII, customer records, or production secrets when running on free-tier keys.
