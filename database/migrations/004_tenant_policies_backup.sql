-- Tenant policy Postgres backup — survives Redis flush/restart.
-- Redis remains the hot cache; this table is the durable source for recovery.

CREATE TABLE IF NOT EXISTS tenant_policies (
  tenant_id   TEXT PRIMARY KEY,
  policy_json JSONB NOT NULL,
  updated_at  TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_tenant_policies_updated ON tenant_policies(updated_at);
