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
