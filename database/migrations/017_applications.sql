-- Application access inside one tenant. Records survive secret rotation and are never deleted.
-- Existing jobs stay without a record, so no new application inherits them.
CREATE TABLE IF NOT EXISTS app_access (
  id          UUID PRIMARY KEY,
  tenant_id   TEXT NOT NULL REFERENCES tenant_policies(tenant_id),
  name        TEXT NOT NULL CHECK (name ~ '\S'),
  permissions TEXT[] NOT NULL CHECK (cardinality(permissions) > 0),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  disabled_at TIMESTAMPTZ,
  revoked_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS app_access_tenant ON app_access (tenant_id, created_at);

-- Only the digest of a random 256-bit value arrives here.
CREATE TABLE IF NOT EXISTS app_access_secrets (
  id           UUID PRIMARY KEY,
  access_id    UUID NOT NULL REFERENCES app_access(id),
  digest       BYTEA NOT NULL UNIQUE CHECK (octet_length(digest) = 32),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at   TIMESTAMPTZ,
  revoked_at   TIMESTAMPTZ,
  last_used_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS app_access_secrets_record ON app_access_secrets (access_id);

-- The tenant-wide idempotency index keeps its meaning for the tenant key. Application
-- keys use their own column, so equal keys of two applications never meet.
ALTER TABLE jobs
  ADD COLUMN IF NOT EXISTS access_id UUID REFERENCES app_access(id),
  ADD COLUMN IF NOT EXISTS access_secret_id UUID REFERENCES app_access_secrets(id),
  ADD COLUMN IF NOT EXISTS access_idempotency_key TEXT CONSTRAINT jobs_access_idempotency_check
    CHECK (access_idempotency_key IS NULL OR (access_id IS NOT NULL AND idempotency_key IS NULL));
CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_access_idempotency
  ON jobs(access_id, access_idempotency_key) WHERE access_idempotency_key IS NOT NULL;

-- Shared by claims, running jobs and callback delivery. An expired secret does not stop
-- accepted work, a revoked one does. Work without a record belongs to the tenant key.
CREATE OR REPLACE FUNCTION app_access_allows(owner_id TEXT, record UUID, secret UUID, permission TEXT)
RETURNS BOOLEAN LANGUAGE sql STABLE AS $$
  SELECT record IS NULL OR EXISTS (
    SELECT FROM app_access a
    WHERE a.id=record AND a.tenant_id=owner_id AND a.disabled_at IS NULL AND a.revoked_at IS NULL
      AND (permission IS NULL OR permission=ANY(a.permissions))
      AND (secret IS NULL OR EXISTS (
        SELECT FROM app_access_secrets s
        WHERE s.id=secret AND s.access_id=a.id AND s.revoked_at IS NULL))
  )
$$;
