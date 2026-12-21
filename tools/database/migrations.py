"""Explicit versioned PostgreSQL migrations. No work runs on module import."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import asyncpg
from asyncpg.pool import PoolConnectionProxy
from redis.asyncio import Redis

from tools.database.job_secret_migration import LegacySecretError, import_legacy_secrets
from tools.database.keys import SecretUnavailable, read_keys, settings

DatabaseConnection = asyncpg.Connection | PoolConnectionProxy
DATABASE_ERRORS = (
    asyncpg.PostgresError,
    asyncpg.InterfaceError,
    asyncpg.InternalClientError,
    OSError,
    ValueError,
)

SCHEMA_VERSION = 14
DEPLOY_DIR = Path(__file__).resolve().parents[2] / "database"


class MigrationError(RuntimeError):
    """A diagnostic safe to show to an operator."""


@dataclass(frozen=True)
class Migration:
    version: int
    filename: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


def _load(deploy_dir: Path) -> list[Migration]:
    migrations: list[Migration] = []
    for path in sorted((deploy_dir / "migrations").glob("*.sql")):
        match = re.fullmatch(r"(\d{3})_[a-z0-9_]+\.sql", path.name)
        if not match or int(match[1]) != len(migrations) + 1:
            raise MigrationError("Expected a gap-free sequence of numbered migrations")
        migrations.append(
            Migration(int(match[1]), path.name, path.read_text(encoding="utf-8"))
        )
    if len(migrations) != SCHEMA_VERSION:
        raise MigrationError(f"Expected {SCHEMA_VERSION} migration files")
    return migrations


async def _version(conn: DatabaseConnection, migrations: list[Migration]) -> int:
    if not await conn.fetchval("SELECT to_regclass('schema_migrations') IS NOT NULL"):
        return 0
    rows = await conn.fetch(
        "SELECT version, filename, checksum FROM schema_migrations ORDER BY version"
    )
    if len(rows) > len(migrations):
        raise MigrationError("Database version is newer than this release")
    for row, migration in zip(rows, migrations):
        if tuple(row) != (migration.version, migration.filename, migration.checksum):
            raise MigrationError(
                f"Migration history mismatch at version {migration.version}"
            )
    return len(rows)


async def _check_policies(conn: DatabaseConnection) -> None:
    # Group on the server. Neither credentials nor documents leave PostgreSQL.
    issues = await conn.fetch(
        r"""
        WITH policies AS (
          SELECT tenant_id, policy_json, policy_json #>> '{auth,api_key_hash}' AS digest
          FROM tenant_policies
        )
        SELECT 'invalid policy identity' AS reason, array_agg(tenant_id ORDER BY tenant_id) AS ids
        FROM policies
        WHERE tenant_id !~ '\S'
           OR jsonb_typeof(policy_json -> 'tenant_id') IS DISTINCT FROM 'string'
           OR policy_json ->> 'tenant_id' IS DISTINCT FROM tenant_id
           OR (policy_json ? 'auth' AND jsonb_typeof(policy_json -> 'auth') <> 'object')
           OR digest !~ '^sha256:[0-9a-f]{64}$'
        HAVING count(*) > 0
        UNION ALL
        SELECT 'duplicate API key', array_agg(tenant_id ORDER BY tenant_id)
        FROM policies WHERE digest IS NOT NULL
        GROUP BY digest HAVING count(*) > 1
        ORDER BY ids
        """
    )
    if issues:
        raise MigrationError(
            "\n".join(
                f"{row['reason']} for tenant IDs {json.dumps(row['ids'])}"
                for row in issues
            )
        )


async def migrate(
    conn: DatabaseConnection,
    *,
    apply: bool = False,
    deploy_dir: Path = DEPLOY_DIR,
    legacy_redis: Redis | None = None,
) -> list[int]:
    """Return pending versions, applying them atomically only when explicitly requested."""
    migrations = _load(deploy_dir)
    async with conn.transaction(readonly=not apply):
        if apply:
            # Wait for the previous runner to commit before inspecting its version history.
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext('schema_migrations'))"
            )
        version = await _version(conn, migrations)
        if version == SCHEMA_VERSION:
            return []
        tables = set(
            await conn.fetchval(
                "SELECT array_agg(tablename) FROM pg_tables WHERE schemaname = current_schema()"
            )
            or []
        )
        required = {"jobs", "usage_daily", "feedback", "audit_log"}
        fresh = not version and not tables
        if not fresh and not required.issubset(tables):
            raise MigrationError(
                "Incomplete database baseline, restore the existing schema first"
            )
        if "tenant_policies" in tables and version < 6:
            if apply:
                # A writer cannot introduce another duplicate between the report and the index.
                await conn.execute(
                    "LOCK TABLE tenant_policies IN SHARE ROW EXCLUSIVE MODE"
                )
            await _check_policies(conn)
        if not fresh and version < SCHEMA_VERSION:
            if apply:
                await conn.execute("LOCK TABLE jobs IN SHARE ROW EXCLUSIVE MODE")
            if await conn.fetchval(
                "SELECT EXISTS(SELECT FROM jobs WHERE status='processing')"
            ):
                raise MigrationError(
                    "Drain processing jobs and stop old writers before the job protocol upgrade"
                )
        pending = migrations[version:]
        if apply:
            if fresh:
                await conn.execute(
                    (deploy_dir / "schema/init.sql").read_text(encoding="utf-8")
                )
            else:
                # Files 001–005 predate the ledger and are safe to replay on those deployments.
                await conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                      version    INTEGER PRIMARY KEY CHECK (version > 0),
                      filename   TEXT NOT NULL,
                      checksum   TEXT NOT NULL,
                      applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                    );
                    """
                )
                for item in pending:
                    await conn.execute(item.sql)
                    if item.version == 8:
                        try:
                            await import_legacy_secrets(conn, legacy_redis)
                        except LegacySecretError as exc:
                            raise MigrationError(str(exc)) from None
                    await conn.execute(
                        "INSERT INTO schema_migrations(version, filename, checksum) VALUES ($1, $2, $3)",
                        item.version,
                        item.filename,
                        item.checksum,
                    )
            if await _version(conn, migrations) != SCHEMA_VERSION:
                raise MigrationError("Migration history incomplete")
        return [item.version for item in pending]


