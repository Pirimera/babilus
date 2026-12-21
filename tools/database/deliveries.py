"""Read-only reports for exhausted callbacks and legacy deliveries."""

import argparse
import asyncio
import os
import sys

import asyncpg

from tools.database.migrations import DATABASE_ERRORS, MigrationError, migrate


async def reconciliation_report(conn: asyncpg.Connection) -> list[asyncpg.Record]:
    """Historical results need receiver confirmation. This never schedules work."""
    return await conn.fetch(
        """
        SELECT j.id, j.status,
               (s.job_id IS NULL OR COALESCE(s.expires_at <= now(), false)) AS missing_key,
               (j.status IN ('completed', 'failed') AND d.delivery_id IS NULL
                AND j.result_json #>> '{_delivery,callback_delivered}' IS DISTINCT FROM 'true')
                   AS unconfirmed
        FROM jobs j
        LEFT JOIN job_callback_secrets s ON s.job_id=j.id
        LEFT JOIN job_deliveries d ON d.run_id=j.run_id
        WHERE NULLIF(btrim(j.callback_url),'') IS NOT NULL AND (
            (j.status IN ('queued','processing','failed')
                 AND (s.job_id IS NULL OR s.expires_at <= now()))
            OR (j.status IN ('completed', 'failed') AND d.delivery_id IS NULL
                AND j.result_json #>> '{_delivery,callback_delivered}' IS DISTINCT FROM 'true')
        ) ORDER BY j.admission_seq
        """
    )


async def run(reconcile: bool) -> int:
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise MigrationError("DATABASE_URL is required")
    conn = await asyncpg.connect(dsn)
    try:
        if await migrate(conn):
            raise MigrationError("Apply pending schema migrations first")
        if reconcile:
            for row in await reconciliation_report(conn):
                print(
                    row["id"],
                    row["status"],
                    "missing_key",
                    row["missing_key"],
                    "unconfirmed",
                    row["unconfirmed"],
                )
            return 0
        rows = await conn.fetch(
            """SELECT delivery_id, job_id, attempts, finished_at FROM job_deliveries
               WHERE state='exhausted' ORDER BY finished_at DESC"""
        )
        for row in rows:
            print(
                row["delivery_id"], row["job_id"], row["attempts"], row["finished_at"]
            )
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reconcile", action="store_true")
    try:
        raise SystemExit(asyncio.run(run(parser.parse_args().reconcile)))
    except (MigrationError, *DATABASE_ERRORS) as exc:
        print(f"Report failed ({type(exc).__name__})", file=sys.stderr)
        raise SystemExit(1) from None
