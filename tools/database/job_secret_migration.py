"""Version 008 only. Move legacy signing keys before validating the payload guard."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from redis.asyncio import Redis
from redis.exceptions import RedisError

from tools.database.keys import SecretUnavailable, encrypt_secret, settings

if TYPE_CHECKING:
    from tools.database.migrations import DatabaseConnection


class LegacySecretError(RuntimeError):
    """A safe migration diagnostic without a secret, Redis URL or job document."""


_CANDIDATES = """
    SELECT id, tenant_id, callback_url, status,
           payload_json ? 'callback_secret' AS in_payload,
           jsonb_typeof(payload_json -> 'callback_secret') AS secret_type,
           payload_json ->> 'callback_secret' AS body_secret
    FROM jobs
    WHERE payload_json ? 'callback_secret' OR (
        NULLIF(btrim(callback_url), '') IS NOT NULL AND (
            status IN ('queued', 'failed')
            OR (status = 'completed' AND
                result_json #>> '{_delivery,callback_delivered}' IS DISTINCT FROM 'true')
        )
    )
    ORDER BY id
"""


def _legacy_client() -> Redis:
    url = os.environ.get("VALKEY_URL") or os.environ.get("REDIS_URL")
    if not url:
        raise LegacySecretError(
            "Set VALKEY_URL to the legacy job store for migration 008"
        )
    return Redis.from_url(
        url, decode_responses=True, socket_connect_timeout=5, socket_timeout=5
    )


async def import_legacy_secrets(
    conn: DatabaseConnection, legacy_redis: Redis | None
) -> None:
    """Caller owns the PostgreSQL transaction. Never mutate Redis during a migration."""
    client = legacy_redis
    try:
        async for row in conn.cursor(_CANDIDATES, prefetch=100):
            if not (row["callback_url"] or "").strip():
                raise LegacySecretError("Legacy callback destination is missing")
            if row["in_payload"] and row["secret_type"] != "string":
                raise LegacySecretError("Legacy callback secret is invalid")

            if client is None:
                client = _legacy_client()
            job_id = row["id"]
            redis_key = f"job:callback_secret:{job_id}"
            async with client.pipeline(transaction=True) as pipe:
                pipe.get(redis_key)
                pipe.pttl(redis_key)
                stored, ttl_ms = await pipe.execute()
            if isinstance(stored, bytes):
                stored = stored.decode("utf-8")
            body = row["body_secret"]
            if row["in_payload"] and stored is not None and stored != body:
                raise LegacySecretError(
                    "Legacy callback secrets disagree. Reconcile before upgrade"
                )
            secret = body if row["in_payload"] else stored
            if secret is None:
                if row["status"] == "queued":
                    raise LegacySecretError(
                        "A queued job lacks its callback secret. Restore it first"
                    )
                # A terminal key may have expired. Manual requeue needs a replacement.
                continue
            if not isinstance(secret, str):
                raise LegacySecretError("Legacy callback secret is invalid")
            if len(secret.strip()) < 8 or len(secret) > 256:
                raise LegacySecretError("Legacy callback secret is invalid")
            version, ciphertext = encrypt_secret(
                job_id, row["tenant_id"], row["callback_url"], secret
            )
            # Preserve a shorter legacy retry window, even during a long import.
            retry_seconds = float(settings.callback_secret_ttl_seconds)
            if ttl_ms >= 0:
                retry_seconds = min(retry_seconds, ttl_ms / 1000)
            await conn.execute(
                """
                INSERT INTO job_callback_secrets(job_id, key_version, ciphertext, expires_at)
                VALUES ($1, $2, $3, CASE WHEN $4::boolean THEN NULL
                        ELSE now() + make_interval(secs => $5) END)
                """,
                job_id,
                version,
                ciphertext,
                row["status"] == "queued",
                retry_seconds,
            )
            if row["in_payload"]:
                await conn.execute(
                    "UPDATE jobs SET payload_json = payload_json - 'callback_secret' WHERE id = $1",
                    job_id,
                )
        await conn.execute(
            "ALTER TABLE jobs VALIDATE CONSTRAINT jobs_no_payload_secret"
        )
    except (RedisError, OSError, ValueError, SecretUnavailable):
        raise LegacySecretError(
            "Callback secret migration failed. Check legacy data and keys"
        ) from None
    finally:
        if client is not None and legacy_redis is None:
            await client.aclose()
