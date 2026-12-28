from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.adapters.gemini_adapter import GeminiEmbedder
from app.adapters.r2_adapter import R2StorageAdapter
from app.adapters.upstash_adapter import RedisCacheAdapter
from app.config import get_settings
from app.modules.analytics.router import router as analytics_router
from app.modules.auth.router import router as auth_router
from app.modules.documents.router import router as documents_router
from app.modules.ingestion.consumer import IngestionConsumer
from app.modules.retrieval.router import router as retrieval_router
from app.worker import run_outbox_worker


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    stop_event = asyncio.Event()
    worker_task: asyncio.Task[None] | None = None

    if settings.enable_background_worker:
        consumer = IngestionConsumer(
            storage=R2StorageAdapter(settings),
            embedder=GeminiEmbedder(settings),
            cache=RedisCacheAdapter(settings),
        )
        worker_task = asyncio.create_task(
            run_outbox_worker(
                stop_event=stop_event,
                handler=consumer.handle_event,
                poll_interval_seconds=settings.worker_poll_interval_seconds,
            )
        )

    try:
        yield
    finally:
        if worker_task is not None:
            stop_event.set()
            worker_task.cancel()
            with suppress(asyncio.CancelledError):
                await worker_task


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Multi-Tenant Enterprise RAG Platform",
        version="0.1.0",
        lifespan=_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth_router)
    app.include_router(documents_router)
    app.include_router(retrieval_router)
    app.include_router(analytics_router)

    @app.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
