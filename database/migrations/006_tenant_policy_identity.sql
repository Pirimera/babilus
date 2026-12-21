-- The migration runner checks for invalid or conflicting identities under a writer lock.
-- Do not infer ownership from an arbitrary row when two tenants share a digest.
ALTER TABLE tenant_policies
  ADD COLUMN policy_version BIGINT NOT NULL DEFAULT 1,
  ADD COLUMN api_key_hash TEXT GENERATED ALWAYS AS (NULLIF(policy_json #>> '{auth,api_key_hash}', '')) STORED,
  ADD CONSTRAINT tenant_policies_version_positive CHECK (policy_version > 0),
  ADD CONSTRAINT tenant_policies_identity_check CHECK (
    tenant_id ~ '\S'
    AND jsonb_typeof(policy_json -> 'tenant_id') IS NOT DISTINCT FROM 'string'
    AND policy_json ->> 'tenant_id' = tenant_id
    AND (NOT (policy_json ? 'auth') OR jsonb_typeof(policy_json -> 'auth') = 'object')
  ),
  ADD CONSTRAINT tenant_policies_digest_check CHECK (
    (policy_json #>> '{auth,api_key_hash}') IS NULL
    OR (policy_json #>> '{auth,api_key_hash}') ~ '^sha256:[0-9a-f]{64}$'
  ),
  ADD CONSTRAINT tenant_policies_api_key_hash_key UNIQUE (api_key_hash);

CREATE OR REPLACE FUNCTION bump_policy_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  NEW.policy_version := OLD.policy_version + 1;
  RETURN NEW;
END;
$$;

CREATE OR REPLACE TRIGGER tenant_policy_revision
  BEFORE UPDATE ON tenant_policies
  FOR EACH ROW EXECUTE FUNCTION bump_policy_version();
