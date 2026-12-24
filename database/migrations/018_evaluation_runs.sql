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
