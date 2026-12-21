-- Voice profiles table (F1) — apply on existing PostgreSQL deployments

CREATE TABLE IF NOT EXISTS voice_profiles (
  id                  TEXT PRIMARY KEY,
  tenant_id           TEXT NOT NULL,
  name                TEXT NOT NULL,
  locale              TEXT NOT NULL DEFAULT 'tr',
  reference_audio_path TEXT,
  metadata_json       JSONB NOT NULL DEFAULT '{}',
  created_at          TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_voice_profiles_tenant ON voice_profiles(tenant_id);
