-- Babilus PostgreSQL schema (docker-entrypoint-initdb.d/init.sql)

-- Never certify an existing, unversioned database by replaying this snapshot.
DO $$
BEGIN
  IF to_regclass('jobs') IS NOT NULL OR to_regclass('tenant_policies') IS NOT NULL THEN
    IF to_regclass('schema_migrations') IS NULL THEN
      RAISE EXCEPTION 'Unversioned database. Run the migration command.';
    END IF;
    IF (SELECT count(*) <> 10 OR max(version) <> 10 FROM schema_migrations) THEN
      RAISE EXCEPTION 'Different schema version. Run the migration command.';
    END IF;
  END IF;
END;
$$;

CREATE SEQUENCE IF NOT EXISTS jobs_admission_seq AS bigint MAXVALUE 9007199254740991;
CREATE TABLE IF NOT EXISTS jobs (
  id              TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  job_type        TEXT NOT NULL,
  status          TEXT NOT NULL DEFAULT 'queued',
  priority        TEXT NOT NULL DEFAULT 'normal',
  payload_json    JSONB NOT NULL,
  result_json     JSONB,
  callback_url    TEXT,
  error_message   TEXT,
  idempotency_key TEXT,
  attempts        INT NOT NULL DEFAULT 0,
  created_at      TIMESTAMPTZ DEFAULT now(),
  started_at      TIMESTAMPTZ,
  lease_expires_at TIMESTAMPTZ,
  completed_at    TIMESTAMPTZ,
  queued_at       TIMESTAMPTZ DEFAULT now(),
  request_digest BYTEA,
  callback_secret_mac BYTEA,
  admission_key_version TEXT,
  admission_seq BIGINT NOT NULL DEFAULT nextval('jobs_admission_seq') UNIQUE,
  run_id UUID NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  lease_id UUID,
  retry_cloud_tokens BIGINT NOT NULL DEFAULT 0 CHECK (retry_cloud_tokens >= 0),
  CONSTRAINT jobs_admission_seq_range CHECK (admission_seq BETWEEN 1 AND 9007199254740991),
  CONSTRAINT jobs_admission_fingerprint_check CHECK (
    (request_digest IS NULL AND callback_secret_mac IS NULL AND admission_key_version IS NULL)
    OR (
      request_digest IS NOT NULL AND octet_length(request_digest) = 32
      AND callback_secret_mac IS NOT NULL AND octet_length(callback_secret_mac) = 32
      AND admission_key_version IS NOT NULL AND admission_key_version ~ '\S'
    )
  ),
  CONSTRAINT jobs_no_payload_secret CHECK (NOT (payload_json ? 'callback_secret'))
);

ALTER SEQUENCE jobs_admission_seq OWNED BY jobs.admission_seq;
CREATE INDEX IF NOT EXISTS idx_jobs_queued_seq ON jobs(admission_seq) WHERE status = 'queued';

CREATE TABLE IF NOT EXISTS job_usage_events (
    run_id UUID PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    tenant_id TEXT NOT NULL,
    date DATE NOT NULL,
    request_count INT NOT NULL CHECK (request_count IN (0, 1)),
    cloud_tokens BIGINT NOT NULL CHECK (cloud_tokens >= 0),
    gpu_seconds DOUBLE PRECISION NOT NULL CHECK (gpu_seconds >= 0)
);

CREATE TABLE IF NOT EXISTS job_deliveries (
    delivery_id UUID PRIMARY KEY,
    run_id UUID NOT NULL UNIQUE REFERENCES job_usage_events(run_id) ON DELETE CASCADE,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    callback_url TEXT NOT NULL,
    body BYTEA NOT NULL,
    key_version TEXT,
    ciphertext BYTEA,
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'delivered', 'exhausted')),
    attempts INT NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    claim_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    finished_at TIMESTAMPTZ,
    CHECK ((key_version IS NULL) = (ciphertext IS NULL))
);

CREATE INDEX IF NOT EXISTS idx_job_deliveries_due ON job_deliveries(next_attempt_at, delivery_id) WHERE state='pending';
CREATE INDEX IF NOT EXISTS idx_job_deliveries_job ON job_deliveries(job_id, created_at);

