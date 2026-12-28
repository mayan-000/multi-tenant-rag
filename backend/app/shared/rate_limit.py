from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request, status

from app.adapters.upstash_adapter import RedisCacheAdapter
from app.shared.security import decode_access_token


def _resolve_rate_limit_key(request: Request, scope: str) -> str:
    """Resolve sliding-window key per tenant (JWT) or fallback to client IP."""
    auth_header = request.headers.get("authorization")
    if auth_header:
        parts = auth_header.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            try:
                ctx = decode_access_token(parts[1].strip())
                return f"rl:tenant:{ctx.tenant_id}:{scope}"
            except HTTPException:
                pass

    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        client_ip = forwarded.split(",")[0].strip()
    elif request.client is not None:
        client_ip = request.client.host
    else:
        client_ip = "unknown"
    return f"rl:ip:{client_ip}:{scope}"


def rate_limit(
    scope: str,
    max_requests: int = 30,
    window_seconds: int = 60,
    backend: RedisCacheAdapter | None = None,
) -> Callable[[Request], Awaitable[None]]:
    """FastAPI dependency factory enforcing a Redis sliding-window rate limit."""

    async def _dependency(request: Request) -> None:
        limiter = backend if backend is not None else RedisCacheAdapter()
        key = _resolve_rate_limit_key(request, scope)
        allowed, retry_after = await limiter.check_sliding_window(
            key=key,
            max_requests=max_requests,
            window_seconds=window_seconds,
        )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please retry later.",
                headers={"Retry-After": str(retry_after)},
            )

    return _dependency
