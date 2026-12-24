"""Migration tests use a fresh, randomly named schema in the test database."""

from __future__ import annotations

import asyncio
import base64
import json
import secrets
import shutil
from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import asyncpg
import pytest
from fakeredis.aioredis import FakeRedis
from pydantic import SecretStr

from tools.database.deliveries import reconciliation_report
from tools.database.keys import decrypt_secret, settings
from tools.database.migrations import (
    DEPLOY_DIR,
    SCHEMA_VERSION,
    DatabaseConnection,
    MigrationError,
    _check_key_versions,
    migrate,
)
from tools.database.rebuild_queue import RebuildError, rebuild_queue
from tools.lib.isolated import stores


@pytest.fixture
async def postgres_pool(monkeypatch):
    with ExitStack() as stack:
        root = Path(stack.enter_context(TemporaryDirectory()))
        stores(root, "test", stack)
        key = base64.b64encode(secrets.token_bytes(32)).decode()
        monkeypatch.setattr(
            settings, "job_secret_keys", SecretStr(json.dumps({"v1": key}))
        )
        monkeypatch.setattr(settings, "job_secret_active_version", "v1")
        async with asyncpg.create_pool(
            host=str(root / "test"), user="pilot", database="postgres", min_size=1
        ) as pool:
            yield pool


@pytest.fixture
async def fake_redis():
    async with FakeRedis(decode_responses=True) as client:
        yield client


VERSIONS = list(range(1, SCHEMA_VERSION + 1))
DIGEST = "sha256:" + "a" * 64


@asynccontextmanager
async def _isolated(pool: asyncpg.Pool) -> AsyncIterator[DatabaseConnection]:
    schema = f"migration_test_{uuid4().hex}"
    async with pool.acquire() as conn:
        await conn.execute(f"CREATE SCHEMA {schema}")
        try:
            await conn.execute(f"SET search_path TO {schema}")
            yield conn
        finally:
            await conn.execute("RESET search_path")
            await conn.execute(f"DROP SCHEMA {schema} CASCADE")


async def _remove_009(conn: DatabaseConnection) -> None:
    await conn.execute(
        """DROP TABLE job_deliveries, job_usage_events;
           ALTER TABLE jobs DROP COLUMN admission_seq, DROP COLUMN lease_id, DROP COLUMN run_id,
               DROP COLUMN retry_cloud_tokens;
           ALTER TABLE usage_daily ALTER COLUMN cloud_tokens TYPE INT;"""
    )


async def _remove_008(conn: DatabaseConnection) -> None:
    await _remove_009(conn)
    await conn.execute(
        """
        DROP TABLE job_callback_secrets;
        ALTER TABLE jobs DROP CONSTRAINT jobs_no_payload_secret,
            DROP COLUMN request_digest, DROP COLUMN callback_secret_mac,
            DROP COLUMN admission_key_version;
        """
    )


async def _version_007(conn: DatabaseConnection) -> None:
    await migrate(conn, apply=True)
    await _remove_008(conn)
    await conn.execute("DELETE FROM schema_migrations WHERE version >= 8")


async def _legacy(conn: DatabaseConnection) -> None:
    # Recreate the unversioned 005 layout, before the queue timestamp and policy ledger.
    snapshot = (DEPLOY_DIR / "schema/init.sql").read_text(encoding="utf-8")
    base = snapshot.split("CREATE TABLE IF NOT EXISTS tenant_policies (", 1)[0]
    policies = DEPLOY_DIR / "migrations/004_tenant_policies_backup.sql"
    await conn.execute(base + policies.read_text(encoding="utf-8"))
    await _remove_008(conn)
    await conn.execute("ALTER TABLE jobs DROP COLUMN queued_at")


async def _insert(
    conn: DatabaseConnection, tenant: str, digest: str | None = None
) -> None:
    auth = {"api_key_hash": digest} if digest is not None else {}
    document = {"tenant_id": tenant, "auth": auth, "display_name": "private value"}
    await conn.execute(
        "INSERT INTO tenant_policies(tenant_id, policy_json) VALUES ($1, $2::jsonb)",
        tenant,
        json.dumps(document),
    )


async def _populate(conn: DatabaseConnection) -> None:
    await _insert(conn, "first", DIGEST)
    await _insert(conn, "second")
    await _insert(conn, "third")
    await conn.execute(
        """
        INSERT INTO jobs(id, tenant_id, job_type, payload_json) VALUES ('j', 'first', 'recognize', '{}');
        INSERT INTO feedback(id, tenant_id, task) VALUES ('f', 'first', 'rewrite');
        INSERT INTO audit_log(id, tenant_id, action) VALUES ('a', 'first', 'example');
        INSERT INTO usage_daily(tenant_id, date) VALUES ('first', CURRENT_DATE);
        INSERT INTO voice_profiles(id, tenant_id, name) VALUES ('v', 'first', 'example');
        """
    )


