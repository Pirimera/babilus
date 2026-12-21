-- The original secret cannot be proven for historical idempotency keys.
-- Leave their fingerprints absent so an unverified replay fails closed.
ALTER TABLE jobs
  ADD COLUMN request_digest BYTEA,
  ADD COLUMN callback_secret_mac BYTEA,
  ADD COLUMN admission_key_version TEXT,
  ADD CONSTRAINT jobs_admission_fingerprint_check CHECK (
    (request_digest IS NULL AND callback_secret_mac IS NULL AND admission_key_version IS NULL)
    OR (
      request_digest IS NOT NULL AND octet_length(request_digest) = 32
      AND callback_secret_mac IS NOT NULL AND octet_length(callback_secret_mac) = 32
      AND admission_key_version IS NOT NULL AND admission_key_version ~ '\S'
    )
  ),
  ADD CONSTRAINT jobs_no_payload_secret CHECK (NOT (payload_json ? 'callback_secret')) NOT VALID;

CREATE TABLE job_callback_secrets (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
  key_version TEXT NOT NULL CHECK (key_version ~ '\S'),
  ciphertext BYTEA NOT NULL CHECK (octet_length(ciphertext) > 0),
  expires_at TIMESTAMPTZ
);

CREATE INDEX idx_job_callback_secrets_expiry
  ON job_callback_secrets(expires_at) WHERE expires_at IS NOT NULL;

-- The migration runner imports legacy secrets under this transaction's lock,
-- then validates jobs_no_payload_secret before recording version 008.
