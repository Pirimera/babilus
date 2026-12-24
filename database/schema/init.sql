-- Babilus PostgreSQL schema (docker-entrypoint-initdb.d/init.sql)

-- Never certify an existing, unversioned database by replaying this snapshot.
DO $$
BEGIN
  IF to_regclass('jobs') IS NOT NULL OR to_regclass('tenant_policies') IS NOT NULL THEN
    IF to_regclass('schema_migrations') IS NULL THEN
      RAISE EXCEPTION 'Unversioned database. Run the migration command.';
    END IF;
    IF (SELECT count(*) <> 19 OR max(version) <> 19 FROM schema_migrations) THEN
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

CREATE TABLE IF NOT EXISTS capability_runs (
  tenant_id TEXT NOT NULL,
  run_id UUID NOT NULL,
  capability TEXT NOT NULL,
  policy_version BIGINT NOT NULL,
  locale TEXT NOT NULL,
  source_refs TEXT[] NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('success','cached','rejected','timeout','failed')),
  decision TEXT NOT NULL,
  elapsed_ms BIGINT NOT NULL CHECK (elapsed_ms >= 0),
  finished_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, run_id)
);
CREATE INDEX IF NOT EXISTS capability_runs_retention ON capability_runs (tenant_id, finished_at);

CREATE TABLE IF NOT EXISTS capability_attempts (
  tenant_id TEXT NOT NULL,
  run_id UUID NOT NULL,
  ordinal INT NOT NULL,
  tier TEXT NOT NULL,
  model TEXT,
  status TEXT NOT NULL,
  latency_ms BIGINT,
  total_tokens BIGINT,
  PRIMARY KEY (tenant_id, run_id, ordinal),
  FOREIGN KEY (tenant_id, run_id) REFERENCES capability_runs ON DELETE CASCADE
);

-- Shared by both gateways. Only terminal, normalized fields cross this boundary.
CREATE OR REPLACE FUNCTION finish_capability(t TEXT, r UUID, d JSONB)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO capability_runs
    (tenant_id, run_id, capability, policy_version, locale, source_refs, state, decision, elapsed_ms)
  VALUES (t, r, d->>'key', (d->>'revision')::bigint, d->>'locale',
          ARRAY(SELECT jsonb_array_elements_text(d->'refs')), d->>'state',
          d->>'code', (d->>'elapsed_ms')::bigint);
  INSERT INTO capability_attempts
    (tenant_id, run_id, ordinal, tier, model, status, latency_ms, total_tokens)
  SELECT t, r, n, a->>'tier', a->>'model', a->>'status',
         (a->>'latency_ms')::bigint, (a->>'total_tokens')::bigint
  FROM jsonb_array_elements(d->'attempts') WITH ORDINALITY AS x(a,n);
  IF d->>'state' IN ('success','cached') THEN
    INSERT INTO usage_daily (tenant_id, date, request_count) VALUES (t, current_date, 1)
    ON CONFLICT (tenant_id,date) DO UPDATE SET request_count=usage_daily.request_count+1;
  END IF;
END;
$$;

