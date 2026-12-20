"""Async PostgreSQL outbox worker using `SELECT ... FOR UPDATE SKIP LOCKED`.

Runs with `INGESTION_CONCURRENCY=1` to stay within the 512 MB free-tier container
memory budget and avoid idle Redis polling against Upstash command quotas.
"""
