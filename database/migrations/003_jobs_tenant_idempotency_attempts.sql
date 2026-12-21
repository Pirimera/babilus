-- Jobs reliability + tenant isolation — apply on existing PostgreSQL deployments
--
-- 1. idempotency_key becomes tenant-scoped: the old global UNIQUE constraint let
--    one tenant read (or block) another tenant's job by reusing its key.
-- 2. attempts column supports transient retries and stale-processing recovery.

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS attempts INT NOT NULL DEFAULT 0;

ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_idempotency_key_key;

CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_tenant_idempotency
  ON jobs(tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