CREATE TABLE IF NOT EXISTS job_callback_secrets (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
  key_version TEXT NOT NULL CHECK (key_version ~ '\S'),
  ciphertext BYTEA NOT NULL CHECK (octet_length(ciphertext) > 0),
  expires_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_job_callback_secrets_expiry
  ON job_callback_secrets(expires_at) WHERE expires_at IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_jobs_tenant_status ON jobs(tenant_id, status);
CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_processing_lease
  ON jobs(status, lease_expires_at) WHERE status = 'processing';
-- Idempotency keys are tenant-scoped: another tenant reusing a key must not
-- receive (or block) this tenant's job.
CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_tenant_idempotency
  ON jobs(tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS usage_daily (
  tenant_id       TEXT NOT NULL,
  date            DATE NOT NULL,
  request_count   INT DEFAULT 0,
  gpu_seconds     FLOAT DEFAULT 0,
  cloud_tokens    BIGINT DEFAULT 0,
  PRIMARY KEY (tenant_id, date)
);

CREATE TABLE IF NOT EXISTS feedback (
  id              TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  task            TEXT NOT NULL,
  locale          TEXT,
  input_text      TEXT,
  model_output    TEXT,
  human_correction TEXT,
  rating          INT,
  created_at      TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_log (
  id              TEXT PRIMARY KEY,
  tenant_id       TEXT,
  action          TEXT NOT NULL,
  actor           TEXT,
  details_json    JSONB,
  created_at      TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS voice_profiles (
  id                   TEXT PRIMARY KEY,
  tenant_id            TEXT NOT NULL,
  name                 TEXT NOT NULL,
  locale               TEXT NOT NULL DEFAULT 'tr',
  reference_audio_path TEXT,
  metadata_json        JSONB NOT NULL DEFAULT '{}',
  created_at           TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_voice_profiles_tenant ON voice_profiles(tenant_id);

CREATE TABLE IF NOT EXISTS tenant_policies (
  tenant_id   TEXT PRIMARY KEY,
  policy_json JSONB NOT NULL,
  updated_at  TIMESTAMPTZ DEFAULT now(),
  policy_version BIGINT NOT NULL DEFAULT 1,
  api_key_hash TEXT GENERATED ALWAYS AS (NULLIF(policy_json #>> '{auth,api_key_hash}', '')) STORED,
  CONSTRAINT tenant_policies_version_positive CHECK (policy_version > 0),
  CONSTRAINT tenant_policies_identity_check CHECK (
    tenant_id ~ '\S'
    AND jsonb_typeof(policy_json -> 'tenant_id') IS NOT DISTINCT FROM 'string'
    AND policy_json ->> 'tenant_id' = tenant_id
    AND (NOT (policy_json ? 'auth') OR jsonb_typeof(policy_json -> 'auth') = 'object')
  ),
  CONSTRAINT tenant_policies_digest_check CHECK (
    (policy_json #>> '{auth,api_key_hash}') IS NULL
    OR (policy_json #>> '{auth,api_key_hash}') ~ '^sha256:[0-9a-f]{64}$'
  ),
  CONSTRAINT tenant_policies_api_key_hash_key UNIQUE (api_key_hash)
);

CREATE INDEX IF NOT EXISTS idx_tenant_policies_updated ON tenant_policies(updated_at);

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

CREATE TABLE IF NOT EXISTS schema_migrations (
  version    INTEGER PRIMARY KEY CHECK (version > 0),
  filename   TEXT NOT NULL,
  checksum   TEXT NOT NULL,
  applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The snapshot represents the same immutable migration history as an upgrade.
INSERT INTO schema_migrations (version, filename, checksum) VALUES
  (1, '001_audit_actor.sql', '1e144219e44360cc21a9eb62bf79ec353d488cf5c08f253dc1c30cfdae8ac6d3'),
  (2, '002_voice_profiles.sql', 'fd25820c148733ca07a489b3eeb168f56810d353bd06f9ef70bcbb797e0ec9cf'),
  (3, '003_jobs_tenant_idempotency_attempts.sql', 'be76efee326f12120c483b7b506cae414be742b31da8fcfe66ad923ca5a7181c'),
  (4, '004_tenant_policies_backup.sql', '41fdc6d42c51d1ceb6c2255837b2571286bdfaf8982424e0b3883291cfe49263'),
  (5, '005_jobs_processing_lease.sql', '194143d61f862785b49ad53b52ec06c7ecccd4326e14005574fdb1a34ade4fdb'),
  (6, '006_tenant_policy_identity.sql', '2629b20e142f7a4cb271841f4d3168f70d45e049a2aa4ccd3d069dec312544db'),
  (7, '007_jobs_queued_at.sql', '2cff1675cca1d1b2753ef33cb8c1f48bee9e70bd599f7892ec9a74e55fd1a768'),
  (8, '008_job_admission.sql', 'a703068d153d69d7118b8436e6dfffd85140aa97685c4058d6569c2f67f7b46c'),
  (9, '009_job_execution.sql', '75babd6120f32ba82745e92004efbe623a429e49bbc3e3e06a5996a7a00bca23'),
  (10, '010_retry_metering.sql', '97b7ace0431f143696b60e178844c6c6c63c23c841437e3e7a705c55da3256c5')
ON CONFLICT (version) DO NOTHING;