async def _check_key_versions(conn: DatabaseConnection, versions: list[str]) -> None:
    """Check historical references during deployment, outside per-request startup paths."""
    missing = await conn.fetchval(
        """
        SELECT EXISTS(SELECT FROM jobs WHERE admission_key_version <> ALL($1::text[]))
            OR EXISTS(SELECT FROM job_callback_secrets WHERE key_version <> ALL($1::text[]))
            OR EXISTS(SELECT FROM job_deliveries WHERE key_version <> ALL($1::text[]))
        """,
        versions,
    )
    if missing:
        raise MigrationError(
            "Restore all referenced versions in JOB_SECRET_KEYS before deployment"
        )


async def _run(args: argparse.Namespace) -> int:
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise MigrationError("DATABASE_URL is required")
    try:
        key_versions = list(read_keys(settings))
    except SecretUnavailable:
        raise MigrationError(
            "Check JOB_SECRET_KEYS and JOB_SECRET_ACTIVE_VERSION"
        ) from None
    conn = await asyncpg.connect(dsn)
    try:
        versions = await migrate(conn, apply=args.apply, deploy_dir=args.deploy_dir)
        if not versions or args.apply:
            await _check_key_versions(conn, key_versions)
    finally:
        await conn.close()
    if not versions:
        print(f"Schema is current at version {SCHEMA_VERSION}")
        return 0
    print("Applied" if args.apply else "Pending", *versions)
    return 0 if args.apply else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--check", action="store_true", help="Read-only preflight and version check"
    )
    mode.add_argument("--apply", action="store_true", help="Apply pending migrations")
    parser.add_argument("--deploy-dir", type=Path, default=DEPLOY_DIR)
    try:
        return asyncio.run(_run(parser.parse_args()))
    except MigrationError as exc:
        print(exc, file=sys.stderr)
    except DATABASE_ERRORS as exc:  # Diagnostics may contain policy documents and URLs.
        print(f"Migration failed ({type(exc).__name__})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