async def _snapshot(conn: DatabaseConnection) -> dict[str, list[asyncpg.Record]]:
    queries = {
        "columns": """
            SELECT table_name, column_name, data_type, is_nullable, column_default,
                   is_generated, generation_expression
            FROM information_schema.columns WHERE table_schema=current_schema()
            ORDER BY table_name, column_name
        """,
        "indexes": """
            SELECT indexname, replace(indexdef, current_schema()::text, 'test')
            FROM pg_indexes WHERE schemaname=current_schema() ORDER BY indexname
        """,
        "constraints": """
            SELECT conname, convalidated, pg_get_constraintdef(oid) FROM pg_constraint
            WHERE connamespace=current_schema()::regnamespace ORDER BY conname
        """,
        "triggers": """
            SELECT trigger_name, event_manipulation, action_timing, action_statement
            FROM information_schema.triggers WHERE trigger_schema=current_schema()
            ORDER BY trigger_name
        """,
        "history": "SELECT version, filename, checksum FROM schema_migrations ORDER BY version",
        "policies": """
            SELECT tenant_id, api_key_hash, policy_json, policy_version
            FROM tenant_policies ORDER BY tenant_id
        """,
        "counts": """
            SELECT (SELECT count(*) FROM jobs), (SELECT count(*) FROM usage_daily),
                   (SELECT count(*) FROM feedback), (SELECT count(*) FROM audit_log),
                   (SELECT count(*) FROM voice_profiles), (SELECT count(*) FROM tenant_policies)
        """,
    }
    return {label: await conn.fetch(sql) for label, sql in queries.items()}


