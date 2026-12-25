from __future__ import annotations

from typing import Any

import aioboto3
from botocore.exceptions import ClientError

from app.config import Settings, get_settings


class R2StorageAdapter:
    """S3-compatible object storage adapter for Cloudflare R2 / local MinIO."""

    def __init__(self, settings: Settings | None = None) -> None:
        cfg = settings or get_settings()
        self._endpoint_url = cfg.r2_endpoint_url
        self._access_key_id = cfg.r2_access_key_id
        self._secret_access_key = cfg.r2_secret_access_key
        self._bucket_name = cfg.r2_bucket_name
        self._region = cfg.r2_region
        self._session = aioboto3.Session()

    def _client_kwargs(self) -> dict[str, Any]:
        return {
            "service_name": "s3",
            "endpoint_url": self._endpoint_url,
            "aws_access_key_id": self._access_key_id,
            "aws_secret_access_key": self._secret_access_key,
            "region_name": self._region,
        }

    async def ensure_bucket(self) -> None:
        """Create the configured bucket if it does not already exist (for MinIO dev)."""
        async with self._session.client(**self._client_kwargs()) as client:
            try:
                await client.head_bucket(Bucket=self._bucket_name)
            except ClientError:
                await client.create_bucket(Bucket=self._bucket_name)

    async def put_object(self, key: str, data: bytes, content_type: str) -> None:
        async with self._session.client(**self._client_kwargs()) as client:
            await client.put_object(
                Bucket=self._bucket_name,
                Key=key,
                Body=data,
                ContentType=content_type,
            )

    async def get_object(self, key: str) -> bytes:
        async with self._session.client(**self._client_kwargs()) as client:
            response = await client.get_object(Bucket=self._bucket_name, Key=key)
            body = response["Body"]
            raw: bytes = await body.read()
            return raw

    async def delete_object(self, key: str) -> None:
        async with self._session.client(**self._client_kwargs()) as client:
            await client.delete_object(Bucket=self._bucket_name, Key=key)
