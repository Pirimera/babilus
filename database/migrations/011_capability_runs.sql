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