async def test_startup_rejects_old_and_tampered_schema_without_applying_changes(
    postgres_pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _isolated(postgres_pool) as conn:
        await _legacy(conn)
        assert await migrate(conn) == VERSIONS
        assert await conn.fetchval("SELECT to_regclass('schema_migrations')") is None
        await migrate(conn, apply=True)
        assert await migrate(conn) == []
        await conn.execute(
            "UPDATE schema_migrations SET checksum='changed' WHERE version=1"
        )
        with pytest.raises(MigrationError):
            await migrate(conn)
        assert (
            await conn.fetchval(
                "SELECT checksum FROM schema_migrations WHERE version=1"
            )
            == "changed"
        )


async def test_fresh_install_matches_unversioned_upgrade(
    postgres_pool: asyncpg.Pool,
) -> None:
    async with _isolated(postgres_pool) as fresh, _isolated(postgres_pool) as legacy:
        await _legacy(legacy)
        await _populate(legacy)
        for conn in (fresh, legacy):
            assert await migrate(conn) == VERSIONS
            assert (
                await conn.fetchval("SELECT to_regclass('schema_migrations')") is None
            )
            assert await migrate(conn, apply=True) == VERSIONS
            assert await migrate(conn) == []
            assert await migrate(conn, apply=True) == []

        await _populate(fresh)
        expected = await _snapshot(fresh)
        assert tuple(expected["counts"][0]) == (1, 1, 1, 1, 1, 3)
        assert expected == await _snapshot(legacy)
        assert (
            await legacy.fetchval(
                "SELECT tenant_id FROM tenant_policies WHERE api_key_hash = $1", DIGEST
            )
            == "first"
        )

        with pytest.raises(asyncpg.UniqueViolationError) as exc:
            await _insert(legacy, "fourth", DIGEST)
        assert exc.value.constraint_name == "tenant_policies_api_key_hash_key"
        updated = await legacy.fetchrow(
            """
            UPDATE tenant_policies SET policy_json = policy_json - 'auth', policy_version = 500
            WHERE tenant_id='first' RETURNING api_key_hash, policy_version
            """
        )
        assert updated is not None and tuple(updated) == (None, 2)
        await _insert(legacy, "fourth", DIGEST)


async def test_upgrade_from_006_does_not_invent_historical_waits(
    postgres_pool: asyncpg.Pool,
) -> None:
    async with _isolated(postgres_pool) as conn:
        await _version_007(conn)
        await conn.execute("ALTER TABLE jobs DROP COLUMN queued_at")
        await conn.execute("DELETE FROM schema_migrations WHERE version = 7")
        await _populate(conn)
        assert await migrate(conn) == VERSIONS[6:]
        assert await migrate(conn, apply=True) == VERSIONS[6:]
        assert await conn.fetchval("SELECT queued_at IS NULL FROM jobs WHERE id='j'")
        assert await conn.fetchval(
            """INSERT INTO jobs(id, tenant_id, job_type, payload_json)
               VALUES ('new', 'first', 'recognize', '{}') RETURNING queued_at = created_at"""
        )
        assert await migrate(conn, apply=True) == []


async def test_preflight_reports_only_tenant_ids_without_mutation(
    postgres_pool: asyncpg.Pool,
) -> None:
    async with _isolated(postgres_pool) as conn:
        await _legacy(conn)
        await _insert(conn, "a", DIGEST)
        await _insert(conn, "b", DIGEST)
        await _insert(conn, "invalid", "unsafe-credential")
        await _insert(conn, "c", "sha256:" + "b" * 64)
        await _insert(conn, "d", "sha256:" + "b" * 64)
        await conn.execute(
            """INSERT INTO tenant_policies(tenant_id, policy_json)
               VALUES ('wrong-id', '{"tenant_id":"other"}'), ('missing-id', '{}')"""
        )
        for apply in (False, True):
            with pytest.raises(MigrationError) as exc:
                await migrate(conn, apply=apply)
            message = str(exc.value)
            assert '["a", "b"]' in message and '["c", "d"]' in message
            assert '["invalid", "missing-id", "wrong-id"]' in message
            assert (
                "sha256" not in message
                and "unsafe" not in message
                and "private" not in message
            )
        assert await conn.fetchval("SELECT count(*) FROM tenant_policies") == 7
        assert await conn.fetchval("SELECT to_regclass('schema_migrations')") is None
        with pytest.raises(asyncpg.RaiseError, match="Unversioned database"):
            await conn.execute(
                (DEPLOY_DIR / "schema/init.sql").read_text(encoding="utf-8")
            )


async def test_failed_upgrade_rolls_back_ddl_and_ledger(
    postgres_pool: asyncpg.Pool, tmp_path: Path
) -> None:
    shutil.copytree(DEPLOY_DIR / "migrations", tmp_path / "migrations")
    broken = tmp_path / "migrations/006_tenant_policy_identity.sql"
    with broken.open("a", encoding="utf-8") as handle:
        handle.write("\nSELECT 1 / 0;")
    async with _isolated(postgres_pool) as conn:
        await _legacy(conn)
        await _insert(conn, "first", DIGEST)
        with pytest.raises(asyncpg.DivisionByZeroError):
            await migrate(conn, apply=True, deploy_dir=tmp_path)
        assert await conn.fetchval("SELECT to_regclass('schema_migrations')") is None
        assert await conn.fetchval("SELECT count(*) FROM tenant_policies") == 1
        assert await migrate(conn, apply=True) == VERSIONS


async def test_concurrent_upgrades_run_once_and_reject_history_drift(
    postgres_pool: asyncpg.Pool,
) -> None:
    async with _isolated(postgres_pool) as conn:
        await _legacy(conn)
        schema = await conn.fetchval("SELECT current_schema()")
        async with postgres_pool.acquire() as other:
            await other.execute(f"SET search_path TO {schema}")
            applied = await asyncio.gather(
                migrate(conn, apply=True), migrate(other, apply=True)
            )
        assert sorted(applied) == [[], VERSIONS]
        await conn.execute(
            "UPDATE schema_migrations SET checksum = 'changed' WHERE version=1"
        )
        with pytest.raises(MigrationError, match="history mismatch"):
            await migrate(conn, apply=True)


@pytest.mark.parametrize("digest", ["", "not-a-hash", "sha256:" + "A" * 64])
async def test_invalid_digests_cannot_enter_the_new_schema(
    postgres_pool: asyncpg.Pool, digest: str
) -> None:
    async with _isolated(postgres_pool) as conn:
        await migrate(conn, apply=True)
        with pytest.raises(asyncpg.CheckViolationError):
            await _insert(conn, "invalid", digest)
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                """INSERT INTO tenant_policies(tenant_id, policy_json)
                   VALUES ('different', '{"tenant_id":"other"}')"""
            )


async def _old_job(
    conn: DatabaseConnection, key: str, status: str, payload: dict[str, object]
) -> None:
    await conn.execute(
        """
        INSERT INTO jobs(id, tenant_id, job_type, status, callback_url,
                         idempotency_key, attempts, payload_json)
        VALUES ($1, 'first', 'recognize', $2, 'https://example.org/private', $1, 2, $3)
        """,
        key,
        status,
        json.dumps(payload),
    )


