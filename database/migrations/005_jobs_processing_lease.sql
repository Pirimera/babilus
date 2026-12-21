-- Add an explicit processing lease deadline for async job recovery.
--
-- started_at remains the immutable "work began at" timestamp used by latency
-- metrics. lease_expires_at is renewed by active consumers and drives stale
-- processing recovery.

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ;

UPDATE jobs
SET lease_expires_at = COALESCE(started_at, now())
WHERE status = 'processing'
  AND lease_expires_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_jobs_processing_lease
  ON jobs(status, lease_expires_at) WHERE status = 'processing';