-- Evaluate the current policy for each claim, including operator retries.
CREATE OR REPLACE FUNCTION delivery_allowed(jid TEXT, owner_id TEXT, destination TEXT)
RETURNS BOOLEAN LANGUAGE sql STABLE AS $$
  SELECT EXISTS (
    SELECT FROM jobs j LEFT JOIN tenant_policies p ON p.tenant_id=j.tenant_id
    WHERE j.id=jid AND j.tenant_id=owner_id AND (j.job_type <> 'capability.run' OR (
      j.callback_url=destination AND p.policy_json->>'tenant_id'=owner_id
      AND COALESCE(p.policy_json->'enabled','true')='true'::jsonb
      AND COALESCE(p.policy_json#>'{features,text}','true')='true'::jsonb
      AND COALESCE(p.policy_json#>'{features,capability.run}','true')='true'::jsonb
      AND COALESCE(p.policy_json#>'{features,capability_run}','true')='true'::jsonb
      AND p.policy_json#>'{features,capability.evidence.quote@1.0.0}'='true'::jsonb
      AND p.policy_json->'features'->('capability.callback.' ||
          encode(sha256(convert_to(destination,'UTF8')),'hex'))='true'::jsonb
    ))
  )
$$;

CREATE TABLE IF NOT EXISTS run_outcomes (
  tenant_id TEXT NOT NULL,
  event_id UUID NOT NULL,
  run_id UUID NOT NULL,
  capability TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('accepted','corrected','rejected','abstained')),
  correction_ms INT CHECK (correction_ms BETWEEN 0 AND 86400000),
  received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, event_id)
);
CREATE INDEX IF NOT EXISTS run_outcomes_run ON run_outcomes(tenant_id,run_id);

CREATE OR REPLACE FUNCTION record_run_outcome(t TEXT, r UUID, e UUID, choice TEXT, ms INT,
                                              grants TEXT[], revision BIGINT)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE
  task TEXT;
BEGIN
  PERFORM FROM tenant_policies WHERE tenant_id=t AND policy_version=revision FOR SHARE;
  IF NOT FOUND THEN RETURN 404; END IF;
  SELECT capability INTO task FROM capability_runs
    WHERE tenant_id=t AND run_id=r AND state IN ('success','cached') FOR SHARE;
  IF NOT FOUND THEN
    SELECT 'capability.evidence.quote@1.0.0' INTO task FROM jobs
      WHERE tenant_id=t AND run_id=r AND status='completed' AND job_type='capability.run' FOR SHARE;
  END IF;
  IF task IS NULL OR NOT (task = ANY(grants)) THEN RETURN 404; END IF;
  INSERT INTO run_outcomes (tenant_id, event_id, run_id, capability, decision, correction_ms)
  VALUES (t,e,r,task,choice,ms) ON CONFLICT DO NOTHING;
  IF FOUND THEN RETURN 201; END IF;
  IF EXISTS (SELECT FROM run_outcomes WHERE tenant_id=t AND event_id=e
             AND run_id=r AND decision=choice AND correction_ms IS NOT DISTINCT FROM ms)
    THEN RETURN 200; END IF;
  RETURN 409;
END;
$$;

-- No historical feedback or event receives consent on upgrade.
ALTER TABLE feedback ADD COLUMN IF NOT EXISTS training_until TIMESTAMPTZ;
ALTER TABLE run_outcomes ADD COLUMN IF NOT EXISTS evaluation_until TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS run_outcomes_age ON run_outcomes (tenant_id, received_at);

CREATE OR REPLACE FUNCTION evaluation_events(owner_id TEXT)
RETURNS TABLE(run_id UUID, event_id UUID, capability TEXT, decision TEXT, correction_ms INT)
LANGUAGE sql STABLE AS $$
  SELECT o.run_id,o.event_id,o.capability,o.decision,o.correction_ms
  FROM run_outcomes o JOIN tenant_policies p USING (tenant_id)
  WHERE o.tenant_id=owner_id AND o.evaluation_until>now()
    AND o.received_at>now()-interval '30 days'
    AND COALESCE(p.policy_json->'enabled','true')='true'::jsonb
    AND p.policy_json#>'{features,capability.outcomes}'='true'::jsonb
    AND p.policy_json#>'{features,capability.evaluation}'='true'::jsonb
    AND p.policy_json->'features'->o.capability='true'::jsonb
    AND COALESCE(p.policy_json#>'{features,text}','true')='true'::jsonb
    AND COALESCE(p.policy_json#>'{features,capability.run}','true')='true'::jsonb
    AND COALESCE(p.policy_json->'features'->(CASE o.capability
      WHEN 'capability.text.summarize@1.0.0' THEN 'text_summarize'
      WHEN 'capability.evidence.quote@1.0.0' THEN 'text'
      ELSE 'text_generate' END),'true')='true'::jsonb
    AND NOT EXISTS (SELECT FROM job_deliveries d WHERE d.run_id=o.run_id AND d.state='pending')
  ORDER BY o.received_at,o.event_id
$$;

-- Operator invocation only. The outbox and durable job accounting have separate lifetimes.
CREATE OR REPLACE FUNCTION purge_capability_history(owner_id TEXT)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  DELETE FROM capability_runs WHERE tenant_id=owner_id AND finished_at<=now()-interval '30 days';
  DELETE FROM run_outcomes o WHERE tenant_id=owner_id AND received_at<=now()-interval '30 days'
    AND NOT EXISTS (SELECT FROM job_deliveries d WHERE d.run_id=o.run_id AND d.state='pending');
END;
$$;

-- Last known provider model lists. A failed refresh keeps the previous rows.
CREATE TABLE IF NOT EXISTS model_catalog_sources (
  provider           TEXT PRIMARY KEY,
  attempted_at       TIMESTAMPTZ NOT NULL,
  first_refreshed_at TIMESTAMPTZ,
  refreshed_at       TIMESTAMPTZ,
  error              TEXT,
  retirements_read_at TIMESTAMPTZ,
  retirements_error   TEXT
);

-- Listing a model grants nothing. Routing still requires a registered model.
CREATE TABLE IF NOT EXISTS model_catalog (
  provider      TEXT NOT NULL REFERENCES model_catalog_sources(provider) ON DELETE CASCADE,
  model         TEXT NOT NULL,
  display_name  TEXT,
  first_seen    TIMESTAMPTZ NOT NULL,
  missing_since TIMESTAMPTZ,
  PRIMARY KEY (provider, model)
);

-- Retirement dates from the provider's public page. An unconfirmed date is the
-- earliest possible one. manual_date is confirmed by an administrator and wins.
CREATE TABLE IF NOT EXISTS model_retirements (
  provider    TEXT NOT NULL,
  model       TEXT NOT NULL,
  retires_on  DATE,
  confirmed   BOOLEAN NOT NULL DEFAULT false,
  replacement TEXT,
  manual_date DATE,
  PRIMARY KEY (provider, model)
);

-- Hugging Face repositories an administrator marked in the console.
CREATE TABLE IF NOT EXISTS model_favorites (
  repository TEXT PRIMARY KEY,
  added_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Weights downloaded by a local engine. An installed row grants no routing.
-- A vllm row covers several files. Its digest identifies the reviewed file list.
CREATE TABLE IF NOT EXISTS model_installs (
  id              UUID PRIMARY KEY,
  engine          TEXT NOT NULL DEFAULT 'ollama' CHECK (engine IN ('ollama','vllm')),
  repository      TEXT NOT NULL,
  file            TEXT NOT NULL,
  sha256          TEXT NOT NULL,
  license         TEXT,
  size_bytes      BIGINT NOT NULL CHECK (size_bytes > 0),
  completed_bytes BIGINT NOT NULL DEFAULT 0,
  state           TEXT NOT NULL CHECK (state IN ('downloading','installed','failed','cancelled')),
  error           TEXT,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS model_installs_active ON model_installs ((true)) WHERE state='downloading';

-- The last failed automatic change of a cloud route. A later change removes it.
CREATE TABLE IF NOT EXISTS cloud_route_attempts (
  route        TEXT PRIMARY KEY,
  model        TEXT NOT NULL,
  error        TEXT NOT NULL,
  attempted_at TIMESTAMPTZ NOT NULL
);

-- Console administrators. Passwords are hashed and TOTP secrets encrypted before they arrive here.
CREATE TABLE IF NOT EXISTS console_users (
  id               UUID PRIMARY KEY,
  username         TEXT NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9][a-z0-9._-]{2,63}$'),
  role             TEXT NOT NULL CHECK (role IN ('viewer','operator','admin')),
  password_hash    TEXT CHECK (password_hash LIKE '$argon2id$%'),
  totp_secret      BYTEA NOT NULL,
  totp_key_version TEXT NOT NULL,
  -- The last accepted time step. A code works once.
  totp_last_step   BIGINT,
  setup_digest     BYTEA UNIQUE CHECK (octet_length(setup_digest) = 32),
  setup_expires_at TIMESTAMPTZ,
  disabled_at      TIMESTAMPTZ,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_sign_in_at  TIMESTAMPTZ,
  CONSTRAINT console_users_setup_pair CHECK ((setup_digest IS NULL) = (setup_expires_at IS NULL)),
  CONSTRAINT console_users_setup_once CHECK (setup_digest IS NULL OR password_hash IS NULL)
);

-- Revoking a session deletes its row.
CREATE TABLE IF NOT EXISTS console_sessions (
  token_digest BYTEA PRIMARY KEY CHECK (octet_length(token_digest) = 32),
  user_id      UUID NOT NULL REFERENCES console_users(id) ON DELETE CASCADE,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at   TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS console_sessions_user ON console_sessions (user_id);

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

-- Stored comparisons over a fixed example set. Only synthetic sets may be stored.
-- A set is copied here once, so an old report stays readable after an upgrade.
CREATE TABLE IF NOT EXISTS evaluation_sets (
  sha256        TEXT PRIMARY KEY CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  set_id        TEXT NOT NULL,
  version       TEXT NOT NULL,
  title         TEXT NOT NULL,
  capability_id TEXT NOT NULL,
  synthetic     BOOLEAN NOT NULL CHECK (synthetic),
  cases         JSONB NOT NULL CHECK (jsonb_typeof(cases) = 'array'),
  UNIQUE (set_id, version)
);

-- The plan columns never change after the insert. Only one run is active on a site.
CREATE TABLE IF NOT EXISTS evaluation_runs (
  id                 UUID PRIMARY KEY,
  set_sha256         TEXT NOT NULL REFERENCES evaluation_sets(sha256),
  capability_version TEXT NOT NULL,
  capability_sha256  TEXT NOT NULL,
  targets            JSONB NOT NULL CHECK (jsonb_array_length(targets) IN (1, 2)),
  repeats            SMALLINT NOT NULL CHECK (repeats BETWEEN 1 AND 3),
  state              TEXT NOT NULL DEFAULT 'running'
                     CHECK (state IN ('running','completed','incomplete','cancelled')),
  waiting            TEXT,
  stop_reason        TEXT,
  created_by         TEXT NOT NULL,
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at         TIMESTAMPTZ,
  finished_at        TIMESTAMPTZ,
  cancelled_by       TEXT,
  lease_id           UUID,
  lease_until        TIMESTAMPTZ,
  CONSTRAINT evaluation_runs_finished CHECK ((state = 'running') = (finished_at IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS evaluation_runs_active
  ON evaluation_runs ((true)) WHERE state = 'running';
CREATE INDEX IF NOT EXISTS evaluation_runs_created ON evaluation_runs (created_at DESC);

-- One planned model call. The rows exist before the first call.
CREATE TABLE IF NOT EXISTS evaluation_trials (
  run_id          UUID NOT NULL REFERENCES evaluation_runs(id) ON DELETE CASCADE,
  position        INTEGER NOT NULL CHECK (position > 0),
  case_id         TEXT NOT NULL,
  slot            TEXT NOT NULL CHECK (slot IN ('A','B')),
  repeat          SMALLINT NOT NULL,
  state           TEXT NOT NULL DEFAULT 'pending'
                  CHECK (state IN ('pending','answered','refused','failed','blocked')),
  code            TEXT,
  confirmed_model TEXT,
  findings        JSONB,
  score           JSONB,
  duration_ms     BIGINT,
  attempts        SMALLINT NOT NULL DEFAULT 0,
  finished_at     TIMESTAMPTZ,
  PRIMARY KEY (run_id, position),
  UNIQUE (run_id, case_id, slot, repeat),
  CONSTRAINT evaluation_trials_answer CHECK ((state = 'answered') = (findings IS NOT NULL))
);

-- The current judgement of a person on one finding. The audit log keeps earlier ones.
CREATE TABLE IF NOT EXISTS evaluation_marks (
  run_id    UUID NOT NULL,
  position  INTEGER NOT NULL,
  finding   SMALLINT NOT NULL CHECK (finding > 0),
  verdict   TEXT NOT NULL CHECK (verdict IN ('correct','false')),
  marked_by TEXT NOT NULL,
  marked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (run_id, position, finding),
  FOREIGN KEY (run_id, position) REFERENCES evaluation_trials (run_id, position) ON DELETE CASCADE
);

-- Terminology of one workspace. A version is stored once, and a published one never changes.
-- The playground of the Evaluate page is no tenant, so no foreign key names tenant_policies.
CREATE TABLE IF NOT EXISTS glossary_versions (
  tenant_id    TEXT NOT NULL CHECK (tenant_id ~ '\S'),
  glossary_id  TEXT NOT NULL CHECK (glossary_id ~ '^[A-Za-z0-9_-]{1,48}$'),
  version      INT NOT NULL CHECK (version > 0),
  language     TEXT NOT NULL CHECK (language IN ('tr','en')),
  entries      JSONB NOT NULL CHECK (jsonb_typeof(entries) = 'array'),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  published_at TIMESTAMPTZ,
  PRIMARY KEY (tenant_id, glossary_id, version)
);

-- Publishing is the only change a stored version allows.
CREATE OR REPLACE FUNCTION keep_glossary_version()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.published_at IS NOT NULL OR (to_jsonb(NEW)-'published_at') <> (to_jsonb(OLD)-'published_at') THEN
    RAISE EXCEPTION 'A glossary version cannot change';
  END IF;
  RETURN NEW;
END;
$$;
CREATE OR REPLACE TRIGGER glossary_versions_keep BEFORE UPDATE ON glossary_versions
  FOR EACH ROW EXECUTE FUNCTION keep_glossary_version();

-- One row per workspace, so at most one version is active.
CREATE TABLE IF NOT EXISTS glossary_selection (
  tenant_id   TEXT PRIMARY KEY CHECK (tenant_id ~ '\S'),
  glossary_id TEXT,
  version     INT,
  required    BOOLEAN NOT NULL,
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT glossary_selection_pair CHECK ((glossary_id IS NULL) = (version IS NULL)),
  FOREIGN KEY (tenant_id, glossary_id, version) REFERENCES glossary_versions
);

-- The version that was active when a job was accepted. Without a row there was none.
CREATE TABLE IF NOT EXISTS job_glossaries (
  job_id      TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
  tenant_id   TEXT NOT NULL,
  glossary_id TEXT NOT NULL,
  version     INT NOT NULL,
  FOREIGN KEY (tenant_id, glossary_id, version) REFERENCES glossary_versions
);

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
  (10, '010_retry_metering.sql', '97b7ace0431f143696b60e178844c6c6c63c23c841437e3e7a705c55da3256c5'),
  (11, '011_capability_runs.sql', '99484c3f7e6611d68a0397b6d0206b2ba64e453ea163b044086ff40ba2819d44'),
  (12, '012_capability_delivery.sql', '9eb4781f1c8d17f929b8c1c3e611df55e688f7250d2f9cef2f15cfa83a4f84c5'),
  (13, '013_run_outcomes.sql', '34ccf282ce176fe9bc32c2fe4c7d5924465ecf62a3ce6b37fd1bc2b72a8081b4'),
  (14, '014_retention.sql', '29a4fe0b4b18e0058fc3eb965d9b3191ebb5bcef3abe07290675a5fec36f77fc'),
  (15, '015_model_catalog.sql', '3af6f6aa376a569fb3864deaf3ecdef3f3d7874d977bb31ff5f6baa1b8de76b2'),
  (16, '016_console_identity.sql', '62e87d8dd2468ab94a1c4cc800ec82bd95b27a04f9dcd33ed69ec2c731a6f1ac'),
  (17, '017_applications.sql', 'f10c3c471de904e53a94e8a4b4389ba4bfb43a704962d1a4e80ce9b17104f083'),
  (18, '018_evaluation_runs.sql', '34507a0a5ba6deec4095a5e3808dc13076151934f683ec39d82b5ba2f65be231'),
  (19, '019_glossary.sql', '1c7c1dea07da9fe1bb01c93a724cab93a8b7899effd889d720efd2cbf63cf1ab')
ON CONFLICT (version) DO NOTHING;
