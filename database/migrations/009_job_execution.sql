-- Stop earlier consumers first. Never synthesize deliveries for historical results.
CREATE SEQUENCE jobs_admission_seq AS bigint MAXVALUE 9007199254740991;
ALTER TABLE jobs ADD COLUMN admission_seq BIGINT,
                 ADD COLUMN run_id UUID NOT NULL DEFAULT gen_random_uuid(),
                 ADD COLUMN lease_id UUID;
ALTER SEQUENCE jobs_admission_seq OWNED BY jobs.admission_seq;
WITH ordered AS (
    SELECT id, row_number() OVER (ORDER BY created_at, id) AS position FROM jobs
)
UPDATE jobs SET admission_seq = ordered.position FROM ordered WHERE jobs.id = ordered.id;
SELECT setval('jobs_admission_seq', COALESCE(max(admission_seq), 1), count(*) > 0) FROM jobs;
ALTER TABLE jobs ALTER COLUMN admission_seq SET DEFAULT nextval('jobs_admission_seq'),
                 ALTER COLUMN admission_seq SET NOT NULL,
                 ADD CONSTRAINT jobs_admission_seq_key UNIQUE (admission_seq),
                 ADD CONSTRAINT jobs_admission_seq_range CHECK (admission_seq BETWEEN 1 AND 9007199254740991),
                 ADD CONSTRAINT jobs_run_id_key UNIQUE (run_id);
CREATE INDEX idx_jobs_queued_seq ON jobs(admission_seq) WHERE status = 'queued';

CREATE TABLE job_usage_events (
    run_id UUID PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    tenant_id TEXT NOT NULL,
    date DATE NOT NULL,
    request_count INT NOT NULL CHECK (request_count IN (0, 1)),
    cloud_tokens BIGINT NOT NULL CHECK (cloud_tokens >= 0),
    gpu_seconds DOUBLE PRECISION NOT NULL CHECK (gpu_seconds >= 0)
);

CREATE TABLE job_deliveries (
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

CREATE INDEX idx_job_deliveries_due ON job_deliveries(next_attempt_at, delivery_id) WHERE state='pending';
CREATE INDEX idx_job_deliveries_job ON job_deliveries(job_id, created_at);