async def test_upgrade_007_moves_legacy_secrets_without_inventing_fingerprints(
    postgres_pool: asyncpg.Pool, fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "callback_secret_ttl_seconds", 600)
    async with _isolated(postgres_pool) as conn:
        await _version_007(conn)
        payload: dict[str, object] = {"options": {"keep": 1}}
        await _old_job(conn, "active", "queued", payload)
        await _old_job(
            conn, "retry", "failed", {**payload, "callback_secret": "şifre-قديمة"}
        )
        await _old_job(conn, "expired", "failed", payload)
        await _old_job(conn, "undelivered", "completed", payload)
        await fake_redis.set("job:callback_secret:active", " saved-key ", ex=600)
        await fake_redis.set("job:callback_secret:undelivered", "pending-key", ex=90)
        assert await migrate(conn) == VERSIONS[7:]
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM jobs WHERE payload_json ? 'callback_secret'"
            )
            == 1
        )
        assert await migrate(conn, apply=True, legacy_redis=fake_redis) == VERSIONS[7:]
        assert await migrate(conn, apply=True) == []
        assert (
            await conn.fetchval(
                """SELECT count(*) FROM jobs WHERE id = idempotency_key AND attempts = 2
               AND payload_json = $1::jsonb AND request_digest IS NULL
               AND callback_secret_mac IS NULL AND admission_key_version IS NULL""",
                json.dumps(payload),
            )
            == 4
        )
        rows = await conn.fetch(
            """SELECT job_id, tenant_id, callback_url, key_version, ciphertext,
                      extract(epoch FROM expires_at - now()) AS remaining
               FROM job_callback_secrets s JOIN jobs j ON s.job_id = j.id"""
        )
        expected = {
            "active": " saved-key ",
            "retry": "şifre-قديمة",
            "undelivered": "pending-key",
        }
        assert {row["job_id"] for row in rows} == set(expected)
        for row in rows:
            job_id = row["job_id"]
            assert row["key_version"] == "v1"
            assert expected[job_id].encode() not in row["ciphertext"]
            assert (
                decrypt_secret(
                    job_id,
                    row["tenant_id"],
                    row["callback_url"],
                    row["key_version"],
                    row["ciphertext"],
                )
                == expected[job_id]
            )
            if job_id == "active":
                assert row["remaining"] is None
            elif job_id == "undelivered":
                assert 0 < row["remaining"] <= 90
            else:
                assert 0 < row["remaining"] <= 600
        assert await fake_redis.get("job:callback_secret:active") == " saved-key "
        await conn.execute("DELETE FROM jobs WHERE id = 'retry'")
        assert await conn.fetchval("SELECT count(*) FROM job_callback_secrets") == 2


