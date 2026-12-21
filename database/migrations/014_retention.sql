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
