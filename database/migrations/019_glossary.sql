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