@pytest.mark.parametrize(
    "problem", ["conflict", "missing", "invalid", "too_short", "processing", "no_key"]
)
async def test_failed_secret_migration_preserves_old_ledger_payloads_and_redis(
    postgres_pool: asyncpg.Pool,
    fake_redis: FakeRedis,
    problem: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _isolated(postgres_pool) as conn:
        await _version_007(conn)
        await _old_job(conn, "a", "queued", {"callback_secret": "first-secret"})
        await fake_redis.set("job:callback_secret:a", "first-secret")
        payloads: dict[str, dict[str, object]] = {
            "conflict": {"callback_secret": "old-secret"},
            "invalid": {"callback_secret": 124},
            "too_short": {"callback_secret": "tiny"},
        }
        if problem == "no_key":
            monkeypatch.setattr(settings, "job_secret_active_version", "missing")
        if problem == "conflict":
            await fake_redis.set("job:callback_secret:b", "new-secret")
        await _old_job(
            conn,
            "b",
            "processing" if problem == "processing" else "queued",
            payloads.get(problem, {}),
        )
        with pytest.raises(MigrationError) as exc:
            await migrate(conn, apply=True, legacy_redis=fake_redis)
        for value in (
            "example.org",
            "first-secret",
            "old-secret",
            "new-secret",
            "tiny",
        ):
            assert value not in str(exc.value)
        assert await conn.fetchval("SELECT max(version) FROM schema_migrations") == 7
        assert await conn.fetchval("SELECT to_regclass('job_callback_secrets')") is None
        assert (
            await conn.fetchval(
                "SELECT payload_json ->> 'callback_secret' FROM jobs WHERE id='a'"
            )
            == "first-secret"
        )
        assert await fake_redis.get("job:callback_secret:a") == "first-secret"


async def test_008_skips_jobs_without_callbacks_but_rejects_a_stranded_secret(
    postgres_pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("VALKEY_URL", raising=False)
    async with _isolated(postgres_pool) as conn:
        await _version_007(conn)
        await _old_job(conn, "a", "queued", {})
        await _old_job(conn, "b", "failed", {"callback_secret": "orphaned-key"})
        await conn.execute("UPDATE jobs SET callback_url = ''")
        with pytest.raises(MigrationError, match="destination is missing"):
            await migrate(conn, apply=True)
        await conn.execute("UPDATE jobs SET payload_json = '{}' WHERE id='b'")
        assert await migrate(conn, apply=True) == VERSIONS[7:]
        assert await conn.fetchval("SELECT count(*) FROM jobs") == 2
        assert await conn.fetchval("SELECT count(*) FROM job_callback_secrets") == 0


async def test_upgrade_requires_explicit_redis_only_for_legacy_callback_jobs(
    postgres_pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("VALKEY_URL", raising=False)
    async with _isolated(postgres_pool) as conn:
        await _version_007(conn)
        await _old_job(conn, "a", "queued", {})
        with pytest.raises(MigrationError, match="VALKEY_URL"):
            await migrate(conn, apply=True)
        await conn.execute("UPDATE jobs SET status='cancelled'")
        assert await migrate(conn, apply=True) == VERSIONS[7:]


async def test_deploy_checks_key_versions_even_after_callback_delivery(
    postgres_pool: asyncpg.Pool,
) -> None:
    async with _isolated(postgres_pool) as conn:
        await migrate(conn, apply=True)
        await _old_job(conn, "new", "queued", {})
        await conn.execute(
            "INSERT INTO job_callback_secrets VALUES ('new', 'v2', $1, NULL)", bytes(64)
        )
        with pytest.raises(MigrationError, match="JOB_SECRET_KEYS"):
            await _check_key_versions(conn, ["v1"])
        await conn.execute(
            """UPDATE jobs SET request_digest = $1, callback_secret_mac = $1,
                      admission_key_version = 'v1'""",
            bytes(32),
        )
        await _check_key_versions(conn, ["v1", "v2"])
        await conn.execute("DELETE FROM job_callback_secrets")
        with pytest.raises(MigrationError, match="JOB_SECRET_KEYS"):
            await _check_key_versions(conn, ["v2"])
        await _check_key_versions(conn, ["v1"])


async def test_008_forbids_plaintext_payload_and_partial_admission_data(
    postgres_pool: asyncpg.Pool,
) -> None:
    async with _isolated(postgres_pool) as conn:
        await migrate(conn, apply=True)
        with pytest.raises(asyncpg.CheckViolationError):
            await _old_job(conn, "a", "queued", {"callback_secret": "invalid"})
        await _old_job(conn, "b", "queued", {})
        update = """UPDATE jobs SET request_digest=$1, callback_secret_mac=$2,
                    admission_key_version=$3 WHERE id='b'"""
        digest = bytes(32)
        for params in (
            (digest, digest, None),
            (digest, None, "v1"),
            (None, digest, "v1"),
            (bytes(31), digest, "v1"),
            (digest, bytes(33), "v1"),
            (digest, digest, ""),
        ):
            with pytest.raises(asyncpg.CheckViolationError):
                await conn.execute(update, *params)
        await conn.execute(update, digest, digest, "v1")


async def test_upgrade_008_orders_ties_and_does_not_create_historical_events(
    postgres_pool: asyncpg.Pool,
) -> None:
    async with _isolated(postgres_pool) as conn:
        await migrate(conn, apply=True)
        await _remove_009(conn)
        await conn.execute("DELETE FROM schema_migrations WHERE version > 8")
        await _old_job(conn, "b", "queued", {})
        await _old_job(conn, "a", "failed", {})
        await conn.execute("UPDATE jobs SET created_at=now()")
        assert await migrate(conn, apply=True) == VERSIONS[8:]
        await _old_job(conn, "c", "queued", {})
        assert await conn.fetchval(
            "SELECT array_agg(id ORDER BY admission_seq) FROM jobs"
        ) == [
            "a",
            "b",
            "c",
        ]
        assert await conn.fetchval("SELECT count(DISTINCT run_id) FROM jobs") == 3
        assert await conn.fetchval("SELECT count(*) FROM job_deliveries") == 0
        assert await conn.fetchval("SELECT count(*) FROM job_usage_events") == 0


async def test_run_upgrade(postgres_pool: asyncpg.Pool, tmp_path: Path) -> None:
    async with _isolated(postgres_pool) as conn:
        await migrate(conn, apply=True)
        await _populate(conn)
        before = await _snapshot(conn)
        await conn.execute("""
           DROP FUNCTION finish_capability, delivery_allowed, record_run_outcome,
                         evaluation_events, purge_capability_history, app_access_allows;
           ALTER TABLE jobs DROP COLUMN access_idempotency_key,
               DROP COLUMN access_secret_id, DROP COLUMN access_id;
           DROP TABLE app_access_secrets, app_access;
           DROP TABLE evaluation_marks, evaluation_trials, evaluation_runs, evaluation_sets;
           DROP TABLE capability_attempts, capability_runs, run_outcomes,
                      model_catalog, model_catalog_sources,
                      model_favorites, model_installs,
                      cloud_route_attempts, model_retirements,
                      console_sessions, console_users;
           ALTER TABLE feedback DROP COLUMN training_until;
           DELETE FROM schema_migrations WHERE version>=11;
        """)
        old = await _snapshot(conn)
        shutil.copytree(DEPLOY_DIR / "migrations", tmp_path / "migrations")
        with (tmp_path / "migrations/014_retention.sql").open("a") as migration:
            migration.write("SELECT 1/0;")
        with pytest.raises(asyncpg.DivisionByZeroError):
            await migrate(conn, apply=True, deploy_dir=tmp_path)
        assert await _snapshot(conn) == old
        assert await migrate(conn, apply=True) == VERSIONS[10:]
        assert await _snapshot(conn) == before
        assert (
            await conn.fetchval("SELECT training_until FROM feedback WHERE id='f'")
            is None
        )


async def test_017_keeps_old_jobs_and_writes_outside_application_records(
    postgres_pool: asyncpg.Pool, tmp_path: Path
) -> None:
    # The statement releases before 017 use to accept a job.
    accept = """
        INSERT INTO jobs(id, tenant_id, job_type, payload_json, idempotency_key)
        VALUES ($1, 'first', 'recognize', '{}', 'same')
        ON CONFLICT (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL
        DO NOTHING RETURNING id
    """
    record = "00000000-0000-4000-8000-000000000001"
    async with _isolated(postgres_pool) as conn:
        await migrate(conn, apply=True)
        after = await _snapshot(conn)
        await conn.execute("""
           DROP TABLE job_glossaries, glossary_selection, glossary_versions;
           DROP FUNCTION keep_glossary_version;
           DROP FUNCTION app_access_allows;
           ALTER TABLE jobs DROP COLUMN access_idempotency_key,
               DROP COLUMN access_secret_id, DROP COLUMN access_id;
           DROP TABLE app_access_secrets, app_access;
           DROP TABLE evaluation_marks, evaluation_trials, evaluation_runs, evaluation_sets;
           DELETE FROM schema_migrations WHERE version>=17;
        """)
        await _insert(conn, "first", DIGEST)
        assert await conn.fetchval(accept, "old") == "old"
        before = await _snapshot(conn)
        shutil.copytree(DEPLOY_DIR / "migrations", tmp_path / "migrations")
        with (tmp_path / "migrations/017_applications.sql").open("a") as migration:
            migration.write("SELECT 1/0;")
        with pytest.raises(asyncpg.DivisionByZeroError):
            await migrate(conn, apply=True, deploy_dir=tmp_path)
        assert await _snapshot(conn) == before

        assert await migrate(conn, apply=True) == VERSIONS[16:]
        upgraded = await _snapshot(conn)
        for label in ("columns", "indexes", "constraints", "triggers", "history"):
            assert upgraded[label] == after[label], label
        assert await conn.fetchval("SELECT access_id IS NULL FROM jobs WHERE id='old'")
        assert await conn.fetchval(accept, "repeat") is None
        await conn.execute(
            """INSERT INTO app_access(id, tenant_id, name, permissions)
               VALUES ($1::text::uuid, 'first', 'example', '{content_enrich}')""",
            record,
        )
        # An application may use the same idempotency key without meeting the old job.
        application = """
            INSERT INTO jobs(id, tenant_id, job_type, payload_json, access_id,
                             access_idempotency_key, idempotency_key)
            VALUES ($1, 'first', 'recognize', '{}', $2::text::uuid, 'same', $3)
        """
        await conn.execute(application, "app", record, None)
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(application, "again", record, None)
        for owner, key in ((None, None), (record, "both")):
            with pytest.raises(asyncpg.CheckViolationError):
                await conn.execute(application, "invalid", owner, key)


async def test_018_stores_synthetic_sets_only(
    postgres_pool: asyncpg.Pool, tmp_path: Path
) -> None:
    run = "00000000-0000-4000-8000-00000000000"
    insert = """
        INSERT INTO evaluation_sets(sha256, set_id, version, title, capability_id, synthetic, cases)
        VALUES (repeat($1, 64), 'set', $1, 'Set', 'publishing.proofread', $2, '[]')
    """
    start = """
        INSERT INTO evaluation_runs(id, set_sha256, capability_version, capability_sha256,
                                    targets, repeats, created_by)
        VALUES ($1::text::uuid, repeat('a', 64), '0.1.0', 'x', '[{}]', $2, 'user:ada')
    """
    async with _isolated(postgres_pool) as conn:
        await migrate(conn, apply=True)
        after = await _snapshot(conn)
        await conn.execute("""
           DROP TABLE job_glossaries, glossary_selection, glossary_versions;
           DROP FUNCTION keep_glossary_version;
           DROP TABLE evaluation_marks, evaluation_trials, evaluation_runs, evaluation_sets;
           DELETE FROM schema_migrations WHERE version>=18;
        """)
        before = await _snapshot(conn)
        shutil.copytree(DEPLOY_DIR / "migrations", tmp_path / "migrations")
        with (tmp_path / "migrations/018_evaluation_runs.sql").open("a") as migration:
            migration.write("SELECT 1/0;")
        with pytest.raises(asyncpg.DivisionByZeroError):
            await migrate(conn, apply=True, deploy_dir=tmp_path)
        assert await _snapshot(conn) == before
        assert await migrate(conn, apply=True) == VERSIONS[17:]
        assert await _snapshot(conn) == after

        await conn.execute(insert, "a", True)
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(insert, "b", False)
        await conn.execute(start, run + "1", 3)
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(start, run + "2", 1)
        await conn.execute(
            "UPDATE evaluation_runs SET state='cancelled', finished_at=now()"
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(start, run + "2", 4)
        await conn.execute(start, run + "2", 1)
        await conn.execute(f"""
            INSERT INTO evaluation_trials(run_id, position, case_id, slot, repeat, state, findings)
            VALUES ('{run}1', 1, 'a', 'A', 1, 'answered', '[]');
            INSERT INTO evaluation_marks(run_id, position, finding, verdict, marked_by)
            VALUES ('{run}1', 1, 1, 'false', 'user:ada');
            DELETE FROM evaluation_runs WHERE id='{run}1';
        """)
        assert not await conn.fetchval("SELECT count(*) FROM evaluation_marks")


async def test_019_keeps_published_versions_and_rolls_back_as_one(
    postgres_pool: asyncpg.Pool, tmp_path: Path
) -> None:
    async with _isolated(postgres_pool) as conn:
        await migrate(conn, apply=True)
        await conn.execute("""
           DROP TABLE job_glossaries, glossary_selection, glossary_versions;
           DROP FUNCTION keep_glossary_version;
           DELETE FROM schema_migrations WHERE version=19;
        """)
        await _insert(conn, "first", DIGEST)
        before = await _snapshot(conn)
        shutil.copytree(DEPLOY_DIR / "migrations", tmp_path / "migrations")
        with (tmp_path / "migrations/019_glossary.sql").open("a") as migration:
            migration.write("SELECT 1/0;")
        with pytest.raises(asyncpg.DivisionByZeroError):
            await migrate(conn, apply=True, deploy_dir=tmp_path)
        assert await _snapshot(conn) == before
        assert await migrate(conn, apply=True) == [19]

        await conn.execute("""
           INSERT INTO glossary_versions(tenant_id,glossary_id,version,language,entries)
           SELECT 'first','yayin-tr',n,'tr','[{"id":"T01"}]' FROM generate_series(1,2) n
        """)
        for column, value in (("entries", "[]"), ("language", "en"), ("version", "9")):
            with pytest.raises(asyncpg.RaiseError):
                await conn.execute(
                    f"UPDATE glossary_versions SET {column}='{value}' WHERE version=1"
                )
        publish = "UPDATE glossary_versions SET published_at=now() WHERE version=1"
        assert await conn.execute(publish) == "UPDATE 1"
        for change in (publish, publish.replace("now()", "NULL")):
            with pytest.raises(asyncpg.RaiseError):
                await conn.execute(change)

        select = """INSERT INTO glossary_selection(tenant_id,glossary_id,version,required)
                    VALUES ($1,$2,$3,true)"""
        for owner, name, number in (
            ("second", "yayin-tr", 1),
            ("first", "yayin-tr", 3),
        ):
            with pytest.raises(asyncpg.ForeignKeyViolationError):
                await conn.execute(select, owner, name, number)
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(select, "first", "yayin-tr", None)
        await conn.execute(select, "first", "yayin-tr", 1)
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(select, "first", "yayin-tr", 2)
        # A version that a workspace or a job uses stays.
        with pytest.raises(asyncpg.ForeignKeyViolationError):
            await conn.execute("DELETE FROM glossary_versions WHERE version=1")


async def test_evaluation_tenant_and_retention(postgres_pool: asyncpg.Pool) -> None:
    async with _isolated(postgres_pool) as conn:
        await migrate(conn, apply=True)
        await _populate(conn)
        await conn.execute("""
          UPDATE tenant_policies SET policy_json=policy_json ||
          '{"features":{"capability.outcomes":true,"capability.evaluation":true,
                        "capability.evidence.quote@1.0.0":true}}'::jsonb;
          INSERT INTO run_outcomes (tenant_id,run_id,event_id,capability,decision,received_at,evaluation_until)
          SELECT tenant,gen_random_uuid(),gen_random_uuid(),'capability.evidence.quote@1.0.0','accepted',
                 now()-age, expiry FROM (VALUES
                 ('first',interval '0',now()+interval '1 day'),
                 ('second',interval '0',now()+interval '1 day'),
                 ('first',interval '0',NULL),
                 ('first',interval '0',now()),
                 ('first',interval '31 days',now()+interval '1 day')) AS rows(tenant,age,expiry);
        """)
        assert (
            await conn.fetchval("SELECT count(*) FROM evaluation_events('first')") == 1
        )
        await conn.execute(
            "UPDATE run_outcomes SET evaluation_until=NULL WHERE tenant_id='first'"
        )
        assert not await conn.fetch("SELECT * FROM evaluation_events('first')")
        assert (
            await conn.fetchval("SELECT count(*) FROM evaluation_events('second')") == 1
        )
        await conn.execute("SELECT purge_capability_history('first')")
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM run_outcomes WHERE tenant_id='first'"
            )
            == 3
        )
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM run_outcomes WHERE tenant_id='second'"
            )
            == 1
        )


