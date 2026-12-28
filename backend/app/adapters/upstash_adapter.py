from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

import redis.asyncio as aioredis
from upstash_redis.asyncio import Redis as UpstashAsyncRedis

from app.config import Settings, get_settings

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_query(query: str) -> str:
    """Normalize query text for deterministic cache keys."""
    return _WHITESPACE_RE.sub(" ", query.strip().lower())


def build_cache_key(
    tenant_id: UUID,
    epoch: int,
    acl_groups: Sequence[str],
    query: str,
) -> str:
    """Build a tenant-, epoch-, and ACL-isolated cache key."""
    acl_canonical = ",".join(sorted(set(acl_groups)))
    acl_hash = hashlib.sha256(acl_canonical.encode("utf-8")).hexdigest()[:16]
    query_hash = hashlib.sha256(normalize_query(query).encode("utf-8")).hexdigest()[:32]
    return f"cache:{tenant_id}:{epoch}:{acl_hash}:{query_hash}"


class RedisCacheAdapter:
    """CachePort + sliding-window rate-limit adapter for Upstash REST or local Redis.

    Degrades gracefully when Redis is unavailable so query paths never fail closed.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        client: Any | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self._upstash_url = cfg.upstash_redis_rest_url
        self._upstash_token = cfg.upstash_redis_rest_token
        self._redis_url = cfg.redis_url
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            if self._upstash_url and self._upstash_token:
                self._client = UpstashAsyncRedis(
                    url=self._upstash_url,
                    token=self._upstash_token,
                )
            else:
                self._client = aioredis.from_url(
                    self._redis_url,
                    decode_responses=True,
                    socket_connect_timeout=1.0,
                    socket_timeout=1.0,
                )
        return self._client

    @staticmethod
    def _epoch_key(tenant_id: UUID) -> str:
        return f"cache_ver:{tenant_id}"

    async def get_epoch(self, tenant_id: UUID) -> int:
        try:
            raw = await self._get_client().get(self._epoch_key(tenant_id))
            if raw is None:
                return 0
            return int(raw)
        except Exception:
            return 0

    async def bump_epoch(self, tenant_id: UUID) -> int:
        """O(1) tenant cache invalidation via INCR (never SCAN/DEL)."""
        try:
            value = await self._get_client().incr(self._epoch_key(tenant_id))
            return int(value)
        except Exception:
            return 0

    async def get(self, key: str) -> str | None:
        try:
            raw = await self._get_client().get(key)
            if raw is None:
                return None
            return str(raw)
        except Exception:
            return None

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        try:
            await self._get_client().set(key, value, ex=ttl_seconds)
        except Exception:
            return None

    async def check_sliding_window(
        self,
        key: str,
        max_requests: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        """Sliding-window rate limiter using ZREMRANGEBYSCORE, ZADD, ZCARD, EXPIRE.

        Returns (allowed, retry_after_seconds). Fails open if Redis is unreachable.
        """
        now_ms = int(time.time() * 1000)
        window_ms = window_seconds * 1000
        cutoff_ms = now_ms - window_ms
        member = f"{now_ms}:{uuid4().hex[:8]}"

        try:
            client = self._get_client()
            await client.zremrangebyscore(key, "-inf", cutoff_ms)
            await client.zadd(key, {member: float(now_ms)})
            count = int(await client.zcard(key))
            await client.expire(key, window_seconds + 1)
            if count > max_requests:
                return False, max(1, window_seconds)
            return True, 0
        except Exception:
            return True, 0
