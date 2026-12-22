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