async def test_pending_delivery_retains_outcome(postgres_pool: asyncpg.Pool) -> None:
    async with _isolated(postgres_pool) as conn:
        await migrate(conn, apply=True)
        await _populate(conn)
        await conn.execute("""
        INSERT INTO job_usage_events SELECT run_id,id,tenant_id,current_date,1,0,0 FROM jobs;
        INSERT INTO job_deliveries(delivery_id,run_id,job_id,callback_url,body)
          SELECT gen_random_uuid(),run_id,id,'https://receiver.invalid','synthetic' FROM jobs;
        INSERT INTO run_outcomes(tenant_id,event_id,run_id,capability,decision,received_at)
          SELECT tenant_id,gen_random_uuid(),run_id,'capability.evidence.quote@1.0.0',
                 'accepted',now()-interval '31 days' FROM jobs;
        SELECT purge_capability_history('first');
        """)
        assert await conn.fetchval("SELECT count(*) FROM run_outcomes") == 1
        await conn.execute(
            "UPDATE job_deliveries SET state='delivered'; SELECT purge_capability_history('first')"
        )
        assert not await conn.fetchval("SELECT count(*) FROM run_outcomes")
        assert await conn.fetchval("SELECT body FROM job_deliveries") == b"synthetic"


async def test_offline_queue_rebuild_and_delivery_report(postgres_pool, fake_redis):
    async with _isolated(postgres_pool) as conn:
        await migrate(conn, apply=True)
        await conn.execute("""
            INSERT INTO jobs (id, tenant_id, job_type, priority, payload_json, callback_url)
            VALUES ('first', 'tenant', 'recognize', 'high', '{}', 'https://receiver.invalid/'),
                   ('second', 'tenant', 'recognize', 'high', '{}', NULL);
            UPDATE jobs SET status='processing' WHERE id='first';
        """)
        await fake_redis.zadd("queue:jobs:v2:normal", {"stale": 9})
        with pytest.raises(RebuildError):
            await rebuild_queue(conn, fake_redis)
        assert await fake_redis.zcard("queue:jobs:v2:normal") == 1
        await conn.execute("UPDATE jobs SET status='queued'")
        assert await rebuild_queue(conn, fake_redis) == 2
        assert not await fake_redis.exists("queue:jobs:v2:normal")
        assert await fake_redis.zrange("queue:jobs:v2:high", 0, -1) == [
            "first",
            "second",
        ]
        rows = await reconciliation_report(conn)
        assert len(rows) == 1 and rows[0]["id"] == "first" and rows[0]["missing_key"]
